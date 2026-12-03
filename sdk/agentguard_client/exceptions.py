class AgentGuardError(Exception):
    """Base exception for AgentGuard SDK."""
    pass


class GuardUnreachableError(AgentGuardError):
    """Raised when Guard service is down or unreachable (fail closed)."""
    pass


class GuardDeniedError(AgentGuardError):
    """Raised when Guard returns a BLOCK decision or denies an action."""
    pass


class TokenVerificationError(AgentGuardError):
    """Raised when token verification fails (expired, forged, wrong hash, replay)."""
    pass


class LicenseError(AgentGuardError):
    """Raised when SDK license key check fails."""
    pass
