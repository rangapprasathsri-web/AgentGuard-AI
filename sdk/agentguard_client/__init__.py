"""
AgentGuard AI - Embedded SDK (Invariant I17)
"""

from sdk.agentguard_client.client import AgentGuardClient
from sdk.agentguard_client.exceptions import (
    AgentGuardError,
    GuardDeniedError,
    GuardUnreachableError,
    LicenseError,
    TokenVerificationError,
)
from sdk.agentguard_client.models import Decision
from sdk.agentguard_client.verifier import (
    ConsumedTokenStore,
    ToolVerifierMiddleware,
    verify_token,
)

__all__ = [
    "AgentGuardClient",
    "Decision",
    "verify_token",
    "ToolVerifierMiddleware",
    "ConsumedTokenStore",
    "AgentGuardError",
    "GuardUnreachableError",
    "GuardDeniedError",
    "TokenVerificationError",
    "LicenseError",
]

__version__ = "1.0.0"
