import asyncio
import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from auth.firebase_auth import current_owner, sensitive_owner
from common.audit import AuditLogger
from common.clock import clock
from common.schemas import (
    ActionRequest,
    AgentStatusUpdate,
    ApprovalDecisionRequest,
    DecisionOutcome,
    EvaluationResponse,
    TenantRegisterRequest,
    TenantRegisterResponse,
)
from guard.analyzer import ConsequenceAnalyzer
from guard.approvals import ApprovalManager
from guard.cost.estimator import CostComparisonRequest, compare_gpu_vs_api
from guard.cost.ledger import CostLedger
from guard.jobs.queue import AsyncJobQueue
from guard.jobs.worker import JobWorker
from guard.ledger import CumulativeLedger
from guard.llm.profiles import ExecutionProfileManager
from guard.llm.vllm_adapter import VLLMAdapter
from guard.metrics import MetricsCollector
from guard.pipeline import GuardPipeline
from guard.policy_version import get_policy_version
from guard.registries import AgentRegistry, ResourceRegistry
from guard.risk import RiskEngine
from guard.rules import HardRulesEngine
from guard.tenants import TenantStore
from guard.rag import PolicyRAGEngine
from common.tokens import GuardTokenIssuer

from common.secrets import get_validated_secret

# Verify required secrets at startup (Fail closed)
SERVICE_KEY = get_validated_secret("SERVICE_KEY")
AUDIT_HMAC_KEY = get_validated_secret("AUDIT_HMAC_KEY")

# Load components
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

# Initialize decisions table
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

app = FastAPI(title="AgentGuard AI - Guard Service")

cors_origins_env = os.getenv("AGENTGUARD_CORS_ORIGINS", "")
if cors_origins_env:
    allowed_origins = [orig.strip() for orig in cors_origins_env.split(",") if orig.strip() and orig.strip() != "*"]
else:
    allowed_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def verify_service_key(x_service_key: Optional[str] = Header(None)) -> None:
    if not x_service_key or x_service_key != SERVICE_KEY:
        raise HTTPException(status_code=403, detail="unauthorized_service_key")


def require_role(allowed_roles: List[str], x_role: Optional[str] = Header(None)) -> str:
    if not x_role or x_role not in allowed_roles:
        raise HTTPException(status_code=403, detail=f"forbidden_role_requires_{allowed_roles}")
    return x_role


@app.get("/health")
async def health_check():
    return {"status": "ok"}


@app.post("/guard/tenants/register", response_model=TenantRegisterResponse)
async def register_tenant(req: TenantRegisterRequest):
    tenant_id, api_key = tenant_store.register_tenant(req.company, req.owner_email)
    approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")
    gateway_url = "http://localhost:8002"
    return TenantRegisterResponse(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        gateway_url=gateway_url
    )


class OwnerTenantRegisterRequest(BaseModel):
    company: str
    owner_email: Optional[str] = None


class ConnectCodeRequest(BaseModel):
    company: str
    state: str
    return_url: str
    tenant_id: Optional[str] = None


class ConnectExchangeRequest(BaseModel):
    code: str
    state: str
    return_url: str


from collections import defaultdict
import time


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


class OwnerTenantRegisterRequest(BaseModel):
    company: Optional[str] = None
    company_name: Optional[str] = None
    owner_email: Optional[str] = None
    contact_email: Optional[str] = None
    domain: Optional[str] = None


