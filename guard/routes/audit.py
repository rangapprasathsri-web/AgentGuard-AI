from __future__ import annotations

import os
import sqlite3
from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Query

from common.clock import clock
from guard.state import approvals_mgr, audit_logger, ledger, require_role

router = APIRouter()


@router.get("/audit")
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


@router.get("/audit/verify")
async def verify_audit(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return audit_logger.verify_chain()


@router.post("/audit/demo/tamper")
async def demo_tamper_audit(x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    try:
        return audit_logger.demo_tamper()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/demo/reset")
async def demo_reset(x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    audit_logger.demo_restore_tamper()
    approvals_mgr.reset_approvals()
    ledger.reset_ledger()
    with sqlite3.connect("guard.db") as conn:
        conn.execute("DELETE FROM decisions")
        conn.commit()
    from tools.db import reseed_tools_db
    reseed_tools_db()
    clock.reset()
    return {"status": "demo_environment_reset_complete"}


@router.post("/demo/clock")
async def demo_clock_adjust(offset_seconds: float = Query(...), x_role: Optional[str] = Header(None)):
    if os.getenv("DEMO_MODE", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Endpoint only available in DEMO_MODE")
    require_role(["admin"], x_role)
    clock.set_offset(offset_seconds)
    return {"status": "offset_applied", "current_time": clock.now_iso()}

