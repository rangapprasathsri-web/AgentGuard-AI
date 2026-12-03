import hashlib
import json
import time
from typing import Any, Dict, List, Optional
import httpx

from sdk.agentguard_client.exceptions import (
    GuardDeniedError,
    GuardUnreachableError,
    LicenseError,
)
from sdk.agentguard_client.models import Decision


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _compute_action_hash(agent_id: str, action: str, target: str, params: Dict[str, Any]) -> str:
    payload = {
        "action": action,
        "agent_id": agent_id,
        "params": params,
        "target": target,
    }
    canonical_str = _canonical_json(payload)
    return hashlib.sha256(canonical_str.encode("utf-8")).hexdigest()


class AgentGuardClient:
    """
    Embedded SDK Client for AgentGuard (Invariant I17).
    
    CRITICAL: Contains NO policy, risk or analyzer logic and NO private keys.
    It strictly builds the action request, binds the expected action hash,
    calls the hosted Guard, and returns the decision. Protection comes from
    keeping all evaluation logic server-side in the Guard.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "http://localhost:8001",
        timeout: float = 5.0,
        license_key: Optional[str] = None,
    ):
        if not api_key:
            raise ValueError("API key must be provided")

        # License key check (Packaging / Commercial compliance)
        if license_key is not None:
            if not license_key.startswith("ag_lic_") or len(license_key) < 16:
                raise LicenseError("Invalid AgentGuard license key format")

        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.license_key = license_key

    def evaluate(
        self,
        agent_id: str,
        action: str,
        target: str,
        params: Optional[Dict[str, Any]] = None,
        source: Optional[Dict[str, Any]] = None,
        tenant_id: Optional[str] = None,
    ) -> Decision:
        """
        Submits an action to Guard for evaluation.
        Computes action hash to ensure token is cryptographically bound to it.
        Fail closed on any connection error, timeout, or invalid response (Invariant I17).
        """
        params_dict = params or {}
        action_hash = _compute_action_hash(agent_id, action, target, params_dict)

        payload = {
            "tenant_id": tenant_id or "demo",
            "agent_id": agent_id,
            "action": action,
            "target": target,
            "params": params_dict,
            "source": source or {"type": "agent_internal"},
            "action_hash": action_hash,
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-API-Key": self.api_key,
            "X-AgentGuard-Tenant": tenant_id or "demo",
            "X-Actor": agent_id,
            "X-Role": "agent",
        }

        # Guard evaluate endpoint
        url = f"{self.base_url}/guard/evaluate"

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
                
                # Check for HTTP errors
                if resp.status_code == 403:
                    data = resp.json()
                    return Decision(
                        outcome="BLOCK",
                        decision_id=data.get("decision_id", "block_403"),
                        risk_score=data.get("risk_score", 100),
                        risk_level="HIGH",
                        action_hash=action_hash,
                        policy_version=data.get("policy_version", "unknown"),
                        tenant_id=tenant_id or "demo",
                        reasons=[str(data.get("detail", "forbidden"))],
                        raw_response=data,
                    )
                
                resp.raise_for_status()
                data = resp.json()

        except (httpx.ConnectError, httpx.TimeoutException, httpx.RequestError) as e:
            # Fail closed when Guard is unreachable (Invariant I17)
            raise GuardUnreachableError(f"Guard unreachable at {url}: {e}") from e
        except Exception as e:
            raise GuardUnreachableError(f"Guard evaluation failed: {e}") from e

        outcome = data.get("decision", "BLOCK")
        token = data.get("auth_token") or data.get("token")

        return Decision(
            outcome=outcome,
            decision_id=data.get("decision_id", ""),
            risk_score=data.get("risk_score", 0),
            risk_level=data.get("risk_level", "LOW"),
            action_hash=data.get("action_hash", action_hash),
            policy_version=data.get("policy_version", ""),
            tenant_id=data.get("tenant_id", tenant_id or "demo"),
            approval_id=data.get("approval_id"),
            auth_token=token,
            reasons=data.get("factors", []),
            raw_response=data,
        )

    def wait_for_approval(
        self,
        approval_id: str,
        poll_interval: float = 1.0,
        max_wait: float = 30.0,
    ) -> Decision:
        """
        Polls Guard for approval decision until resolved or timeout.
        """
        url = f"{self.base_url}/approvals/{approval_id}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Role": "agent",
        }

        start_time = time.time()
        while time.time() - start_time < max_wait:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.get(url, headers=headers)
                    if resp.status_code == 200:
                        data = resp.json()
                        status = data.get("status")
                        if status == "APPROVED":
                            # Action approved; token is available
                            return Decision(
                                outcome="ALLOW",
                                decision_id=data.get("decision_id", ""),
                                risk_score=data.get("risk_score", 0),
                                risk_level="LOW",
                                action_hash=data.get("action_hash", ""),
                                policy_version="",
                                tenant_id=data.get("tenant_id", "demo"),
                                approval_id=approval_id,
                                auth_token=data.get("auth_token") or data.get("token"),
                                reasons=[f"Approved by {data.get('approver')}"],
                                raw_response=data,
                            )
                        elif status in ("REJECTED", "EXPIRED", "VOIDED"):
                            return Decision(
                                outcome="BLOCK",
                                decision_id=data.get("decision_id", ""),
                                risk_score=100,
                                risk_level="HIGH",
                                action_hash="",
                                policy_version="",
                                tenant_id=data.get("tenant_id", "demo"),
                                approval_id=approval_id,
                                reasons=[f"Approval {status}"],
                                raw_response=data,
                            )
            except Exception as e:
                raise GuardUnreachableError(f"Failed to check approval status: {e}") from e

            time.sleep(poll_interval)

        raise GuardUnreachableError(f"Approval polling timed out after {max_wait}s")

    def authorized_call(
        self,
        agent_id: str,
        action: str,
        target: str,
        params: Optional[Dict[str, Any]] = None,
        source: Optional[Dict[str, Any]] = None,
        tenant_id: Optional[str] = None,
    ) -> str:
        """
        Evaluates the action and returns the single-use Ed25519 authorization token for the tool.
        Fails closed by raising GuardDeniedError if action is BLOCKED or not permitted.
        """
        decision = self.evaluate(
            agent_id=agent_id,
            action=action,
            target=target,
            params=params,
            source=source,
            tenant_id=tenant_id,
        )

        if not decision.is_allowed:
            raise GuardDeniedError(
                f"Action '{action}' on '{target}' denied with outcome: {decision.outcome}. Reasons: {decision.reasons}"
            )

        if not decision.auth_token:
            raise GuardDeniedError("Guard allowed action but did not issue an authorization token")

        return decision.auth_token
