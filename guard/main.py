from __future__ import annotations

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from common.secrets import get_validated_secret
from guard.routes import approvals, audit, health, policies, tenants, v2

# Enforce fail-closed secret validation on every guard.main import
get_validated_secret("SERVICE_KEY")
get_validated_secret("AUDIT_HMAC_KEY")
from guard.state import (
    AUDIT_HMAC_KEY,
    SERVICE_KEY,
    agent_reg,
    analyzer_v2,
    approvals_mgr,
    audit_logger,
    cost_ledger_v2,
    init_decisions_table,
    job_queue_v2,
    job_worker_v2,
    ledger,
    metrics_v2,
    pipeline,
    profile_mgr_v2,
    rag_engine,
    res_reg,
    risk_engine,
    rules_engine,
    tenant_store,
    token_issuer,
    vllm_adapter_v2,
)

MAX_REQUEST_BYTES = int(os.getenv("MAX_REQUEST_BYTES", str(1024 * 1024)))  # 1 MiB


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_decisions_table()
    yield


app = FastAPI(title="AgentGuard AI - Guard Service", lifespan=lifespan)

cors_origins_env = os.getenv("AGENTGUARD_CORS_ORIGINS", "")
if cors_origins_env:
    allowed_origins = [
        orig.strip() for orig in cors_origins_env.split(",") if orig.strip() and orig.strip() != "*"
    ]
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


@app.middleware("http")
async def security_and_size_middleware(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BYTES:
        return JSONResponse(status_code=413, content={"detail": "payload_too_large"})

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.include_router(health.router)
app.include_router(tenants.router)
app.include_router(approvals.router)
app.include_router(policies.router)
app.include_router(audit.router)
app.include_router(v2.router)

__all__ = [
    "app",
    "SERVICE_KEY",
    "AUDIT_HMAC_KEY",
    "tenant_store",
    "agent_reg",
    "res_reg",
    "rules_engine",
    "risk_engine",
    "ledger",
    "approvals_mgr",
    "audit_logger",
    "rag_engine",
    "token_issuer",
    "pipeline",
    "analyzer_v2",
    "metrics_v2",
    "profile_mgr_v2",
    "vllm_adapter_v2",
    "job_queue_v2",
    "job_worker_v2",
    "cost_ledger_v2",
]
