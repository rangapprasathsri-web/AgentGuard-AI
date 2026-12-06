from __future__ import annotations

import os
import sqlite3
from typing import Any, Dict, Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def get_database_url(default_sqlite_path: str = "guard.db") -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{default_sqlite_path}"
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+asyncpg" not in url:
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


def is_postgres(url: Optional[str] = None) -> bool:
    target = url or get_database_url()
    return target.startswith("postgresql")


_async_engines: Dict[str, AsyncEngine] = {}


def get_async_engine(url: Optional[str] = None) -> Optional[AsyncEngine]:
    target = url or get_database_url()
    if not is_postgres(target):
        return None
    if target not in _async_engines:
        _async_engines[target] = create_async_engine(
            target,
            pool_pre_ping=True,
            pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
            max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "20")),
        )
    return _async_engines[target]


def get_sqlite_connection(db_path: str = "guard.db") -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


async def check_db_readiness(default_sqlite_path: str = "guard.db") -> Dict[str, Any]:
    url = get_database_url(default_sqlite_path)
    if is_postgres(url):
        try:
            engine = get_async_engine(url)
            assert engine is not None
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return {"ok": True, "backend": "postgresql"}
        except Exception as exc:
            return {"ok": False, "backend": "postgresql", "error": str(exc)}
    try:
        with sqlite3.connect(default_sqlite_path) as conn:
            conn.execute("SELECT 1").fetchone()
        return {"ok": True, "backend": "sqlite"}
    except Exception as exc:
        return {"ok": False, "backend": "sqlite", "error": str(exc)}

