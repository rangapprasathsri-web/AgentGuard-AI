from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List


@dataclass
class RequestMetricSample:
    timestamp: float
    ttft_ms: float
    total_latency_ms: float
    tokens_per_second: float
    tier: str
    provider: str
    cache_hit: str  # exact | semantic | miss
    prefix_cache_ratio: float


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = int(round((pct / 100.0) * (len(sorted_vals) - 1)))
    idx = max(0, min(len(sorted_vals) - 1, idx))
    return round(sorted_vals[idx], 2)


class MetricsCollector:
    """
    Rolling telemetry collector for TTFT, total latency p50/p95/p99,
    throughput, cache hit-rates, and provider/tier distribution.
    """

    def __init__(self, maxlen: int = 1000):
        self._lock = threading.Lock()
        self._samples: Deque[RequestMetricSample] = deque(maxlen=maxlen)
        self._started_at = time.monotonic()

    def record(
        self,
        ttft_ms: float,
        total_latency_ms: float,
        tokens_per_second: float = 0.0,
        tier: str = "tier_0",
        provider: str = "none",
        cache_hit: str = "miss",
        prefix_cache_ratio: float = 0.0,
    ) -> None:
        with self._lock:
            self._samples.append(
                RequestMetricSample(
                    timestamp=time.monotonic(),
                    ttft_ms=ttft_ms,
                    total_latency_ms=total_latency_ms,
                    tokens_per_second=tokens_per_second,
                    tier=tier,
                    provider=provider,
                    cache_hit=cache_hit,
                    prefix_cache_ratio=prefix_cache_ratio,
                )
            )

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            samples = list(self._samples)

        n = len(samples)
        if n == 0:
            return {
                "total_requests": 0,
                "ttft_ms": {"p50": 0.0, "p95": 0.0, "p99": 0.0},
                "total_latency_ms": {"p50": 0.0, "p95": 0.0, "p99": 0.0},
                "avg_tokens_per_second": 0.0,
                "throughput_rps": 0.0,
                "cache": {"exact_hits": 0, "semantic_hits": 0, "misses": 0, "hit_rate": 0.0, "avg_prefix_cache_ratio": 0.0},
                "tier_counts": {},
            }

        ttfts = sorted(s.ttft_ms for s in samples)
        latencies = sorted(s.total_latency_ms for s in samples)
        tps_vals = [s.tokens_per_second for s in samples if s.tokens_per_second > 0]
        elapsed = max(1.0, time.monotonic() - self._started_at)

        exact = sum(1 for s in samples if s.cache_hit == "exact")
        semantic = sum(1 for s in samples if s.cache_hit == "semantic")
        misses = sum(1 for s in samples if s.cache_hit == "miss")
        avg_prefix = sum(s.prefix_cache_ratio for s in samples) / n

        tier_counts: Dict[str, int] = {}
        for s in samples:
            tier_counts[s.tier] = tier_counts.get(s.tier, 0) + 1

        return {
            "total_requests": n,
            "ttft_ms": {
                "p50": _percentile(ttfts, 50),
                "p95": _percentile(ttfts, 95),
                "p99": _percentile(ttfts, 99),
            },
            "total_latency_ms": {
                "p50": _percentile(latencies, 50),
                "p95": _percentile(latencies, 95),
                "p99": _percentile(latencies, 99),
            },
            "avg_tokens_per_second": round(sum(tps_vals) / len(tps_vals), 2) if tps_vals else 0.0,
            "throughput_rps": round(n / elapsed, 4),
            "cache": {
                "exact_hits": exact,
                "semantic_hits": semantic,
                "misses": misses,
                "hit_rate": round((exact + semantic) / n, 4),
                "avg_prefix_cache_ratio": round(avg_prefix, 4),
            },
            "tier_counts": tier_counts,
        }

