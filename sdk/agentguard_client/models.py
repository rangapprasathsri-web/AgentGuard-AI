from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Decision:
    """
    Represents an evaluation decision returned by AgentGuard.
    Note: SDK contains no policy or risk scoring logic (Invariant I17).
    """
    outcome: str  # ALLOW | REVIEW | BLOCK
    decision_id: str
    risk_score: int
    risk_level: str
    action_hash: str
    policy_version: str
    tenant_id: str = "demo"
    approval_id: Optional[str] = None
    auth_token: Optional[str] = None
    reasons: List[str] = field(default_factory=list)
    raw_response: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_allowed(self) -> bool:
        return self.outcome == "ALLOW"

    @property
    def is_review(self) -> bool:
        return self.outcome == "REVIEW"

    @property
    def is_blocked(self) -> bool:
        return self.outcome == "BLOCK"
