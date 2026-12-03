from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional

from guard.llm.rate_limiter import ProviderRateLimiter
from guard.llm.types import CircuitState, LLMRequest, LLMResponse, ModelTier


class ProviderCallError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass
class ProviderCircuit:
    failure_threshold: int = 3
    failure_window_seconds: float = 30.0
    cooldown_seconds: float = 45.0
    state: CircuitState = CircuitState.CLOSED
    failures: Deque[float] = field(default_factory=deque)
    opened_at: Optional[float] = None
    probe_in_flight: bool = False

    def allow_request(self, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            if self.opened_at is not None and (now - self.opened_at) >= self.cooldown_seconds:
                self.state = CircuitState.HALF_OPEN
                self.probe_in_flight = True
                return True
            return False
        # HALF_OPEN: allow only 1 probe at a time
        if not self.probe_in_flight:
            self.probe_in_flight = True
            return True
        return False

    def record_success(self) -> None:
        self.failures.clear()
        self.opened_at = None
        self.probe_in_flight = False
        self.state = CircuitState.CLOSED

    def record_failure(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN
            self.opened_at = now
            self.probe_in_flight = False
            return

        self.failures.append(now)
        while self.failures and (now - self.failures[0]) > self.failure_window_seconds:
            self.failures.popleft()

        if len(self.failures) >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at = now
            self.probe_in_flight = False


ProviderInvoker = Callable[[str, str, LLMRequest], Awaitable[Dict[str, Any]]]


class FallbackExecutor:
    """
    Executes an ordered failover chain with per-attempt timeouts, circuit breakers,
    rate-limit backoff/key-spreading, and safe REVIEW degradation.
    """

    def __init__(
        self,
        rate_limiter: Optional[ProviderRateLimiter] = None,
        failure_threshold: int = 3,
        failure_window_seconds: float = 30.0,
        cooldown_seconds: float = 45.0,
    ):
        self.rate_limiter = rate_limiter or ProviderRateLimiter()
        self.failure_threshold = failure_threshold
        self.failure_window_seconds = failure_window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._circuits: Dict[str, ProviderCircuit] = {}

    def get_circuit(self, provider: str) -> ProviderCircuit:
        if provider not in self._circuits:
            self._circuits[provider] = ProviderCircuit(
                failure_threshold=self.failure_threshold,
                failure_window_seconds=self.failure_window_seconds,
                cooldown_seconds=self.cooldown_seconds,
            )
        return self._circuits[provider]

    def circuit_states(self) -> Dict[str, str]:
        return {name: cb.state.value for name, cb in self._circuits.items()}

    async def execute(
        self,
        request: LLMRequest,
        fallback_chain: List[str],
        invoker: ProviderInvoker,
        estimated_tokens: int = 512,
    ) -> LLMResponse:
        errors: List[str] = []

        for provider in fallback_chain:
            if provider == "deterministic_safe_review":
                break

            circuit = self.get_circuit(provider)
            if not circuit.allow_request():
                errors.append(f"{provider}:circuit_open")
                continue

            max_attempts = 1 + self.rate_limiter.max_retries
            for attempt in range(max_attempts):
                key_id = self.rate_limiter.select_key(
                    provider=provider,
                    estimated_tokens=estimated_tokens,
                    priority=request.priority,
                    tenant_id=request.tenant_id,
                )
                if key_id is None:
                    errors.append(f"{provider}:rate_limited")
                    if attempt < max_attempts - 1:
                        await asyncio.sleep(self.rate_limiter.compute_backoff_seconds(attempt))
                        continue
                    break

                try:
                    t0 = time.monotonic()
                    result = await asyncio.wait_for(
                        invoker(provider, key_id, request),
                        timeout=request.timeout_seconds,
                    )
                    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
                    circuit.record_success()

                    usage = result.pop("_usage", {}) if isinstance(result, dict) else {}
                    resp = LLMResponse(
                        content=result,
                        provider_used=provider,
                        model_used=usage.get("model_used", request.model_preference or provider),
                        tier_used=request.tier,
                        advisory_status="success",
                        cache_hit="miss",
                    )
                    resp.usage.total_latency_ms = elapsed_ms
                    resp.usage.ttft_ms = float(usage.get("ttft_ms", elapsed_ms))
                    resp.usage.input_tokens = int(usage.get("input_tokens", estimated_tokens))
                    resp.usage.output_tokens = int(usage.get("output_tokens", 64))
                    resp.usage.total_tokens = resp.usage.input_tokens + resp.usage.output_tokens
                    return resp

                except asyncio.TimeoutError:
                    circuit.record_failure()
                    errors.append(f"{provider}:timeout({request.timeout_seconds}s)")
                    break
                except ProviderCallError as exc:
                    if exc.status_code in (429, 503):
                        self.rate_limiter.penalize_key(provider, key_id)
                        errors.append(f"{provider}:http_{exc.status_code}")
                        if attempt < max_attempts - 1:
                            await asyncio.sleep(
                                self.rate_limiter.compute_backoff_seconds(attempt, exc.retry_after)
                            )
                            continue
                    else:
                        errors.append(f"{provider}:{exc}")
                    circuit.record_failure()
                    break
                except Exception as exc:
                    circuit.record_failure()
                    errors.append(f"{provider}:{exc}")
                    break

        # Safe degradation: never ALLOW when all providers fail
        return LLMResponse(
            content={
                "consequences": ["All advisory LLM providers failed or timed out; escalated to safe REVIEW"],
                "suspicion_flags": ["advisory_degraded_fallback"],
                "confidence": 0.0,
                "recommended_risk_delta": 0,
            },
            provider_used="deterministic_safe_review",
            model_used="none",
            tier_used=request.tier,
            advisory_status="degraded_fallback",
            error="; ".join(errors) if errors else "no_provider_available",
        )