@app.post("/tenants/register", response_model=TenantRegisterResponse)
async def register_owner_tenant(
    req: OwnerTenantRegisterRequest,
    request: Request,
    authorization: Optional[str] = Header(None),
):
    client_ip = request.client.host if request.client else "127.0.0.1"
    if not rate_limiter_ip.check(client_ip):
        raise HTTPException(status_code=429, detail="rate_limit_exceeded_ip")

    owner = None
    if authorization and authorization.startswith("Bearer "):
        try:
            owner = await sensitive_owner(authorization=authorization)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid token")

    company = req.company or req.company_name or "Default Company"
    owner_email = req.owner_email or req.contact_email or (owner["email"] if owner else "admin@example.com")
    domain = req.domain

    if not owner:
        # Public onboarding registration: status PENDING
        if req.company_name or req.contact_email or req.domain:
            tenant_id, api_key = tenant_store.register_tenant(
                company=company,
                owner_email=owner_email,
                domain=domain,
                owner_uid=None,
                status="PENDING",
            )
            approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")
            audit_logger.append_event(
                event_type="tenant_registered",
                tenant_id=tenant_id,
                payload={"tenant_id": tenant_id, "company": company, "status": "PENDING"},
            )
            return TenantRegisterResponse(
                tenant_id=tenant_id,
                api_key=api_key,
                approver_token=approver_token,
                gateway_url="http://localhost:8002",
            )
        else:
            raise HTTPException(status_code=401, detail="Authentication required")

    if not rate_limiter_uid.check(owner["uid"]):
        raise HTTPException(status_code=429, detail="rate_limit_exceeded_uid")

    tenant_id, api_key = tenant_store.register_tenant(
        company=company,
        owner_email=owner_email,
        domain=domain,
        owner_uid=owner["uid"],
        status="ACTIVE",
    )
    approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")
    gateway_url = "http://localhost:8002"
    audit_logger.append_event(
        event_type="tenant_registered",
        tenant_id=tenant_id,
        payload={"tenant_id": tenant_id, "owner_uid": owner["uid"], "company": company, "status": "ACTIVE"},
    )
    return TenantRegisterResponse(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        gateway_url=gateway_url,
    )


@app.post("/tenants/{id}/verify")
async def verify_tenant_endpoint(id: str, x_role: Optional[str] = Header(None)):
    """Platform admin verifies tenant, transitioning status from PENDING to ACTIVE."""
    require_role(["admin"], x_role)
    ok = tenant_store.verify_tenant(id)
    if not ok:
        raise HTTPException(status_code=404, detail="tenant_not_found_or_not_pending")
    audit_logger.append_event(
        event_type="tenant_verified",
        tenant_id=id,
        payload={"tenant_id": id, "status": "ACTIVE"},
    )
    return {"tenant_id": id, "status": "ACTIVE"}


@app.post("/tenants/{id}/keys")
async def create_tenant_key_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    """Create a new API key for tenant (tenant admin role). Invariant I14."""
    if x_role in ("admin", "tenant_admin"):
        key = tenant_store.create_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_created",
            tenant_id=id,
            payload={"tenant_id": id, "admin_role": x_role},
        )
        return {"tenant_id": id, "api_key": key}

    if authorization and authorization.startswith("Bearer "):
        owner = await sensitive_owner(authorization=authorization)
        t = tenant_store.get_tenant(id)
        if not t:
            raise HTTPException(status_code=404, detail="tenant_not_found")
        if t.get("owner_uid") != owner["uid"]:
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        key = tenant_store.create_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_created",
            tenant_id=id,
            payload={"tenant_id": id, "owner_uid": owner["uid"]},
        )
        return {"tenant_id": id, "api_key": key}

    raise HTTPException(status_code=403, detail="forbidden_role_or_unauthorized")


@app.get("/tenants/mine")
async def list_owner_tenants(owner: Dict[str, Any] = Depends(current_owner)):
    tenants = tenant_store.get_tenants_by_owner(owner["uid"])
    return [
        {
            "tenant_id": t["id"],
            "id": t["id"],
            "company": t["company"],
            "owner_email": t["owner_email"],
            "domain": t.get("domain"),
            "status": t["status"],
            "created_at": t["created_at"],
        }
        for t in tenants
    ]


@app.post("/tenants/{id}/rotate-key")
@app.post("/tenants/{id}/keys/rotate")
async def rotate_tenant_key(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if x_role in ("admin", "tenant_admin"):
        new_key = tenant_store.rotate_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_rotated",
            tenant_id=id,
            payload={"tenant_id": id, "admin_role": x_role},
        )
        return {"tenant_id": id, "api_key": new_key, "status": "rotated"}

    if authorization and authorization.startswith("Bearer "):
        owner = await sensitive_owner(authorization=authorization)
        if not rate_limiter_uid.check(owner["uid"]):
            raise HTTPException(status_code=429, detail="rate_limit_exceeded_uid")
        t = tenant_store.get_tenant(id)
        if not t:
            raise HTTPException(status_code=404, detail="tenant_not_found")
        if t.get("owner_uid") != owner["uid"]:
            audit_logger.append_event(
                event_type="security_signal",
                tenant_id=id,
                payload={
                    "signal": "unauthorized_tenant_rotate",
                    "target_tenant": id,
                    "caller_uid": owner["uid"],
                },
            )
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        new_key = tenant_store.rotate_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_rotated",
            tenant_id=id,
            payload={"tenant_id": id, "owner_uid": owner["uid"]},
        )
        return {"tenant_id": id, "api_key": new_key, "status": "rotated"}

    raise HTTPException(status_code=401, detail="Authentication required")


