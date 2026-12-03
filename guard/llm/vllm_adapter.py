from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional
import httpx


class MockVLLMMetrics:
    """
    Offline CPU-friendly vLLM telemetry simulator for demos and unit tests.
    Simulates continuous batching queue depth, PagedAttention KV-cache usage,
    and speculative decoding latency comparisons.
    """

    @staticmethod
    def snapshot(speculative_enabled: bool = False) -> Dict[str, Any]:
        return {
            "mode": "mock_simulator",
            "healthy": True,
            "continuous_batching": {
                "num_requests_running": 6,
                "num_requests_waiting": 2,
                "max_num_seqs": 64,
                "max_num_batched_tokens": 8192,
            },
            "paged_attention": {
                "block_size": 16,
                "gpu_cache_usage_perc": 0.42,
                "prefix_cache_enabled": True,
                "prefix_cache_hit_rate": 0.78,
            },
            "latency": {
                "time_to_first_token_ms": 38.5 if not speculative_enabled else 26.0,
                "time_per_output_token_ms": 14.2 if not speculative_enabled else 7.8,
                "speculative_decoding_enabled": speculative_enabled,
                "speculative_speedup_x": 1.82 if speculative_enabled else 1.0,
            },
        }


class VLLMAdapter:
    """
    OpenAI-compatible self-hosted vLLM client with /health probe and
    Prometheus /metrics scraper. Falls back to MockVLLMMetrics when offline.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 4.0,
    ):
        self.base_url = (base_url or os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1")).rstrip("/")
        self.metrics_url = self.base_url[:-3] + "/metrics" if self.base_url.endswith("/v1") else self.base_url + "/metrics"
        self.health_url = self.base_url[:-3] + "/health" if self.base_url.endswith("/v1") else self.base_url + "/health"
        self.model = model or os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct")
        self.timeout = timeout

    async def check_health(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(self.health_url)
                return resp.status_code == 200
        except Exception:
            return False

    @staticmethod
    def parse_prometheus_metrics(raw_text: str) -> Dict[str, float]:
        metrics: Dict[str, float] = {}
        patterns = {
            "num_requests_running": r"^vllm:num_requests_running(?:\{[^}]*\})?\s+([0-9.eE+-]+)",
            "num_requests_waiting": r"^vllm:num_requests_waiting(?:\{[^}]*\})?\s+([0-9.eE+-]+)",
            "gpu_cache_usage_perc": r"^vllm:gpu_cache_usage_perc(?:\{[^}]*\})?\s+([0-9.eE+-]+)",
            "ttft_seconds": r"^vllm:time_to_first_token_seconds_sum(?:\{[^}]*\})?\s+([0-9.eE+-]+)",
            "tpot_seconds": r"^vllm:time_per_output_token_seconds_sum(?:\{[^}]*\})?\s+([0-9.eE+-]+)",
        }
        for line in raw_text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            for key, pat in patterns.items():
                m = re.match(pat, line)
                if m:
                    metrics[key] = float(m.group(1))
        return metrics

    async def get_telemetry(self, speculative_enabled: bool = False) -> Dict[str, Any]:
        if os.getenv("LLM_MODE", "mock").lower() == "mock":
            return MockVLLMMetrics.snapshot(speculative_enabled=speculative_enabled)
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(self.metrics_url)
                resp.raise_for_status()
                parsed = self.parse_prometheus_metrics(resp.text)
                return {
                    "mode": "live_vllm",
                    "healthy": True,
                    "continuous_batching": {
                        "num_requests_running": int(parsed.get("num_requests_running", 0)),
                        "num_requests_waiting": int(parsed.get("num_requests_waiting", 0)),
                    },
                    "paged_attention": {
                        "gpu_cache_usage_perc": parsed.get("gpu_cache_usage_perc", 0.0),
                        "prefix_cache_enabled": True,
                    },
                    "raw_metrics": parsed,
                }
        except Exception:
            return MockVLLMMetrics.snapshot(speculative_enabled=speculative_enabled)

    async def complete(self, system: str, user_prompt: str, max_tokens: int = 512) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.0,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

