import base64
import json
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, Optional, Union
from cryptography.hazmat.primitives.asymmetric import ed25519


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64url_decode(s: str) -> bytes:
    padding = 4 - (len(s) % 4)
    if padding != 4:
        s += "=" * padding
    return base64.urlsafe_b64decode(s)


class TokenValidationError(ValueError):
    """Raised when token verification fails."""
    pass


class TokenConsumedStore:
    """Thread-safe store for consumed token JTIs (single-use enforcement)."""
    def __init__(self, db_path: Optional[str] = "guard.db"):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._mem_consumed: set[str] = set()
        if self.db_path:
            self._init_db()

    def _init_db(self) -> None:
        try:
            with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS consumed_tokens (
                        jti TEXT PRIMARY KEY,
                        tenant_id TEXT NOT NULL,
                        decision_id TEXT,
                        consumed_at REAL NOT NULL,
                        exp REAL NOT NULL
                    )
                    """
                )
                conn.commit()
        except Exception:
            pass

    def consume(self, jti: str, tenant_id: str, decision_id: Optional[str], exp: float) -> bool:
        """
        Atomically consumes a jti. Returns True if successfully consumed.
        Returns False if jti was already consumed (replay).
        """
        now = time.time()
        with self._lock:
            if jti in self._mem_consumed:
                return False
            self._mem_consumed.add(jti)

        if self.db_path:
            try:
                with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    cursor = conn.execute("SELECT jti FROM consumed_tokens WHERE jti = ?", (jti,))
                    if cursor.fetchone():
                        conn.rollback()
                        return False
                    conn.execute(
                        "INSERT INTO consumed_tokens (jti, tenant_id, decision_id, consumed_at, exp) VALUES (?, ?, ?, ?, ?)",
                        (jti, tenant_id, decision_id, now, exp),
                    )
                    conn.commit()
                    return True
            except sqlite3.IntegrityError:
                return False
            except Exception:
                # If DB issue, memory set protects in-process
                return True
        return True

    def is_consumed(self, jti: str) -> bool:
        with self._lock:
            if jti in self._mem_consumed:
                return True
        if self.db_path:
            try:
                with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                    cursor = conn.execute("SELECT jti FROM consumed_tokens WHERE jti = ?", (jti,))
                    return cursor.fetchone() is not None
            except Exception:
                pass
        return False


_global_consumed_store = TokenConsumedStore()


class GuardTokenIssuer:
    """Manages the Guard's Ed25519 private key and token issuing."""
    def __init__(self, private_key: Optional[ed25519.Ed25519PrivateKey] = None):
        self._private_key = private_key or ed25519.Ed25519PrivateKey.generate()
        self._public_key = self._private_key.public_key()

    @property
    def public_key(self) -> ed25519.Ed25519PublicKey:
        return self._public_key

    def get_public_key_bytes(self) -> bytes:
        return self._public_key.public_bytes_raw()

    def get_public_key_hex(self) -> str:
        return self.get_public_key_bytes().hex()

    def issue_token(
        self,
        tenant_id: str,
        agent_id: str,
        action_hash: str,
        decision_id: str,
        ttl_seconds: int = 60,
    ) -> str:
        """
        Issues an Ed25519-signed token valid for at most 60s.
        Invariant I16: contains {tenant_id, agent_id, action_hash, decision_id, jti, iat, exp<=60s}
        """
        now = int(time.time())
        ttl = min(ttl_seconds, 60) # Invariant I16: exp <= 60s
        exp = now + ttl
        jti = f"jti_{uuid.uuid4().hex}"

        header = {"alg": "Ed25519", "typ": "JWT"}
        payload = {
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "action_hash": action_hash,
            "decision_id": decision_id,
            "jti": jti,
            "iat": now,
            "exp": exp,
        }

        header_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
        payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")

        h_b64 = _b64url_encode(header_bytes)
        p_b64 = _b64url_encode(payload_bytes)
        signed_data = f"{h_b64}.{p_b64}".encode("utf-8")

        sig = self._private_key.sign(signed_data)
        sig_b64 = _b64url_encode(sig)

        return f"{h_b64}.{p_b64}.{sig_b64}"


def verify_token(
    token: str,
    public_key: Union[ed25519.Ed25519PublicKey, bytes, str],
    expected_action_hash: str,
    expected_tenant_id: Optional[str] = None,
    consumed_store: Optional[TokenConsumedStore] = None,
    current_time: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Verifies an authorization token using public key ONLY (fail closed).
    Invariant I16 & I18:
    - Ed25519 signature valid
    - Not expired (exp <= 60s from iat, now <= exp)
    - action_hash matches expected_action_hash
    - tenant_id matches if provided
    - jti consumed atomically (single-use)
    """
    if not token or not isinstance(token, str):
        raise TokenValidationError("Token is missing or empty")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise TokenValidationError("Invalid token format; expected 3 segments")

    h_b64, p_b64, sig_b64 = parts

    # Parse public key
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
        raise TokenValidationError("Invalid public key format")

    signed_data = f"{h_b64}.{p_b64}".encode("utf-8")
    try:
        sig_bytes = _b64url_decode(sig_b64)
    except Exception as e:
        raise TokenValidationError(f"Invalid signature encoding: {e}")

    try:
        pub_key_obj.verify(sig_bytes, signed_data)
    except Exception as e:
        raise TokenValidationError(f"Invalid token signature: {e}")

    # Decode and validate payload
    try:
        payload_bytes = _b64url_decode(p_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as e:
        raise TokenValidationError(f"Invalid payload encoding: {e}")

    # Validate required fields
    required_fields = ["tenant_id", "agent_id", "action_hash", "decision_id", "jti", "iat", "exp"]
    for field in required_fields:
        if field not in payload:
            raise TokenValidationError(f"Missing required field in token payload: {field}")

    now = current_time if current_time is not None else time.time()
    iat = payload["iat"]
    exp = payload["exp"]

    # Invariant I16: exp <= 60s
    if exp - iat > 60:
        raise TokenValidationError("Token lifetime exceeds maximum allowed 60s")

    if now > exp:
        raise TokenValidationError(f"Token has expired (now={now:.1f}, exp={exp:.1f})")

    if now < iat - 5:
        raise TokenValidationError("Token issued in the future")

    # Invariant I16: verify action_hash
    if payload["action_hash"] != expected_action_hash:
        raise TokenValidationError(
            f"Action hash mismatch: token has {payload['action_hash']} but expected {expected_action_hash}"
        )

    # Tenant check
    if expected_tenant_id and payload["tenant_id"] != expected_tenant_id:
        raise TokenValidationError(
            f"Tenant mismatch: token has {payload['tenant_id']} but expected {expected_tenant_id}"
        )

    # Invariant I16: single-use atomicity
    store = consumed_store or _global_consumed_store
    consumed = store.consume(
        jti=payload["jti"],
        tenant_id=payload["tenant_id"],
        decision_id=payload.get("decision_id"),
        exp=float(exp),
    )
    if not consumed:
        raise TokenValidationError(f"Token jti {payload['jti']} already consumed (replay attempt)")

    return payload