@app.post("/tenants/{id}/revoke-key")
@app.post("/tenants/{id}/keys/revoke")
async def revoke_tenant_key(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if x_role in ("admin", "tenant_admin"):
        tenant_store.revoke_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_revoked",
            tenant_id=id,
            payload={"tenant_id": id, "admin_role": x_role},
        )
        return {"tenant_id": id, "status": "revoked"}

    if authorization and authorization.startswith("Bearer "):
        owner = await sensitive_owner(authorization=authorization)
        t = tenant_store.get_tenant(id)
        if not t:
            raise HTTPException(status_code=404, detail="tenant_not_found")
        if t.get("owner_uid") != owner["uid"]:
            audit_logger.append_event(
                event_type="security_signal",
                tenant_id=id,
                payload={
                    "signal": "unauthorized_tenant_revoke",
                    "target_tenant": id,
                    "caller_uid": owner["uid"],
                },
            )
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        tenant_store.revoke_api_key(id)
        audit_logger.append_event(
            event_type="tenant_key_revoked",
            tenant_id=id,
            payload={"tenant_id": id, "owner_uid": owner["uid"]},
        )
        return {"tenant_id": id, "status": "revoked"}

    raise HTTPException(status_code=401, detail="Authentication required")


class DocumentUploadRequest(BaseModel):
    filename: str
    category: str
    content_base64: Optional[str] = None
    text: Optional[str] = None


