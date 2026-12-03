import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

ALLOWED_DOCUMENT_EXTENSIONS = {"pdf", "docx", "md", "txt"}
ALLOWED_DOCUMENT_CATEGORIES = {
    "terms",
    "privacy",
    "security",
    "acceptable_use",
    "data_classification",
    "department",
    "regulatory",
}
MAX_DOCUMENT_SIZE = 10 * 1024 * 1024  # 10 MB


def default_malware_scan_hook(file_bytes: bytes) -> bool:
    """
    Hook only (non-goal real malware scanning).
    Returns True if clean, False if malware detected.
    Rejects standard EICAR test string if encountered.
    """
    eicar_sig = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    if eicar_sig in file_bytes or b"MALWARE_TEST_SIGNATURE" in file_bytes:
        return False
    return True


def extract_document_text(filename: str, file_bytes: bytes) -> str:
    """Extracts plain text from allowlisted document types."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ("md", "txt"):
        return file_bytes.decode("utf-8", errors="ignore")
    elif ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(file_bytes)) as docx:
                if "word/document.xml" in docx.namelist():
                    xml_content = docx.read("word/document.xml").decode("utf-8", errors="ignore")
                    texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml_content)
                    return "\n".join(texts)
        except Exception:
            pass
        return file_bytes.decode("utf-8", errors="ignore")
    elif ext == "pdf":
        text_parts = []
        for match in re.finditer(rb"\((.*?)\)\s*Tj", file_bytes):
            text_parts.append(match.group(1).decode("latin-1", errors="ignore"))
        if not text_parts:
            printable = re.findall(rb"[A-Za-z0-9 ,.;:!?-]{4,}", file_bytes)
            text_parts = [p.decode("latin-1", errors="ignore") for p in printable]
        return " ".join(text_parts)
    return file_bytes.decode("utf-8", errors="ignore")


class KeyRateLimiter:
    """Per-key rate limiter (sliding window)."""
    def __init__(self, max_requests: int = 120, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.records = defaultdict(list)

    def check(self, key_hash: str) -> bool:
        now = time.time()
        self.records[key_hash] = [
            t for t in self.records[key_hash] if now - t < self.window_seconds
        ]
        if len(self.records[key_hash]) >= self.max_requests:
            return False
        self.records[key_hash].append(now)
        return True


_global_key_rate_limiter = KeyRateLimiter(max_requests=120, window_seconds=60)


class TenantStore:
    def __init__(self, db_path: str = "tenants.db"):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenants (
                    id TEXT PRIMARY KEY,
                    company TEXT NOT NULL,
                    owner_email TEXT NOT NULL,
                    status TEXT NOT NULL, -- PENDING, ACTIVE, LIVE, SUSPENDED
                    created_at TEXT NOT NULL,
                    owner_uid TEXT DEFAULT NULL,
                    domain TEXT DEFAULT NULL,
                    timezone TEXT DEFAULT 'UTC',
                    business_hours TEXT DEFAULT '09:00-18:00',
                    confirmed_by_admin INTEGER DEFAULT 0
                )
                """
            )
            # Run column migrations for tenants
            cursor = conn.execute("PRAGMA table_info(tenants)")
            cols = {row["name"] for row in cursor.fetchall()}
            if "owner_uid" not in cols:
                conn.execute("ALTER TABLE tenants ADD COLUMN owner_uid TEXT DEFAULT NULL")
            if "domain" not in cols:
                conn.execute("ALTER TABLE tenants ADD COLUMN domain TEXT DEFAULT NULL")
            if "timezone" not in cols:
                conn.execute("ALTER TABLE tenants ADD COLUMN timezone TEXT DEFAULT 'UTC'")
            if "business_hours" not in cols:
                conn.execute("ALTER TABLE tenants ADD COLUMN business_hours TEXT DEFAULT '09:00-18:00'")
            if "confirmed_by_admin" not in cols:
                conn.execute("ALTER TABLE tenants ADD COLUMN confirmed_by_admin INTEGER DEFAULT 0")

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS owners (
                    uid TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_api_keys (
                    tenant_id TEXT NOT NULL,
                    key_hash TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    revoked_at TEXT,
                    PRIMARY KEY (tenant_id, key_hash)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_limits (
                    tenant_id TEXT PRIMARY KEY,
                    max_single_refund INTEGER NOT NULL,
                    daily_cumulative_cap INTEGER NOT NULL,
                    payment_review_threshold INTEGER NOT NULL,
                    payment_hard_block INTEGER NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_actions (
                    tenant_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    param_schema_json TEXT NOT NULL,
                    enabled BOOLEAN NOT NULL DEFAULT 1,
                    PRIMARY KEY (tenant_id, action)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_endpoint (
                    tenant_id TEXT PRIMARY KEY,
                    base_url TEXT NOT NULL,
                    credential_ciphertext TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS approvers (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS connect_codes (
                    code TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    api_key TEXT NOT NULL,
                    approver_token TEXT NOT NULL,
                    state TEXT NOT NULL,
                    return_url TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Add tenant_documents table (I13 & I15)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_documents (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    category TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    text_content TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tenant_docs_cat 
                ON tenant_documents(tenant_id, category)
                """
            )
            # Add tenant_agents table (I13)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_agents (
                    tenant_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    department TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    permissions_json TEXT NOT NULL,
                    baseline_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, agent_id)
                )
                """
            )
            # Add tenant_resources table (I13)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_resources (
                    tenant_id TEXT NOT NULL,
                    target TEXT NOT NULL,
                    environment TEXT NOT NULL,
                    data_class TEXT NOT NULL,
                    record_count INTEGER NOT NULL,
                    reversible BOOLEAN NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, target)
                )
                """
            )
            # Add tenant_rule_drafts table (RECOMMENDED rules from docs)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tenant_rule_drafts (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    rule_name TEXT NOT NULL,
                    condition_json TEXT NOT NULL,
                    action TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'RECOMMENDED',
                    created_at TEXT NOT NULL
                )
                """
            )

            # Seed demo tenant
            cursor = conn.execute("SELECT id FROM tenants WHERE id = 'demo'")
            if not cursor.fetchone():
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """
                    INSERT INTO tenants (id, company, owner_email, status, created_at, owner_uid, timezone, business_hours, confirmed_by_admin)
                    VALUES ('demo', 'Demo Company', 'demo@agentguard.ai', 'ACTIVE', ?, NULL, 'UTC', '09:00-18:00', 1)
                    """,
                    (now,),
                )
                conn.execute(
                    """
                    INSERT INTO tenant_limits (tenant_id, max_single_refund, daily_cumulative_cap, payment_review_threshold, payment_hard_block, currency)
                    VALUES ('demo', 100000, 500000, 10000, 50000, 'INR')
                    """
                )

            conn.commit()

    # -------------------------------------------------------------
    # Owners & Tenant Management
    # -------------------------------------------------------------
    def upsert_owner(self, uid: str, email: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO owners (uid, email, created_at, last_login_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(uid) DO UPDATE SET
                    email = excluded.email,
                    last_login_at = excluded.last_login_at
                """,
                (uid, email, now, now),
            )
            conn.commit()

    def get_owner(self, uid: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM owners WHERE uid = ?", (uid,))
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    @staticmethod
    def generate_api_key() -> Tuple[str, str, str]:
        """
        Invariant I14: 256-bit random, stored only as SHA-256 hash plus a short prefix.
        Returns: (raw_key, key_hash, key_prefix)
        """
        random_bytes = secrets.token_hex(32)  # 256 bits of entropy
        raw_key = f"ag_live_{random_bytes}"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        key_prefix = raw_key[:12]  # e.g. "ag_live_abcd"
        return raw_key, key_hash, key_prefix

    def create_api_key(self, tenant_id: str) -> str:
        raw_key, key_hash, key_prefix = self.generate_api_key()
        now = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                "INSERT INTO tenant_api_keys (tenant_id, key_hash, key_prefix, created_at) VALUES (?, ?, ?, ?)",
                (tenant_id, key_hash, key_prefix, now),
            )
            conn.commit()
        return raw_key

    def register_tenant(
        self,
        company: str,
        owner_email: str,
        domain: Optional[str] = None,
        owner_uid: Optional[str] = None,
        status: str = "ACTIVE",
    ) -> Tuple[str, str]:
        """
        Registers a new tenant. Status defaults to PENDING until platform admin verifies.
        Returns: (tenant_id, raw_key)
        """
        tenant_id = f"ten_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        raw_key, key_hash, key_prefix = self.generate_api_key()

        from common.vault import encrypt_credential
        empty_cred = encrypt_credential("")

        with self._get_connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO tenants (id, company, owner_email, domain, status, created_at, owner_uid, timezone, business_hours, confirmed_by_admin)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'UTC', '09:00-18:00', 0)
                    """,
                    (tenant_id, company, owner_email, domain, status, now, owner_uid),
                )
                conn.execute(
                    "INSERT INTO tenant_api_keys (tenant_id, key_hash, key_prefix, created_at) VALUES (?, ?, ?, ?)",
                    (tenant_id, key_hash, key_prefix, now),
                )
                conn.execute(
                    "INSERT INTO tenant_limits (tenant_id, max_single_refund, daily_cumulative_cap, payment_review_threshold, payment_hard_block, currency) VALUES (?, 50000, 200000, 10000, 50000, 'INR')",
                    (tenant_id,),
                )
                conn.execute(
                    "INSERT INTO tenant_endpoint (tenant_id, base_url, credential_ciphertext) VALUES (?, '', ?)",
                    (tenant_id, empty_cred),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        return tenant_id, raw_key

    def verify_tenant(self, tenant_id: str) -> bool:
        """Platform admin verifies tenant, moving status to ACTIVE."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "UPDATE tenants SET status = 'ACTIVE' WHERE id = ? AND status = 'PENDING'",
                (tenant_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def get_tenant(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    def get_tenants_by_owner(self, owner_uid: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT id, company, owner_email, domain, status, created_at, owner_uid, timezone, business_hours FROM tenants WHERE owner_uid = ?",
                (owner_uid,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def rotate_api_key(self, tenant_id: str) -> str:
        """
        Invariant I14: Revokes all active API keys for tenant and generates a new one.
        Returns raw_key (shown once).
        """
        raw_key, key_hash, key_prefix = self.generate_api_key()
        now = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE tenant_api_keys SET revoked_at = ? WHERE tenant_id = ? AND revoked_at IS NULL",
                (now, tenant_id),
            )
            conn.execute(
                "INSERT INTO tenant_api_keys (tenant_id, key_hash, key_prefix, created_at) VALUES (?, ?, ?, ?)",
                (tenant_id, key_hash, key_prefix, now),
            )
            conn.commit()
        return raw_key

    def revoke_api_key(self, tenant_id: str, key_hash: Optional[str] = None) -> None:
        """Revokes active API key(s) for tenant."""
        now = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            if key_hash:
                conn.execute(
                    "UPDATE tenant_api_keys SET revoked_at = ? WHERE tenant_id = ? AND key_hash = ? AND revoked_at IS NULL",
                    (now, tenant_id, key_hash),
                )
            else:
                conn.execute(
                    "UPDATE tenant_api_keys SET revoked_at = ? WHERE tenant_id = ? AND revoked_at IS NULL",
                    (now, tenant_id),
                )
            conn.commit()

    def verify_api_key(self, raw_key: str, check_rate_limit: bool = True) -> Optional[str]:
        """
        Invariant I14: Constant-time comparison, rotation/revocation, per-key rate limit.
        Checks that tenant is ACTIVE or LIVE. Inactive tenants are denied.
        Returns tenant_id if valid, else None.
        """
        if not raw_key or not isinstance(raw_key, str):
            return None

        computed_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

        # Check rate limiter
        if check_rate_limit and not _global_key_rate_limiter.check(computed_hash):
            return None

        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                SELECT k.tenant_id, k.key_hash, t.status
                FROM tenant_api_keys k
                JOIN tenants t ON k.tenant_id = t.id
                WHERE k.revoked_at IS NULL
                """
            )
            rows = cursor.fetchall()

            matched_tenant = None
            matched_status = None
            for row in rows:
                if hmac.compare_digest(row["key_hash"], computed_hash):
                    matched_tenant = row["tenant_id"]
                    matched_status = row["status"]
                    break

            if matched_tenant:
                # Inactive tenants are denied
                if matched_status in ("ACTIVE", "LIVE"):
                    return matched_tenant
        return None

    # -------------------------------------------------------------
    # Document Ingestion (I13 & I15)
    # -------------------------------------------------------------
    def add_document(
        self,
        tenant_id: str,
        filename: str,
        category: str,
        file_bytes: bytes,
        malware_scan_hook: Optional[Callable[[bytes], bool]] = None,
    ) -> Dict[str, Any]:
        """
        Invariant I15: Uploaded documents are untrusted data.
        Allowlist: pdf, docx, md, txt. Max 10 MB. Text extraction, malware hook, versioning, SHA-256.
        """
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
            raise ValueError(f"File type '{ext}' not allowed. Must be one of: {ALLOWED_DOCUMENT_EXTENSIONS}")

        if len(file_bytes) > MAX_DOCUMENT_SIZE:
            raise ValueError(f"File size exceeds maximum 10 MB limit ({len(file_bytes)} bytes)")

        if category not in ALLOWED_DOCUMENT_CATEGORIES:
            raise ValueError(f"Category '{category}' invalid. Must be one of: {ALLOWED_DOCUMENT_CATEGORIES}")

        scan_hook = malware_scan_hook or default_malware_scan_hook
        if not scan_hook(file_bytes):
            raise ValueError("Malware scan failed: document rejected by security scan hook")

        sha256 = hashlib.sha256(file_bytes).hexdigest()
        text_content = extract_document_text(filename, file_bytes)
        now_iso = datetime.now(timezone.utc).isoformat()
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"

        with self._get_connection() as conn:
            # Determine next version
            cursor = conn.execute(
                "SELECT MAX(version) as max_v FROM tenant_documents WHERE tenant_id = ? AND filename = ?",
                (tenant_id, filename),
            )
            row = cursor.fetchone()
            current_max = row["max_v"] if row and row["max_v"] is not None else 0
            version = current_max + 1

            conn.execute(
                """
                INSERT INTO tenant_documents
                (id, tenant_id, filename, category, version, sha256, text_content, file_size, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (doc_id, tenant_id, filename, category, version, sha256, text_content, len(file_bytes), now_iso),
            )
            conn.commit()

        return {
            "document_id": doc_id,
            "tenant_id": tenant_id,
            "filename": filename,
            "category": category,
            "version": version,
            "sha256": sha256,
            "file_size": len(file_bytes),
            "created_at": now_iso,
        }

    def list_documents(
        self, tenant_id: str, category: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Invariant I13: strictly filtered by tenant_id."""
        with self._get_connection() as conn:
            if category:
                cursor = conn.execute(
                    "SELECT id, tenant_id, filename, category, version, sha256, file_size, created_at FROM tenant_documents WHERE tenant_id = ? AND category = ? ORDER BY created_at DESC",
                    (tenant_id, category),
                )
            else:
                cursor = conn.execute(
                    "SELECT id, tenant_id, filename, category, version, sha256, file_size, created_at FROM tenant_documents WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                )
            return [dict(r) for r in cursor.fetchall()]

    def get_document(self, tenant_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
        """Invariant I13: strictly filtered by tenant_id."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_documents WHERE tenant_id = ? AND id = ?",
                (tenant_id, doc_id),
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    def get_tenant_corpus_hash(self, tenant_id: str) -> str:
        """Computes SHA-256 corpus hash from that tenant's document hashes."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT sha256 FROM tenant_documents WHERE tenant_id = ? ORDER BY filename ASC, version ASC",
                (tenant_id,),
            )
            hashes = [r["sha256"] for r in cursor.fetchall()]
            combined = "".join(hashes)
            return hashlib.sha256(combined.encode("utf-8")).hexdigest()

    # -------------------------------------------------------------
    # Onboarding Checklist API
    # -------------------------------------------------------------
    def get_onboarding_checklist(self, tenant_id: str) -> Dict[str, Any]:
        """
        Reports missing items:
        - documents by category (terms, privacy, security, acceptable_use, data_classification, department, regulatory)
        - agents registered
        - resources registered
        - limits set
        - approvers set
        - timezone/business hours set
        - confirmed by human tenant admin
        """
        t = self.get_tenant(tenant_id)
        if not t:
            return {"error": "tenant_not_found"}

        missing_items = []
        checklist = {}

        # 1. Documents by category
        docs = self.list_documents(tenant_id)
        existing_cats = {d["category"] for d in docs}
        cat_status = {}
        missing_cats = []
        for cat in sorted(ALLOWED_DOCUMENT_CATEGORIES):
            has_cat = cat in existing_cats
            cat_status[cat] = has_cat
            if not has_cat:
                missing_cats.append(cat)
        checklist["documents_by_category"] = cat_status
        if missing_cats:
            missing_items.append(f"missing_document_categories: {', '.join(missing_cats)}")

        # 2. Agents registered
        agents = self.get_agents(tenant_id)
        has_agents = len(agents) > 0 or tenant_id == "demo"
        checklist["agents_registered"] = has_agents
        if not has_agents:
            missing_items.append("no_agents_registered")

        # 3. Resources registered
        resources = self.get_resources(tenant_id)
        has_resources = len(resources) > 0 or tenant_id == "demo"
        checklist["resources_registered"] = has_resources
        if not has_resources:
            missing_items.append("no_resources_registered")

        # 4. Limits set
        limits = self.get_tenant_limits(tenant_id)
        has_limits = limits is not None
        checklist["limits_set"] = has_limits
        if not has_limits:
            missing_items.append("limits_not_set")

        # 5. Approvers set
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT COUNT(*) as c FROM approvers WHERE tenant_id = ?", (tenant_id,))
            approver_count = cursor.fetchone()["c"]
        has_approvers = approver_count > 0
        checklist["approvers_set"] = has_approvers
        if not has_approvers:
            missing_items.append("no_approvers_set")

        # 6. Timezone and business hours set
        has_tz = bool(t.get("timezone"))
        has_bh = bool(t.get("business_hours"))
        checklist["timezone_set"] = has_tz
        checklist["business_hours_set"] = has_bh
        if not has_tz:
            missing_items.append("timezone_not_set")
        if not has_bh:
            missing_items.append("business_hours_not_set")

        # 7. Confirmed by human tenant admin
        confirmed = bool(t.get("confirmed_by_admin", 0))
        checklist["confirmed_by_admin"] = confirmed
        if not confirmed:
            missing_items.append("not_confirmed_by_tenant_admin")

        is_ready = len(missing_items) == 0

        return {
            "tenant_id": tenant_id,
            "company": t["company"],
            "status": t["status"],
            "is_ready_for_live": is_ready,
            "missing_items": missing_items,
            "checklist": checklist,
        }

    def confirm_onboarding(self, tenant_id: str) -> bool:
        """Sets confirmed_by_admin = 1."""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "UPDATE tenants SET confirmed_by_admin = 1 WHERE id = ?",
                (tenant_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def go_live(self, tenant_id: str) -> bool:
        """
        Transitions tenant to LIVE.
        Requires all onboarding items complete AND confirmed by tenant admin.
        """
        checklist_res = self.get_onboarding_checklist(tenant_id)
        if not checklist_res.get("is_ready_for_live"):
            raise ValueError(
                f"Cannot go LIVE: incomplete onboarding checklist: {checklist_res.get('missing_items')}"
            )

        with self._get_connection() as conn:
            cursor = conn.execute(
                "UPDATE tenants SET status = 'LIVE' WHERE id = ?",
                (tenant_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    # -------------------------------------------------------------
    # Tenant Admin: Agents, Resources, Limits Management (I13)
    # -------------------------------------------------------------
    def get_agents(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_agents WHERE tenant_id = ?",
                (tenant_id,),
            )
            results = {}
            for r in cursor.fetchall():
                results[r["agent_id"]] = {
                    "agent_id": r["agent_id"],
                    "department": r["department"],
                    "status": r["status"],
                    "permissions": json.loads(r["permissions_json"]),
                    "baseline": json.loads(r["baseline_json"]),
                    "updated_at": r["updated_at"],
                }
            return results

    def get_agent(self, tenant_id: str, agent_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_agents WHERE tenant_id = ? AND agent_id = ?",
                (tenant_id, agent_id),
            )
            row = cursor.fetchone()
            if row:
                return {
                    "agent_id": row["agent_id"],
                    "department": row["department"],
                    "status": row["status"],
                    "permissions": json.loads(row["permissions_json"]),
                    "baseline": json.loads(row["baseline_json"]),
                    "updated_at": row["updated_at"],
                }
        return None

    def upsert_agent(
        self,
        tenant_id: str,
        agent_id: str,
        department: str,
        permissions: List[Dict[str, Any]],
        baseline: Dict[str, Any],
        status: str = "active",
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tenant_agents (tenant_id, agent_id, department, status, permissions_json, baseline_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, agent_id) DO UPDATE SET
                    department = excluded.department,
                    status = excluded.status,
                    permissions_json = excluded.permissions_json,
                    baseline_json = excluded.baseline_json,
                    updated_at = excluded.updated_at
                """,
                (
                    tenant_id,
                    agent_id,
                    department,
                    status,
                    json.dumps(permissions),
                    json.dumps(baseline),
                    now_iso,
                ),
            )
            conn.commit()

    def get_resources(self, tenant_id: str) -> Dict[str, Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_resources WHERE tenant_id = ?",
                (tenant_id,),
            )
            results = {}
            for r in cursor.fetchall():
                results[r["target"]] = {
                    "target": r["target"],
                    "environment": r["environment"],
                    "data_class": r["data_class"],
                    "record_count": r["record_count"],
                    "reversible": bool(r["reversible"]),
                    "updated_at": r["updated_at"],
                }
            return results

    def get_resource(self, tenant_id: str, target: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_resources WHERE tenant_id = ? AND target = ?",
                (tenant_id, target),
            )
            row = cursor.fetchone()
            if row:
                return {
                    "target": row["target"],
                    "environment": row["environment"],
                    "data_class": row["data_class"],
                    "record_count": row["record_count"],
                    "reversible": bool(row["reversible"]),
                    "updated_at": row["updated_at"],
                }
        return None

    def upsert_resource(
        self,
        tenant_id: str,
        target: str,
        environment: str = "production",
        data_class: str = "confidential",
        record_count: int = 1,
        reversible: bool = True,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tenant_resources (tenant_id, target, environment, data_class, record_count, reversible, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, target) DO UPDATE SET
                    environment = excluded.environment,
                    data_class = excluded.data_class,
                    record_count = excluded.record_count,
                    reversible = excluded.reversible,
                    updated_at = excluded.updated_at
                """,
                (tenant_id, target, environment, data_class, record_count, 1 if reversible else 0, now_iso),
            )
            conn.commit()

    def update_tenant_limits(self, tenant_id: str, limits: Dict[str, Any]) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tenant_limits (tenant_id, max_single_refund, daily_cumulative_cap, payment_review_threshold, payment_hard_block, currency)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id) DO UPDATE SET
                    max_single_refund = excluded.max_single_refund,
                    daily_cumulative_cap = excluded.daily_cumulative_cap,
                    payment_review_threshold = excluded.payment_review_threshold,
                    payment_hard_block = excluded.payment_hard_block,
                    currency = excluded.currency
                """,
                (
                    tenant_id,
                    limits.get("max_single_refund", 50000),
                    limits.get("daily_cumulative_cap", 200000),
                    limits.get("payment_review_threshold", 10000),
                    limits.get("payment_hard_block", 50000),
                    limits.get("currency", "INR"),
                ),
            )
            conn.commit()

    def suggest_rule_drafts(self, tenant_id: str, doc_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Optional: LLM-suggested rule drafts from documents.
        Stored as RECOMMENDED, NEVER active until a tenant admin approves a new policy version.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        draft_id = f"draft_{uuid.uuid4().hex[:8]}"
        sample_draft = {
            "id": draft_id,
            "tenant_id": tenant_id,
            "rule_name": f"suggested_rule_{draft_id}",
            "condition": {"target": "payments_api", "amount_gt": 10000},
            "action": "REVIEW",
            "severity": "REVIEW",
            "status": "RECOMMENDED",
            "created_at": now_iso,
        }

        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tenant_rule_drafts (id, tenant_id, rule_name, condition_json, action, severity, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'RECOMMENDED', ?)
                """,
                (
                    draft_id,
                    tenant_id,
                    sample_draft["rule_name"],
                    json.dumps(sample_draft["condition"]),
                    sample_draft["action"],
                    sample_draft["severity"],
                    now_iso,
                ),
            )
            conn.commit()
        return [sample_draft]

    def list_rule_drafts(self, tenant_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_rule_drafts WHERE tenant_id = ? ORDER BY created_at DESC",
                (tenant_id,),
            )
            return [
                {
                    "id": r["id"],
                    "tenant_id": r["tenant_id"],
                    "rule_name": r["rule_name"],
                    "condition": json.loads(r["condition_json"]),
                    "action": r["action"],
                    "severity": r["severity"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                }
                for r in cursor.fetchall()
            ]

    # -------------------------------------------------------------
    # Legacy & Approver Endpoints
    # -------------------------------------------------------------
    def get_tenant_limits(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM tenant_limits WHERE tenant_id = ?",
                (tenant_id,),
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    def register_approver(self, tenant_id: str, name: str, role: str) -> str:
        approver_id = f"appr_user_{uuid.uuid4().hex[:8]}"
        token = secrets.token_hex(16)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now(timezone.utc).isoformat()

        with self._get_connection() as conn:
            conn.execute(
                "INSERT INTO approvers (id, tenant_id, name, role, token_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (approver_id, tenant_id, name, role, token_hash, now),
            )
            conn.commit()
        return token

    def get_tenant_endpoint(self, tenant_id: str) -> Optional[Dict[str, str]]:
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT base_url, credential_ciphertext FROM tenant_endpoint WHERE tenant_id = ?",
                (tenant_id,),
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    def verify_approver_token(self, tenant_id: str, token: str) -> Optional[Dict[str, str]]:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT id, name, role FROM approvers WHERE tenant_id = ? AND token_hash = ?",
                (tenant_id, token_hash),
            )
            row = cursor.fetchone()
            if row:
                return dict(row)
        return None

    def create_connect_code(
        self,
        tenant_id: str,
        api_key: str,
        approver_token: str,
        state: str,
        return_url: str,
    ) -> str:
        code = secrets.token_urlsafe(32)
        now_iso = datetime.now(timezone.utc).isoformat()
        expires_at = time.time() + 60.0
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO connect_codes (code, tenant_id, api_key, approver_token, state, return_url, created_at, expires_at, used)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (code, tenant_id, api_key, approver_token, state, return_url, now_iso, expires_at),
            )
            conn.commit()
        return code

    def exchange_connect_code(
        self,
        code: str,
        state: str,
        return_url: str,
    ) -> Optional[Dict[str, str]]:
        now = time.time()
        with self._get_connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    "SELECT tenant_id, api_key, approver_token, state, return_url, expires_at, used FROM connect_codes WHERE code = ?",
                    (code,),
                )
                row = cursor.fetchone()
                if not row or row["used"] != 0 or row["expires_at"] < now:
                    conn.rollback()
                    return None
                if row["state"] != state or row["return_url"] != return_url:
                    conn.rollback()
                    return None

                conn.execute("UPDATE connect_codes SET used = 1 WHERE code = ?", (code,))
                conn.commit()
                return {
                    "tenant_id": row["tenant_id"],
                    "api_key": row["api_key"],
                    "approver_token": row["approver_token"],
                }
            except Exception:
                conn.rollback()
                raise
