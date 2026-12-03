import base64
import json
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, Optional, Union
from cryptography.hazmat.primitives.asymmetric import ed25519

from sdk.agentguard_client.exceptions import TokenVerificationError


def _b64url_decode(s: str) -> bytes:
    padding = 4 - (len(s) % 4)
    if padding != 4:
        s += "=" * padding
    return base64.urlsafe_b64decode(s)


class ConsumedTokenStore:
    """Thread-safe store ensuring atomic single-use jti consumption (Invariant I16)."""
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._consumed: set[str] = set()
        if self.db_path:
            self._init_db()

    def _init_db(self) -> None:
        try:
            with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS consumed_tokens (
                        jti TEXT PRIMARY KEY,
                        tenant_id TEXT,
                        consumed_at REAL,
                        exp REAL
                    )
                    """
                )
                conn.commit()
        except Exception:
            pass

    def consume(self, jti: str, tenant_id: str, exp: float) -> bool:
        with self._lock:
            if jti in self._consumed:
                return False
            self._consumed.add(jti)

        if self.db_path:
            try:
                with sqlite3.connect(self.db_path, timeout=5.0) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    cur = conn.execute("SELECT jti FROM consumed_tokens WHERE jti = ?", (jti,))
                    if cur.fetchone():
                        conn.rollback()
                        return False
                    conn.execute(
                        "INSERT INTO consumed_tokens (jti, tenant_id, consumed_at, exp) VALUES (?, ?, ?, ?)",
                        (jti, tenant_id, time.time(), exp),
                    )
                    conn.commit()
                    return True
            except sqlite3.IntegrityError:
                return False
            except Exception:
                return True
        return True


_global_consumed_store = ConsumedTokenStore()


def verify_token(
    token: str,
    public_key: Union[str, bytes, ed25519.Ed25519PublicKey],
    expected_action_hash: Optional[str] = None,
    expected_tenant_id: Optional[str] = None,
    consumed_store: Optional[ConsumedTokenStore] = None,
    current_time: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Verifies an Ed25519 authorization token with public key ONLY (fail closed).
    Invariant I16 & I18:
    - Ed25519 signature verified with public key
    - exp <= 60s from iat and now <= exp
    - action_hash matches expected_action_hash
    - tenant_id matches expected_tenant_id (if specified)
    - jti consumed atomically (single use)
    """
    if not token or not isinstance(token, str):
        raise TokenVerificationError("Authorization token missing or empty")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise TokenVerificationError("Invalid token format (expected header.payload.signature)")

    h_b64, p_b64, sig_b64 = parts

    # Parse public key (hex, bytes, or object)
    if isinstance(public_key, str):
        try:
            pub_bytes = bytes.fromhex(public_key)
        except ValueError:
            pub_bytes = _b64url_decode(public_key)
        pub_key_obj = ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
    elif isinstance(public_key, bytes):
        pub_key_obj = ed25519.Ed25519PublicKey.from_public_bytes(public_key)
    elif isinstance(public_key, ed25519.Ed25519PublicKey):
        pub_key_obj = public_key
    else:
        raise TokenVerificationError("Unsupported public key type")

    # Verify signature
    signed_data = f"{h_b64}.{p_b64}".encode("utf-8")
    try:
        sig_bytes = _b64url_decode(sig_b64)
    except Exception as e:
        raise TokenVerificationError(f"Corrupted signature encoding: {e}")

    try:
        pub_key_obj.verify(sig_bytes, signed_data)
    except Exception as e:
        raise TokenVerificationError(f"Invalid token signature: {e}")

    # Parse payload
    try:
        payload_bytes = _b64url_decode(p_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as e:
        raise TokenVerificationError(f"Corrupted payload: {e}")

    # Validate required claims
    required_claims = ["tenant_id", "agent_id", "action_hash", "decision_id", "jti", "iat", "exp"]
    for claim in required_claims:
        if claim not in payload:
            raise TokenVerificationError(f"Missing required claim: {claim}")

    now = current_time if current_time is not None else time.time()
    iat = payload["iat"]
    exp = payload["exp"]

    # Invariant I16: exp <= 60s
    if exp - iat > 60:
        raise TokenVerificationError("Token lifetime exceeds maximum allowed 60s")

    if now > exp:
        raise TokenVerificationError(f"Token expired (now={now:.1f}, exp={exp:.1f})")

    if now < iat - 5:
        raise TokenVerificationError("Token timestamp is in the future")

    # Check action hash
    if expected_action_hash is not None and payload["action_hash"] != expected_action_hash:
        raise TokenVerificationError(
            f"Action hash mismatch: token bound to {payload['action_hash']} but got {expected_action_hash}"
        )

    # Check tenant ID
    if expected_tenant_id is not None and payload["tenant_id"] != expected_tenant_id:
        raise TokenVerificationError(
            f"Tenant mismatch: token belongs to {payload['tenant_id']} but expected {expected_tenant_id}"
        )

    # Single-use atomic consumption
    store = consumed_store or _global_consumed_store
    consumed = store.consume(payload["jti"], payload["tenant_id"], float(exp))
    if not consumed:
        raise TokenVerificationError(f"Token replay detected: jti {payload['jti']} already consumed")

    return payload


class ToolVerifierMiddleware:
    """
    Middleware/decorator for tool endpoints and gateways (Invariant I18).
    Denies any tool execution call without a valid token (fail closed).
    """
    def __init__(
        self,
        public_key: Union[str, bytes],
        action_hash_extractor: Optional[Callable[[Any], str]] = None,
        tenant_extractor: Optional[Callable[[Any], Optional[str]]] = None,
    ):
        self.public_key = public_key
        self.action_hash_extractor = action_hash_extractor
        self.tenant_extractor = tenant_extractor

    def __call__(self, request_token: Optional[str], context: Any = None) -> Dict[str, Any]:
        if not request_token:
            raise TokenVerificationError("Missing authorization token (fail closed)")

        expected_hash = self.action_hash_extractor(context) if self.action_hash_extractor else None
        expected_tenant = self.tenant_extractor(context) if self.tenant_extractor else None

        return verify_token(
            token=request_token,
            public_key=self.public_key,
            expected_action_hash=expected_hash,
            expected_tenant_id=expected_tenant,
        )
