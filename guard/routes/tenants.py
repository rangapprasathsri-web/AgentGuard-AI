from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from auth.firebase_auth import current_owner, sensitive_owner
from common.schemas import TenantRegisterRequest, TenantRegisterResponse
from guard.state import (
    audit_logger,
    pipeline,
    rate_limiter_ip,
    rate_limiter_uid,
    require_role,
    tenant_store,
)

router = APIRouter()


class OwnerTenantRegisterRequest(BaseModel):
    company: Optional[str] = None
    company_name: Optional[str] = None
    owner_email: Optional[str] = None
    contact_email: Optional[str] = None
    domain: Optional[str] = None


class ConnectCodeRequest(BaseModel):
    company: str
    state: str
    return_url: str
    tenant_id: Optional[str] = None


class ConnectExchangeRequest(BaseModel):
    code: str
    state: str
    return_url: str


class DocumentUploadRequest(BaseModel):
    filename: str
    category: str
    content_base64: Optional[str] = None
    text: Optional[str] = None


class TenantAgentUpsertRequest(BaseModel):
    agent_id: str
    department: str
    permissions: List[Dict[str, Any]]
    baseline: Dict[str, Any]
    status: Optional[str] = "active"


class TenantResourceUpsertRequest(BaseModel):
    target: str
    environment: Optional[str] = "production"
    data_class: Optional[str] = "confidential"
    record_count: Optional[int] = 1
    reversible: Optional[bool] = True


@router.post("/guard/tenants/register", response_model=TenantRegisterResponse)
async def register_tenant(req: TenantRegisterRequest):
    tenant_id, api_key = tenant_store.register_tenant(req.company, req.owner_email)
    approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")
    return TenantRegisterResponse(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        gateway_url="http://localhost:8002",
    )


@router.post("/tenants/register", response_model=TenantRegisterResponse)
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
    audit_logger.append_event(
        event_type="tenant_registered",
        tenant_id=tenant_id,
        payload={"tenant_id": tenant_id, "owner_uid": owner["uid"], "company": company, "status": "ACTIVE"},
    )
    return TenantRegisterResponse(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        gateway_url="http://localhost:8002",
    )


@router.post("/tenants/{id}/verify")
async def verify_tenant_endpoint(id: str, x_role: Optional[str] = Header(None)):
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


@router.post("/tenants/{id}/keys")
async def create_tenant_key_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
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


@router.get("/tenants/mine")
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


@router.post("/tenants/{id}/rotate-key")
@router.post("/tenants/{id}/keys/rotate")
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
                payload={"signal": "unauthorized_tenant_rotate", "target_tenant": id, "caller_uid": owner["uid"]},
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


@router.post("/tenants/{id}/revoke-key")
@router.post("/tenants/{id}/keys/revoke")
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
                payload={"signal": "unauthorized_tenant_revoke", "target_tenant": id, "caller_uid": owner["uid"]},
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


@router.post("/tenants/{id}/documents")
async def upload_tenant_document_endpoint(
    id: str,
    body: DocumentUploadRequest,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin"], x_role)
    if body.content_base64:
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


@router.get("/tenants/{id}/documents")
async def list_tenant_documents_endpoint(
    id: str,
    category: Optional[str] = None,
    x_role: Optional[str] = Header(None),
):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.list_documents(id, category=category)


@router.get("/tenants/{id}/onboarding-checklist")
async def get_onboarding_checklist_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.get_onboarding_checklist(id)


@router.post("/tenants/{id}/confirm-onboarding")
async def confirm_onboarding_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin"], x_role)
    tenant_store.confirm_onboarding(id)
    return {"tenant_id": id, "confirmed_by_admin": True}


@router.post("/tenants/{id}/go-live")
async def go_live_endpoint(id: str, x_role: Optional[str] = Header(None)):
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


@router.get("/tenants/{id}/agents")
async def list_tenant_agents_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.get_agents(id)


@router.post("/tenants/{id}/agents")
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


@router.get("/tenants/{id}/resources")
async def list_tenant_resources_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.get_resources(id)


@router.post("/tenants/{id}/resources")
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


@router.get("/tenants/{id}/limits")
async def get_tenant_limits_endpoint(
    id: str,
    x_role: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
):
    default_limits = {
        "tenant_id": id,
        "max_single_refund": 50000,
        "daily_cumulative_cap": 200000,
        "payment_review_threshold": 10000,
        "payment_hard_block": 50000,
        "currency": "INR",
    }
    if x_role in ("admin", "tenant_admin", "approver"):
        return tenant_store.get_tenant_limits(id) or default_limits
    if authorization and authorization.startswith("Bearer "):
        owner = await current_owner(authorization=authorization)
        t = tenant_store.get_tenant(id)
        if not t:
            raise HTTPException(status_code=404, detail="tenant_not_found")
        if t.get("owner_uid") != owner["uid"]:
            raise HTTPException(status_code=403, detail="forbidden_tenant_owner_mismatch")
        return tenant_store.get_tenant_limits(id) or default_limits
    raise HTTPException(status_code=403, detail="forbidden_role_or_unauthorized")


@router.put("/tenants/{id}/limits")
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


@router.post("/tenants/{id}/suggest-rules")
async def suggest_rules_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin"], x_role)
    return {"tenant_id": id, "drafts": tenant_store.suggest_rule_drafts(id)}


@router.get("/tenants/{id}/rules/drafts")
async def list_rule_drafts_endpoint(id: str, x_role: Optional[str] = Header(None)):
    require_role(["admin", "tenant_admin", "approver"], x_role)
    return tenant_store.list_rule_drafts(id)


@router.get("/auth/public-key")
async def get_guard_public_key():
    return {"public_key": pipeline.token_issuer.get_public_key_hex()}


@router.post("/connect/code")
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
        tenant_id, api_key = tenant_store.register_tenant(req.company, owner["email"], owner_uid=owner["uid"])
        approver_token = tenant_store.register_approver(tenant_id, "Default Approver", "approver")

    code = tenant_store.create_connect_code(
        tenant_id=tenant_id,
        api_key=api_key,
        approver_token=approver_token,
        state=req.state,
        return_url=req.return_url,
    )
    sep = "&" if "?" in req.return_url else "?"
    return {"code": code, "redirect_url": f"{req.return_url}{sep}code={code}&state={req.state}"}


@router.post("/connect/exchange")
async def exchange_connect_code(req: ConnectExchangeRequest):
    res = tenant_store.exchange_connect_code(req.code, req.state, req.return_url)
    if not res:
        raise HTTPException(status_code=400, detail="invalid_or_expired_connect_code")
    return res

