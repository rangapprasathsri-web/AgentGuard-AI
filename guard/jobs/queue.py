from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from common.redis_client import RedisStateBackend


class AsyncJobQueue:
    """
    SQLite-backed persistent async job queue with retries and progress tracking.
    Statuses: queued, running, retrying, completed, failed.
    """

    def __init__(self, db_path: str = "guard.db"):
        self.db_path = db_path
        self._redis = RedisStateBackend(namespace="ag:jobs")
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS async_jobs (
                    job_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    job_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress_pct INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_retries INTEGER NOT NULL DEFAULT 2,
                    payload_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def enqueue(
        self,
        job_type: str,
        payload: Dict[str, Any],
        tenant_id: str = "demo",
        max_retries: int = 2,
    ) -> str:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = self._now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO async_jobs
                (job_id, tenant_id, job_type, status, progress_pct, attempts, max_retries, payload_json, created_at, updated_at)
                VALUES (?, ?, ?, 'queued', 0, 0, ?, ?, ?, ?)
                """,
                (job_id, tenant_id, job_type, max_retries, json.dumps(payload), now, now),
            )
            conn.commit()
        return job_id

    def get_job(self, job_id: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            if tenant_id:
                row = conn.execute(
                    "SELECT * FROM async_jobs WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM async_jobs WHERE job_id = ?", (job_id,)
                ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
        return d

    def list_jobs(self, tenant_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM async_jobs WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                    (tenant_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM async_jobs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
            out.append(d)
        return out

    def claim_next(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM async_jobs WHERE status IN ('queued', 'retrying') ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                conn.rollback()
                return None
            now = self._now_iso()
            conn.execute(
                "UPDATE async_jobs SET status = 'running', attempts = attempts + 1, updated_at = ? WHERE job_id = ?",
                (now, row["job_id"]),
            )
            conn.commit()
            d = dict(row)
            d["attempts"] += 1
            d["status"] = "running"
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            return d

    def update_progress(self, job_id: str, progress_pct: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE async_jobs SET progress_pct = ?, updated_at = ? WHERE job_id = ?",
                (max(0, min(100, int(progress_pct))), self._now_iso(), job_id),
            )
            conn.commit()

    def mark_completed(self, job_id: str, result: Dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE async_jobs
                SET status = 'completed', progress_pct = 100, result_json = ?, error = NULL, updated_at = ?
                WHERE job_id = ?
                """,
                (json.dumps(result), self._now_iso(), job_id),
            )
            conn.commit()

    def mark_failed(self, job_id: str, error: str) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts, max_retries FROM async_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row and row["attempts"] <= row["max_retries"]:
                new_status = "retrying"
            else:
                new_status = "failed"
            conn.execute(
                "UPDATE async_jobs SET status = ?, error = ?, updated_at = ? WHERE job_id = ?",
                (new_status, error, self._now_iso(), job_id),
            )
            conn.commit()
            return new_status

