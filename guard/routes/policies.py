from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Header, HTTPException

from common.schemas import AgentStatusUpdate
from guard.policy_version import get_policy_version
from guard.state import agent_reg, audit_logger, require_role, res_reg

router = APIRouter()


@router.get("/agents")
async def list_agents(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return agent_reg.all_agents()


@router.post("/admin/agents/{agent_id}/status")
async def set_agent_status(
    agent_id: str,
    update: AgentStatusUpdate,
    x_role: Optional[str] = Header(None),
    x_actor: Optional[str] = Header(None),
):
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


@router.get("/resources")
async def list_resources(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return res_reg.all_resources()


@router.get("/policy/version")
async def policy_version(x_role: Optional[str] = Header(None)):
    require_role(["approver", "admin"], x_role)
    return {"policy_version": get_policy_version()}

