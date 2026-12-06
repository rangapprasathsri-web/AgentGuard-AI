from __future__ import annotations

import json
import sqlite3
from typing import Optional
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from common.clock import clock
from common.schemas import (
    ActionRequest,
    ApprovalDecisionRequest,
    DecisionOutcome,
    EvaluationResponse,
)
from guard.state import (
    approvals_mgr,
    audit_logger,
    ledger,
    pipeline,
    require_role,
    tenant_store,
    verify_service_key,
)

router = APIRouter()


class AuthorizeBody(BaseModel):
    request: ActionRequest
    approval_id: str


class ConfirmBody(BaseModel):
    decision_id: str
    outcome: str


@router.post("/guard/evaluate", response_model=EvaluationResponse)
async def evaluate_action(
    request: ActionRequest,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    resp = pipeline.evaluate(request)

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


@router.post("/guard/authorize")
async def authorize_action(
    body: AuthorizeBody,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    dec, reason, auth_payload, _ = pipeline.authorize(body.request, body.approval_id)
    if dec == DecisionOutcome.BLOCK:
        audit_logger.append_event(
            event_type="security_signal",
            payload={"signal": reason, "approval_id": body.approval_id},
        )
        raise HTTPException(status_code=403, detail={"status": "blocked", "reason": reason})
    return auth_payload


@router.post("/guard/confirm")
async def confirm_action(
    body: ConfirmBody,
    x_service_key: Optional[str] = Header(None),
):
    verify_service_key(x_service_key)
    success = ledger.confirm_reservation(body.decision_id, body.outcome)
    return {"status": "confirmed", "reservation_updated": success}


@router.get("/decisions")
async def list_decisions(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    with sqlite3.connect("guard.db") as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("SELECT * FROM decisions ORDER BY created_at DESC LIMIT 100")
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r["response"] = json.loads(r["response_json"])
        return rows


@router.get("/decisions/{id}")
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


@router.get("/approvals")
async def list_approvals(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return approvals_mgr.list_approvals()


@router.get("/approvals/{id}")
async def get_approval(id: str, x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin", "agent"], x_role)
    appr = approvals_mgr.get_approval(id)
    if not appr:
        raise HTTPException(status_code=404, detail="Approval not found")
    return appr


@router.post("/approvals/{id}/decide")
async def decide_approval(
    id: str,
    body: ApprovalDecisionRequest,
    authorization: Optional[str] = Header(None),
):
    if not authorization or not authorization.startswith("Bearer "):
        audit_logger.append_event(
            event_type="security_signal",
            payload={"signal": "unauthorized_approve_attempt", "approval_id": id},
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
            payload={"signal": "invalid_approver_token", "approval_id": id},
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

