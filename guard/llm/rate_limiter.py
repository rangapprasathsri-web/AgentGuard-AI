from __future__ import annotations

import os
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import yaml
from common.redis_client import RedisStateBackend


@dataclass
class TokenBucket:
    capacity: float
    refill_per_sec: float
    tokens: float
    last_refill: float = field(default_factory=time.monotonic)

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.last_refill)
        if elapsed > 0:
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_per_sec)
            self.last_refill = now

    def available(self, now: Optional[float] = None) -> float:
        now = time.monotonic() if now is None else now
        self._refill(now)
        return self.tokens

    def consume(self, amount: float, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        self._refill(now)
        if self.tokens >= amount:
            self.tokens -= amount
            return True
        return False


class ProviderRateLimiter:
    """
    Per-(provider, api_key_id) dual token-bucket (RPM & TPM) rate limiter with
    multi-key headroom-weighted selection, 2-lane priority preemption, and
    truncated exponential backoff + full jitter on 429/503.
    """

    def __init__(self, config_path: str = "policies/routing.yaml"):
        self.config_path = config_path
        self._lock = threading.Lock()
        self._redis = RedisStateBackend(namespace="ag:ratelimit")
        self._buckets: Dict[Tuple[str, str], Tuple[TokenBucket, TokenBucket]] = {}
        self._tenant_buckets: Dict[str, Tuple[TokenBucket, TokenBucket]] = {}
        self._provider_keys: Dict[str, List[str]] = {}
        self._rr_cursor: Dict[str, int] = {}
        self._reserve_ratio: float = 0.20
        self._backoff_base: float = 0.25
        self._backoff_cap: float = 4.0
        self._max_retries: int = 2
        self._load_config()

    def _load_config(self) -> None:
        cfg: Dict = {}
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}

        rl = cfg.get("rate_limits", {})
        self._reserve_ratio = float(rl.get("priority_1_reserve_ratio", 0.20))

        rel = cfg.get("reliability", {}).get("backoff", {})
        self._backoff_base = float(rel.get("base_seconds", 0.25))
        self._backoff_cap = float(rel.get("cap_seconds", 4.0))
        self._max_retries = int(rel.get("max_retries", 2))

        for provider, pcfg in rl.get("providers", {}).items():
            rpm = float(pcfg.get("rpm", 60))
            tpm = float(pcfg.get("tpm", 100000))
            keys = list(pcfg.get("keys", ["default"]))
            self._provider_keys[provider] = keys
            for key_id in keys:
                self.configure_pool(provider, key_id, rpm=rpm, tpm=tpm)

    def configure_pool(
        self, provider: str, key_id: str = "default", rpm: float = 60.0, tpm: float = 100000.0
    ) -> None:
        now = time.monotonic()
        with self._lock:
            self._buckets[(provider, key_id)] = (
                TokenBucket(capacity=rpm, refill_per_sec=rpm / 60.0, tokens=rpm, last_refill=now),
                TokenBucket(capacity=tpm, refill_per_sec=tpm / 60.0, tokens=tpm, last_refill=now),
            )
            keys = self._provider_keys.setdefault(provider, [])
            if key_id not in keys:
                keys.append(key_id)

    def configure_tenant_quota(self, tenant_id: str, rpm: float = 120.0, tpm: float = 200000.0) -> None:
        now = time.monotonic()
        with self._lock:
            self._tenant_buckets[tenant_id] = (
                TokenBucket(capacity=rpm, refill_per_sec=rpm / 60.0, tokens=rpm, last_refill=now),
                TokenBucket(capacity=tpm, refill_per_sec=tpm / 60.0, tokens=tpm, last_refill=now),
            )

    def _ensure_provider_key(self, provider: str, key_id: str) -> None:
        if (provider, key_id) not in self._buckets:
            now = time.monotonic()
            self._buckets[(provider, key_id)] = (
                TokenBucket(capacity=60.0, refill_per_sec=1.0, tokens=60.0, last_refill=now),
                TokenBucket(capacity=100000.0, refill_per_sec=100000.0 / 60.0, tokens=100000.0, last_refill=now),
            )
            keys = self._provider_keys.setdefault(provider, [])
            if key_id not in keys:
                keys.append(key_id)

    def select_key(
        self,
        provider: str,
        estimated_tokens: int = 512,
        priority: int = 0,
        tenant_id: Optional[str] = None,
    ) -> Optional[str]:
        """
        Selects the best API key for `provider` weighted by remaining RPM/TPM headroom
        and consumes 1 request + `estimated_tokens`. Returns None if rate-limited.
        Priority 0 (live gateway) preempts Priority 1 (background jobs).
        """
        now = time.monotonic()
        with self._lock:
            if tenant_id and tenant_id in self._tenant_buckets:
                t_rpm, t_tpm = self._tenant_buckets[tenant_id]
                if t_rpm.available(now) < 1.0 or t_tpm.available(now) < estimated_tokens:
                    return None

            keys = self._provider_keys.get(provider) or ["default"]
            for k in keys:
                self._ensure_provider_key(provider, k)

            candidates: List[Tuple[float, str]] = []
            for key_id in keys:
                rpm_b, tpm_b = self._buckets[(provider, key_id)]
                avail_r = rpm_b.available(now)
                avail_t = tpm_b.available(now)

                # Priority 1 background jobs yield when headroom drops below reserve_ratio
                min_r = 1.0 if priority == 0 else max(1.0, rpm_b.capacity * self._reserve_ratio)
                min_t = float(estimated_tokens) if priority == 0 else max(
                    float(estimated_tokens), tpm_b.capacity * self._reserve_ratio
                )

                if avail_r >= min_r and avail_t >= min_t:
                    headroom = min(avail_r / max(1.0, rpm_b.capacity), avail_t / max(1.0, tpm_b.capacity))
                    candidates.append((headroom, key_id))

            if not candidates:
                return None

            # Pick highest headroom, breaking ties with round-robin cursor
            cursor = self._rr_cursor.get(provider, 0)
            candidates.sort(key=lambda item: (-round(item[0], 4), (keys.index(item[1]) - cursor) % len(keys)))
            chosen = candidates[0][1]
            self._rr_cursor[provider] = (keys.index(chosen) + 1) % len(keys)

            rpm_b, tpm_b = self._buckets[(provider, chosen)]
            rpm_b.consume(1.0, now)
            tpm_b.consume(float(estimated_tokens), now)

            if tenant_id and tenant_id in self._tenant_buckets:
                t_rpm, t_tpm = self._tenant_buckets[tenant_id]
                t_rpm.consume(1.0, now)
                t_tpm.consume(float(estimated_tokens), now)

            return chosen

    def penalize_key(self, provider: str, key_id: str) -> None:
        """Drains remaining tokens on a key after a 429/503 so other keys are preferred."""
        with self._lock:
            if (provider, key_id) in self._buckets:
                rpm_b, tpm_b = self._buckets[(provider, key_id)]
                rpm_b.tokens = 0.0
                tpm_b.tokens = min(tpm_b.tokens, tpm_b.capacity * 0.05)

    def compute_backoff_seconds(self, attempt: int, retry_after: Optional[float] = None) -> float:
        """
        Respects Retry-After if provided; otherwise truncated exponential backoff
        with full jitter: uniform(0, min(cap, base * 2^attempt)).
        """
        if retry_after is not None and retry_after > 0:
            return min(self._backoff_cap, float(retry_after))
        ceiling = min(self._backoff_cap, self._backoff_base * (2 ** attempt))
        return random.uniform(0.0, ceiling)

    @property
    def max_retries(self) -> int:
        return self._max_retries

    def snapshot(self) -> Dict[str, Dict[str, Dict[str, float]]]:
        now = time.monotonic()
        out: Dict[str, Dict[str, Dict[str, float]]] = {}
        with self._lock:
            for (provider, key_id), (rpm_b, tpm_b) in self._buckets.items():
                out.setdefault(provider, {})[key_id] = {
                    "rpm_available": round(rpm_b.available(now), 2),
                    "rpm_capacity": rpm_b.capacity,
                    "tpm_available": round(tpm_b.available(now), 2),
                    "tpm_capacity": tpm_b.capacity,
                }
        return out