@app.post("/tenants/{id}/documents")
async def upload_tenant_document_endpoint(
    id: str,
    body: DocumentUploadRequest,
    x_role: Optional[str] = Header(None),
):
    """Invariant I15: Uploaded documents are untrusted data. Fed only to RAG evidence."""
    require_role(["admin", "tenant_admin"], x_role)
    if body.content_base64:
        import base64
        file_bytes = base64.b64decode(body.content_base64)
    elif body.text is not None:
        file_bytes = body.text.encode("utf-8")
    else:
        raise HTTPException(status_code=400, detail="Document content missing")

    try:
        doc = tenant_store.add_document(
            tenant_id=id,
            filename=body.filename,
            category=body.category,
            file_bytes=file_bytes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Update per-tenant TF-IDF index
    pipeline.rag_engine.load_and_index(id)

    audit_logger.append_event(
        event_type="document_uploaded",
        tenant_id=id,
        payload={
            "tenant_id": id,
            "filename": body.filename,
            "category": body.category,
            "version": doc["version"],
            "sha256": doc["sha256"],
        },
    )
    return doc


@app.get("/tenants/{id}/documents")
async def list_tenant_documents_endpoint(
    id: str,
    category: Optional[str] = None,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.list_documents(id, category=category)


@app.get("/tenants/{id}/onboarding-checklist")
async def get_onboarding_checklist_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    checklist = tenant_store.get_onboarding_checklist(id)
    return checklist


@app.post("/tenants/{id}/confirm-onboarding")
async def confirm_onboarding_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    tenant_store.confirm_onboarding(id)
    return {"tenant_id": id, "confirmed_by_admin": True}


@app.post("/tenants/{id}/go-live")
async def go_live_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    try:
        tenant_store.go_live(id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    audit_logger.append_event(
        event_type="tenant_went_live",
        tenant_id=id,
        payload={"tenant_id": id, "status": "LIVE"},
    )
    return {"tenant_id": id, "status": "LIVE"}


class TenantAgentUpsertRequest(BaseModel):
    agent_id: str
    department: str
    permissions: List[Dict[str, Any]]
    baseline: Dict[str, Any]
    status: Optional[str] = "active"


@app.get("/tenants/{id}/agents")
async def list_tenant_agents_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.get_agents(id)


@app.post("/tenants/{id}/agents")
async def upsert_tenant_agent_endpoint(
    id: str,
    body: TenantAgentUpsertRequest,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    tenant_store.upsert_agent(
        tenant_id=id,
        agent_id=body.agent_id,
        department=body.department,
        permissions=body.permissions,
        baseline=body.baseline,
        status=body.status or "active",
    )
    audit_logger.append_event(
        event_type="tenant_agent_updated",
        tenant_id=id,
        payload={"tenant_id": id, "agent_id": body.agent_id, "department": body.department},
    )
    return {"tenant_id": id, "agent_id": body.agent_id, "status": "saved"}


class TenantResourceUpsertRequest(BaseModel):
    target: str
    environment: Optional[str] = "production"
    data_class: Optional[str] = "confidential"
    record_count: Optional[int] = 1
    reversible: Optional[bool] = True


@app.get("/tenants/{id}/resources")
async def list_tenant_resources_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.get_resources(id)


@app.post("/tenants/{id}/resources")
async def upsert_tenant_resource_endpoint(
    id: str,
    body: TenantResourceUpsertRequest,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    tenant_store.upsert_resource(
        tenant_id=id,
        target=body.target,
        environment=body.environment or "production",
        data_class=body.data_class or "confidential",
        record_count=body.record_count or 1,
        reversible=True if body.reversible is None else body.reversible,
    )
    audit_logger.append_event(
        event_type="tenant_resource_updated",
        tenant_id=id,
        payload={"tenant_id": id, "target": body.target},
    )
    return {"tenant_id": id, "target": body.target, "status": "saved"}


@app.get("/tenants/{id}/limits")
async def get_tenant_limits_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    if x_role in ("admin", "tenant_admin", "approver"):
        limits = tenant_store.get_tenant_limits(id)
        return limits or {
            "tenant_id": id,
            "max_single_refund": 50000,
            "daily_cumulative_cap": 200000,
            "payment_review_threshold": 10000,
            "payment_hard_block": 50000,
            "currency": "INR",
        }
    if authorization and authorization.startswith("Bearer "):
        owner = await current_owner(authorization=authorization)
        t = tenant_store.get_tenant(id)
        if not t:
            raise HTTPException(status_code=404, detail="tenant_not_found")
        if t.get("owner_uid") != owner["uid"]:
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        limits = tenant_store.get_tenant_limits(id)
        return limits or {
            "tenant_id": id,
            "max_single_refund": 50000,
            "daily_cumulative_cap": 200000,
            "payment_review_threshold": 10000,
            "payment_hard_block": 50000,
            "currency": "INR",
        }
    raise HTTPException(status_code=403, detail="forbidden_role_or_unauthorized")


@app.put("/tenants/{id}/limits")
async def update_tenant_limits_endpoint(
    id: str,
    body: Dict[str, Any],
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    tenant_store.update_tenant_limits(id, body)
    audit_logger.append_event(
        event_type="tenant_limits_updated",
        tenant_id=id,
        payload={"tenant_id": id, "limits": body},
    )
    return {"tenant_id": id, "limits": body, "status": "updated"}


@app.post("/tenants/{id}/suggest-rules")
async def suggest_rules_endpoint(id: str, x_role: Optional[str] = Header(None)):
    """Optional: LLM-suggested rule drafts from documents. Stored as RECOMMENDED."""
    require_role(["admin", "tenant_admin"], x_role)
    drafts = tenant_store.suggest_rule_drafts(id)
    return {"tenant_id": id, "drafts": drafts}


@app.get("/tenants/{id}/rules/drafts")
async def list_rule_drafts_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.list_rule_drafts(id)


@app.get("/auth/public-key")
async def get_guard_public_key():
    """Returns Ed25519 public key hex for tool-side verification (Invariant I16)."""
    return {"public_key": pipeline.token_issuer.get_public_key_hex()}


@app.post("/connect/code")
async def create_connect_code(
    req: ConnectCodeRequest,
    request: Request,
    owner: Dict[str, Any] = Depends(sensitive_owner),
):
    client_ip = request.client.host if request.client else "127.0.0.1"
    if not rate_limiter_ip.check(client_ip):
        raise HTTPException(status_code=429, detail="rate_limit_exceeded_ip")
    if not rate_limiter_uid.check(owner["uid"]):
        raise HTTPException(status_code=429, detail="rate_limit_exceeded_uid")

    if req.tenant_id:
        t = tenant_store.get_tenant(req.tenant_id)
        if not t or t.get("owner_uid") != owner["uid"]:
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        tenant_id = req.tenant_id
        api_key = tenant_store.create_api_key(tenant_id)
        approver_token = tenant_store.register_approver(tenant_id, "Connect Approver", "approver")
    else:
        owner_email = owner["email"]
        tenant_id, api_key = tenant_store.register_tenant(req.company, owner_email, owner_uid=owner["uid"])
        approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")

    code = tenant_store.create_connect_code(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        state=req.state,
        return_url=req.return_url,
    )
    sep = "&" if "?" in req.return_url else "?"
    redirect_url = f"{req.return_url}{sep}code={code}&state={req.state}"
    return {"code": code, "redirect_url": redirect_url}


@app.post("/connect/exchange")
async def exchange_connect_code(req: ConnectExchangeRequest):
    res = tenant_store.exchange_connect_code(req.code, req.state, req.return_url)
    if not res:
        raise HTTPException(status_code=400, detail="invalid_or_expired_connect_code")
    res["gateway_url"] = "http://localhost:8002"
    return res
# Service-Only Endpoints (Gateway -> Guard)
# -------------------------------------------------------------
@app.post("/guard/evaluate", response_model=EvaluationResponse)
async def evaluate_action(
    request: ActionRequest,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    resp = pipeline.evaluate(request)

    # Persist in decisions query table
    with sqlite3.connect("guard.db") as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO decisions 
            (decision_id, decision, agent_id, action, target, risk_score, risk_level, action_hash, decision_source, response_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resp.decision_id,
                resp.decision.value,
                request.agent_id,
                request.action.value,
                request.target,
                resp.risk_score,
                resp.risk_level,
                resp.action_hash,
                resp.decision_source,
                resp.model_dump_json(),
                clock.now_iso(),
            ),
        )
        conn.commit()

    # Append decision_made audit event (including ALLOW)
    audit_logger.append_event(
        event_type="decision_made",
        payload={
            "decision_id": resp.decision_id,
            "decision": resp.decision.value,
            "agent_id": request.agent_id,
            "action": request.action.value,
            "target": request.target,
            "risk_score": resp.risk_score,
            "action_hash": resp.action_hash,
            "decision_source": resp.decision_source,
            "policy_version": resp.policy_version,
            "provider_used": "mock",
        },
        decision_id=resp.decision_id,
    )
    return resp


class AuthorizeBody(BaseModel):
    request: ActionRequest
    approval_id: str


@app.post("/guard/authorize")
async def authorize_action(
    body: AuthorizeBody,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    dec, reason, auth_payload, sig = pipeline.authorize(body.request, body.approval_id)
    if dec == DecisionOutcome.BLOCK:
        # Audit failure signal
        audit_logger.append_event(
            event_type="security_signal",
            payload={"signal": reason, "approval_id": body.approval_id},
        )
        raise HTTPException(status_code=403, detail={"status": "blocked", "reason": reason})

    return auth_payload


class ConfirmBody(BaseModel):
    decision_id: str
    outcome: str


@app.post("/guard/confirm")
async def confirm_action(
    body: ConfirmBody,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    success = ledger.confirm_reservation(body.decision_id, body.outcome)
    return {"status": "confirmed", "reservation_updated": success}


# -------------------------------------------------------------
# Operator Endpoints (Dashboard / Approver / Admin)
# -------------------------------------------------------------
@app.get("/decisions")
async def list_decisions(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    with sqlite3.connect("guard.db") as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("SELECT * FROM decisions ORDER BY created_at DESC LIMIT 100")
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r["response"] = json.loads(r["response_json"])
        return rows


@app.get("/decisions/{id}")
async def get_decision(id: str, x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    with sqlite3.connect("guard.db") as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found")
        data = dict(row)
        data["response"] = json.loads(data["response_json"])
        return data


@app.get("/approvals")
async def list_approvals(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return approvals_mgr.list_approvals()


@app.get("/approvals/{id}")
async def get_approval(id: str, x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin", "agent"], x_role)
    appr = approvals_mgr.get_approval(id)
    if not appr:
        raise HTTPException(status_code=404, detail="Approval not found")
    return appr


@app.post("/approvals/{id}/decide")
async def decide_approval(
    id: str,
    body: ApprovalDecisionRequest,
    authorization: Optional[str] = Header(None)
):
    if not authorization or not authorization.startswith("Bearer "):
        audit_logger.append_event(
            event_type="security_signal",
            payload={
                "signal": "unauthorized_approve_attempt",
                "approval_id": id,
            },
        )
        raise HTTPException(status_code=401, detail="Decisions require approver token")

    token = authorization[7:]

    appr = approvals_mgr.get_approval(id)
    if not appr:
        raise HTTPException(status_code=404, detail="Approval not found")

    tenant_id = appr.get("tenant_id", "demo")
    approver_info = tenant_store.verify_approver_token(tenant_id, token)
    if not approver_info:
        audit_logger.append_event(
            event_type="security_signal",
            payload={"signal": "invalid_approver_token", "approval_id": id}
        )
        raise HTTPException(status_code=403, detail="Invalid approver token")

    actual_approver = approver_info["name"]

    ok, err = approvals_mgr.decide(
        approval_id=id,
        decision=body.decision,
        approver=actual_approver,
        reason=body.reason,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=err)

    # Audit approval decision
    audit_logger.append_event(
        event_type="approval_decided",
        payload={
            "approval_id": id,
            "decision": body.decision,
            "approver": actual_approver,
            "reason": body.reason,
        },
    )
    return {"status": "decided", "approval_id": id, "decision": body.decision}


@app.get("/agents")
async def list_agents(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return agent_reg.all_agents()


@app.post("/admin/agents/{agent_id}/status")
async def set_agent_status(
    agent_id: str,
    update: AgentStatusUpdate,
    x_role: Optional[str] = Header(None),
    x_actor: Optional[str] = Header(None),
):
    # Admin only (Kill switch)
    if x_role != "admin":
        raise HTTPException(status_code=403, detail="Status updates require admin role")

    ok = agent_reg.set_status(agent_id, update.status)
    if not ok:
        raise HTTPException(status_code=404, detail="Agent not found")

    audit_logger.append_event(
        event_type="security_signal",
        payload={
            "signal": "agent_status_updated",
            "agent_id": agent_id,
            "new_status": update.status,
            "admin": x_actor,
        },
    )
    return {"agent_id": agent_id, "status": update.status}


@app.get("/resources")
async def list_resources(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return res_reg.all_resources()


@app.get("/policy/version")
async def policy_version(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return {"policy_version": get_policy_version()}


@app.get("/audit")
async def query_audit(
    agent: Optional[str] = None,
    decision: Optional[str] = None,
    action: Optional[str] = None,
    environment: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    decision_id: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = 100,
    x_role: Optional[str] = Header(None),
):
    require_role(["approver", "admin"], x_role)
    return audit_logger.list_events(
        agent_id=agent,
        decision=decision,
        action=action,
        environment=environment,
        date_from=date_from,
        date_to=date_to,
        decision_id=decision_id,
        event_type=event_type,
        limit=limit,
    )


@app.get("/audit/verify")
async def verify_audit_chain(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return audit_logger.verify_chain()


# -------------------------------------------------------------
# DEMO_MODE endpoints (Section 12, 13)
# -------------------------------------------------------------
@app.post("/audit/demo/tamper")
async def audit_demo_tamper(x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    try:
        res = audit_logger.demo_tamper()
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/demo/reset")
async def demo_reset(x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    # Restore any tampered row
    audit_logger.demo_restore_tamper()
    # Reset approvals, ledger, decisions
    approvals_mgr.reset_approvals()
    ledger.reset_ledger()
    with sqlite3.connect("guard.db") as conn:
        conn.execute("DELETE FROM decisions")
        conn.commit()
    # Reseed tools.db
    from tools.db import reseed_tools_db
    reseed_tools_db()
    # Reset clock
    clock.reset()
    return {"status": "demo_environment_reset_complete"}


@app.post("/demo/clock")
async def demo_clock_adjust(offset_seconds: float = Query(...), x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    clock.set_offset(offset_seconds)
    return {"status": "offset_applied", "current_time": clock.now_iso()}


# -------------------------------------------------------------
# AgentGuard AI v2: Control Plane, Streaming, Metrics, Jobs & Cost Ops
# -------------------------------------------------------------
def _sse_event(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/v2/authorize/stream")
async def authorize_stream_v2(
    request: ActionRequest,
    x_service_key: Optional[str] = Header(None),
):
    if x_service_key:
        verify_service_key(x_service_key)

    async def event_generator():
        t_start = time.monotonic()

        # Stage 1: Context resolved
        agent = agent_reg.get(request.agent_id, tenant_id=request.tenant_id)
        resource = res_reg.get(request.target, tenant_id=request.tenant_id)
        is_known = res_reg.is_known(request.target, tenant_id=request.tenant_id)
        yield _sse_event("stage", {
            "stage": "context_resolved",
            "ms": round((time.monotonic() - t_start) * 1000.0, 2),
        })

        # Stage 2: Deterministic policy & risk
        matched = rules_engine.evaluate_all(request, agent, resource, is_known)
        hard_block = any(p.severity == DecisionOutcome.BLOCK for p in matched)
        det_score, _, factors, det_decision = risk_engine.evaluate(request, agent, resource, is_known)
        yield _sse_event("stage", {
            "stage": "deterministic_policy",
            "decision": "BLOCK" if hard_block else det_decision.value,
            "score": det_score,
            "ms": round((time.monotonic() - t_start) * 1000.0, 2),
        })

        # Stage 3: Advisory LLM Control Plane (routing + cache + fallback + streaming tokens)
        t_llm = time.monotonic()
        resolved_ctx = {
            "agent": agent.to_dict() if agent else {},
            "resource": resource.to_dict() if resource else {"environment": "unknown", "data_class": "unknown"},
        }
        canonical_action = {
            "tenant_id": request.tenant_id,
            "agent_id": request.agent_id,
            "action": request.action.value,
            "target": request.target,
            "params": request.params,
            "source": request.source.model_dump(),
        }
        policy_ver = get_policy_version(tenant_id=request.tenant_id, rag_engine=rag_engine)
        rag_chunks, rag_citations, _ = rag_engine.retrieve(
            action=request.action.value,
            target=request.target,
            department=agent.department if agent else "",
            top_k=3,
            tenant_id=request.tenant_id,
        )
        analyzer_result, analyzer_status, provider_used = await analyzer_v2.analyze(
            canonical_action=canonical_action,
            resolved_context=resolved_ctx,
            risk_factors=factors,
            retrieved_policy_chunks=rag_chunks,
            content_excerpt=request.source.content_excerpt,
            deterministic_score=det_score,
            deterministic_decision="BLOCK" if hard_block else det_decision.value,
            policy_version=policy_ver,
        )
        routing = analyzer_v2.last_routing
        llm_resp = analyzer_v2.last_response

        yield _sse_event("route", {
            "tier": routing.tier.value if routing else "tier_0",
            "provider": provider_used,
            "cache": llm_resp.cache_hit if llm_resp else "miss",
            "difficulty_score": routing.difficulty_score if routing else 0.0,
        })

        # Stream reasoning tokens incrementally
        consequences_text = "; ".join(analyzer_result.get("consequences", [])) or "Deterministic evaluation complete."
        words = consequences_text.split(" ")
        first_token_ms = None
        for idx, word in enumerate(words):
            if first_token_ms is None:
                first_token_ms = round((time.monotonic() - t_llm) * 1000.0, 2)
            chunk_text = word + (" " if idx < len(words) - 1 else "")
            yield _sse_event("token", {
                "delta": chunk_text,
                "ttft_ms": first_token_ms,
            })
            await asyncio.sleep(0)

        # Stage 4: Final Pipeline Evaluation (preserves I1-I12)
        analyzer_payload = dict(analyzer_result)
        analyzer_payload["status"] = analyzer_status
        eval_resp = pipeline.evaluate(
            request,
            analyzer_output=analyzer_payload,
            rag_citations=rag_citations,
        )
        total_ms = round((time.monotonic() - t_start) * 1000.0, 2)
        ttft_ms = first_token_ms or total_ms

        in_tok = llm_resp.usage.input_tokens if llm_resp else 0
        out_tok = llm_resp.usage.output_tokens if llm_resp else 0
        cost_usd = llm_resp.usage.cost_usd if llm_resp else 0.0
        saved_cache_usd = llm_resp.usage.saved_by_cache_usd if llm_resp else 0.0
        prefix_ratio = llm_resp.usage.prefix_cache_ratio if llm_resp else 0.0
        cache_hit = llm_resp.cache_hit if llm_resp else "miss"
        tier_val = routing.tier.value if routing else "tier_0"

        metrics_v2.record(
            ttft_ms=ttft_ms,
            total_latency_ms=total_ms,
            tokens_per_second=(out_tok / max(0.001, total_ms / 1000.0)) if out_tok else 0.0,
            tier=tier_val,
            provider=provider_used,
            cache_hit=cache_hit,
            prefix_cache_ratio=prefix_ratio,
        )
        cost_ledger_v2.record(
            decision_id=eval_resp.decision_id,
            tenant_id=request.tenant_id,
            agent_id=request.agent_id,
            tier=tier_val,
            provider=provider_used,
            cache_hit=cache_hit,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost_usd,
            saved_by_cache_usd=saved_cache_usd,
        )

        yield _sse_event("decision", {
            "decision_id": eval_resp.decision_id,
            "final_decision": eval_resp.decision.value,
            "risk_score": eval_resp.risk_score,
            "decision_source": eval_resp.decision_source,
            "action_hash": eval_resp.action_hash,
            "approval_id": eval_resp.approval_id,
            "cost_usd": cost_usd,
            "ttft_ms": ttft_ms,
            "total_ms": total_ms,
        })

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/v2/metrics")
async def get_metrics_v2(tenant_id: Optional[str] = Query(None)):
    vllm_stats = await vllm_adapter_v2.get_telemetry()
    return {
        "inference": metrics_v2.summary(),
        "cache_stats": analyzer_v2.semantic_cache.stats(),
        "circuit_breakers": analyzer_v2.fallback_executor.circuit_states(),
        "rate_limits": analyzer_v2.rate_limiter.snapshot(),
        "profile": profile_mgr_v2.to_dict(),
        "vllm": vllm_stats,
        "cost": cost_ledger_v2.summary(tenant_id=tenant_id),
    }


class ProfileSwitchBody(BaseModel):
    profile: str


@app.post("/v2/profile")
async def switch_profile_v2(body: ProfileSwitchBody):
    try:
        profile_mgr_v2.set_profile(body.profile)
        return profile_mgr_v2.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class AsyncJobBody(BaseModel):
    tenant_id: str = "demo"
    payload: Dict[str, Any] = {}
    run_immediately: bool = True


@app.post("/v2/jobs/policy-replay")
async def enqueue_policy_replay_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("policy_replay", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@app.post("/v2/jobs/redteam-suite")
async def enqueue_redteam_suite_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("redteam_suite", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@app.post("/v2/jobs/batch-audit")
async def enqueue_batch_audit_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("batch_audit", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@app.get("/v2/jobs")
async def list_jobs_v2(tenant_id: Optional[str] = Query(None), limit: int = Query(50, ge=1, le=200)):
    return {"jobs": job_queue_v2.list_jobs(tenant_id=tenant_id, limit=limit)}


@app.get("/v2/jobs/{job_id}")
async def get_job_v2(job_id: str, tenant_id: Optional[str] = Query(None)):
    job = job_queue_v2.get_job(job_id, tenant_id=tenant_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/v2/cost/compare")
async def compare_cost_v2(body: CostComparisonRequest):
    return compare_gpu_vs_api(body)


@app.get("/v2/cost/summary")
async def cost_summary_v2(tenant_id: Optional[str] = Query(None)):
    return cost_ledger_v2.summary(tenant_id=tenant_id)
