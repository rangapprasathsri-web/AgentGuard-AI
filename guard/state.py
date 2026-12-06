from __future__ import annotations

import sqlite3
import time
from collections import defaultdict
from typing import List, Optional
from fastapi import Header, HTTPException

from common.audit import AuditLogger
from common.secrets import get_validated_secret
from common.tokens import GuardTokenIssuer
from guard.analyzer import ConsequenceAnalyzer
from guard.approvals import ApprovalManager
from guard.cost.ledger import CostLedger
from guard.jobs.queue import AsyncJobQueue
from guard.jobs.worker import JobWorker
from guard.ledger import CumulativeLedger
from guard.llm.profiles import ExecutionProfileManager
from guard.llm.vllm_adapter import VLLMAdapter
from guard.metrics import MetricsCollector
from guard.pipeline import GuardPipeline
from guard.rag import PolicyRAGEngine
from guard.registries import AgentRegistry, ResourceRegistry
from guard.risk import RiskEngine
from guard.rules import HardRulesEngine
from guard.tenants import TenantStore

# Verify required secrets at startup (Fail closed)
SERVICE_KEY = get_validated_secret("SERVICE_KEY")
AUDIT_HMAC_KEY = get_validated_secret("AUDIT_HMAC_KEY")

# Load core v1 + v2 singletons
tenant_store = TenantStore(db_path="tenants.db")
agent_reg = AgentRegistry(tenant_store=tenant_store)
res_reg = ResourceRegistry(tenant_store=tenant_store)
rules_engine = HardRulesEngine()
risk_engine = RiskEngine()
ledger = CumulativeLedger(db_path="guard.db", tenant_store=tenant_store)
approvals_mgr = ApprovalManager(db_path="guard.db")
audit_logger = AuditLogger(db_path="audit.db", hmac_key=AUDIT_HMAC_KEY)
rag_engine = PolicyRAGEngine(tenant_store=tenant_store)
token_issuer = GuardTokenIssuer()
pipeline = GuardPipeline(
    service_key=SERVICE_KEY,
    agent_registry=agent_reg,
    resource_registry=res_reg,
    rules_engine=rules_engine,
    risk_engine=risk_engine,
    ledger=ledger,
    approval_manager=approvals_mgr,
    rag_engine=rag_engine,
    token_issuer=token_issuer,
)
analyzer_v2 = ConsequenceAnalyzer()
metrics_v2 = MetricsCollector()
profile_mgr_v2 = ExecutionProfileManager()
vllm_adapter_v2 = VLLMAdapter()
job_queue_v2 = AsyncJobQueue(db_path="guard.db")
job_worker_v2 = JobWorker(queue=job_queue_v2)
cost_ledger_v2 = CostLedger(db_path="guard.db")


def init_decisions_table() -> None:
    with sqlite3.connect("guard.db") as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS decisions (
                decision_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'demo',
                decision TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                risk_score INTEGER NOT NULL,
                risk_level TEXT NOT NULL,
                action_hash TEXT NOT NULL,
                decision_source TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        try:
            conn.execute("ALTER TABLE decisions ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'demo'")
        except sqlite3.OperationalError:
            pass
        conn.commit()


init_decisions_table()


def verify_service_key(x_service_key: Optional[str] = Header(None)) -> None:
    if not x_service_key or x_service_key != SERVICE_KEY:
        raise HTTPException(status_code=403, detail="unauthorized_service_key")


def require_role(allowed_roles: List[str], x_role: Optional[str] = Header(None)) -> str:
    if not x_role or x_role not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"forbidden_role_requires_{allowed_roles}")
    return x_role


class RateLimiter:
    def __init__(self, max_requests: int = 20, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.records = defaultdict(list)

    def check(self, key: str) -> bool:
        now = time.time()
        self.records[key] = [t for t in self.records[key] if now - t < self.window_seconds]
        if len(self.records[key]) >= self.max_requests:
            return False
        self.records[key].append(now)
        return True


rate_limiter_ip = RateLimiter(max_requests=30, window_seconds=60)
rate_limiter_uid = RateLimiter(max_requests=20, window_seconds=60)

