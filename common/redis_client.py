from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

try:
    import redis
    import redis.asyncio as aioredis
except ImportError:  # pragma: no cover
    redis = None
    aioredis = None


def get_redis_url() -> Optional[str]:
    url = os.getenv("REDIS_URL", "").strip()
    return url or None


class RedisStateBackend:
    """
    Optional Redis-backed state helper with automatic in-memory fallback
    when REDIS_URL is unset (isolated unit tests / single-node mode).
    """

    def __init__(self, namespace: str = "agentguard"):
        self.namespace = namespace
        self.redis_url = get_redis_url()
        self._sync_client: Optional[Any] = None
        self._async_client: Optional[Any] = None
        self._memory: Dict[str, str] = {}

        if self.redis_url and redis is not None:
            try:
                self._sync_client = redis.Redis.from_url(
                    self.redis_url, decode_responses=True, socket_connect_timeout=1.5
                )
            except Exception:
                self._sync_client = None

    def _k(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    @property
    def is_redis_enabled(self) -> bool:
        return self._sync_client is not None

    def get_json(self, key: str) -> Optional[Any]:
        full_key = self._k(key)
        if self._sync_client is not None:
            try:
                raw = self._sync_client.get(full_key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                pass
        raw = self._memory.get(full_key)
        return json.loads(raw) if raw is not None else None

    def set_json(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        full_key = self._k(key)
        raw = json.dumps(value)
        if self._sync_client is not None:
            try:
                if ttl_seconds:
                    self._sync_client.setex(full_key, int(ttl_seconds), raw)
                else:
                    self._sync_client.set(full_key, raw)
                return
            except Exception:
                pass
        self._memory[full_key] = raw

    def get_async_client(self) -> Optional[Any]:
        if not self.redis_url or aioredis is None:
            return None
        if self._async_client is None:
            self._async_client = aioredis.from_url(
                self.redis_url, decode_responses=True, socket_connect_timeout=1.5
            )
        return self._async_client


async def check_redis_readiness() -> Dict[str, Any]:
    url = get_redis_url()
    if not url:
        return {"ok": True, "backend": "memory_fallback"}
    if aioredis is None:
        return {"ok": False, "backend": "redis", "error": "redis package not installed"}
    try:
        client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=1.5)
        await client.ping()
        await client.aclose()
        return {"ok": True, "backend": "redis"}
    except Exception as exc:
        return {"ok": False, "backend": "redis", "error": str(exc)}

