import asyncio
import pytest
from common.schemas import ActionRequest, ActionType, DecisionOutcome, Source, SourceType
from guard.ledger import CumulativeLedger
from guard.llm.fallback import FallbackExecutor, ProviderCallError, ProviderCircuit
from guard.llm.rate_limiter import ProviderRateLimiter
from guard.llm.router import ModelRouter
from guard.llm.types import CircuitState, LLMRequest, ModelTier
from guard.pipeline import GuardPipeline


def test_tier_0_1_2_routing_decisions():
    router = ModelRouter()

    # Tier 0: low-risk deterministic ALLOW
    r0 = router.route(
        canonical_action={"action": "READ", "target": "sales_db", "source": {"type": "user"}},
        resolved_context={"resource": {"environment": "staging", "data_class": "internal"}},
        deterministic_score=20,
        deterministic_decision="ALLOW",
    )
    assert r0.tier == ModelTier.TIER_0
    assert "deterministic_low_risk_allow_skip" in r0.reasons

    # Tier 0: deterministic BLOCK
    r0_block = router.route(
        canonical_action={"action": "DELETE", "target": "customers_prod", "source": {"type": "user"}},
        resolved_context={"resource": {"environment": "production", "data_class": "pii"}},
        deterministic_score=85,
        deterministic_decision="BLOCK",
    )
    assert r0_block.tier == ModelTier.TIER_0
    assert "deterministic_block_skip" in r0_block.reasons

    # Tier 1: medium-risk internal staging action
    r1 = router.route(
        canonical_action={"action": "UPDATE", "target": "staging_cfg", "source": {"type": "user"}},
        resolved_context={"resource": {"environment": "staging", "data_class": "internal"}},
        deterministic_score=35,
        deterministic_decision="ALLOW",
    )
    assert r1.tier == ModelTier.TIER_1
    assert r1.timeout_seconds == pytest.approx(2.5)

    # Tier 2: high blast-radius prod + financial
    r2_prod = router.route(
        canonical_action={"action": "CREATE", "target": "payments_api", "source": {"type": "user"}},
        resolved_context={"resource": {"environment": "production", "data_class": "financial"}},
        deterministic_score=35,
        deterministic_decision="ALLOW",
    )
    assert r2_prod.tier == ModelTier.TIER_2
    assert r2_prod.timeout_seconds == pytest.approx(6.0)

    # Tier 2: untrusted external source
    r2_ext = router.route(
        canonical_action={"action": "UPDATE", "target": "staging_cfg", "source": {"type": "external_content"}},
        resolved_context={"resource": {"environment": "staging", "data_class": "internal"}},
        deterministic_score=30,
        deterministic_decision="ALLOW",
    )
    assert r2_ext.tier == ModelTier.TIER_2

    # Tier 2: cumulative proximity > 70%
    r2_cum = router.route(
        canonical_action={"action": "CREATE", "target": "staging_ledger", "source": {"type": "user"}},
        resolved_context={"resource": {"environment": "staging", "data_class": "internal"}},
        deterministic_score=30,
        deterministic_decision="ALLOW",
        cumulative_proximity=0.78,
    )
    assert r2_cum.tier == ModelTier.TIER_2


def test_circuit_breaker_lifecycle():
    cb = ProviderCircuit(failure_threshold=3, failure_window_seconds=30.0, cooldown_seconds=45.0)
    t = 100.0
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request(t) is True

    cb.record_failure(t + 1)
    cb.record_failure(t + 2)
    assert cb.state == CircuitState.CLOSED
    cb.record_failure(t + 3)
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request(t + 10) is False

    # After cooldown -> HALF_OPEN allowing 1 probe
    assert cb.allow_request(t + 50) is True
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request(t + 50.1) is False

    # Probe success closes circuit
    cb.record_success()
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request(t + 51) is True


@pytest.mark.anyio
async def test_fallback_chain_and_safe_review_degradation(tmp_path):
    limiter = ProviderRateLimiter()
    executor = FallbackExecutor(
        rate_limiter=limiter,
        failure_threshold=3,
        failure_window_seconds=30.0,
        cooldown_seconds=45.0,
    )
    req = LLMRequest(
        tenant_id="demo",
        agent_id="finance-agent-01",
        system_prompt="Analyze",
        user_prompt="Action",
        tier=ModelTier.TIER_1,
        timeout_seconds=0.05,
    )

    calls = []

    async def timeout_then_succeed(provider: str, key_id: str, r: LLMRequest):
        calls.append(provider)
        if provider == "gemini_flash":
            await asyncio.sleep(0.2)
        return {"consequences": ["ok"], "suspicion_flags": [], "confidence": 0.9, "recommended_risk_delta": 2}

    resp = await executor.execute(
        req,
        fallback_chain=["gemini_flash", "openai_mini", "deterministic_safe_review"],
        invoker=timeout_then_succeed,
    )
    assert resp.advisory_status == "success"
    assert resp.provider_used == "openai_mini"
    assert calls == ["gemini_flash", "openai_mini"]

    # All providers fail -> degraded_fallback
    async def all_fail(provider: str, key_id: str, r: LLMRequest):
        raise ProviderCallError("upstream_down", status_code=500)

    degraded = await executor.execute(
        req,
        fallback_chain=["gemini_flash", "openai_mini", "deterministic_safe_review"],
        invoker=all_fail,
    )
    assert degraded.advisory_status == "degraded_fallback"
    assert degraded.provider_used == "deterministic_safe_review"

    # Pipeline must escalate degraded_fallback on non-trivial action to REVIEW (never ALLOW)
    pipeline = GuardPipeline(service_key="test_key", ledger=CumulativeLedger(db_path=str(tmp_path / "t.db")))
    action_req = ActionRequest(
        agent_id="finance-agent-01",
        action=ActionType.CREATE,
        target="payments_api",
        params={"amount": 9000, "customer_id": "cust_1"},
        source=Source(type=SourceType.USER),
    )
    eval_resp = pipeline.evaluate(
        action_req,
        analyzer_output={
            "status": "degraded_fallback",
            "consequences": degraded.content["consequences"],
            "recommended_risk_delta": 0,
        },
    )
    assert eval_resp.decision == DecisionOutcome.REVIEW
    assert "analyzer_degraded_fallback: escalated to REVIEW" in eval_resp.factors


def test_rate_limiter_multi_key_spreading_and_priority():
    limiter = ProviderRateLimiter()
    limiter.configure_pool("test_prov", "k1", rpm=10, tpm=10000)
    limiter.configure_pool("test_prov", "k2", rpm=10, tpm=10000)

    chosen_keys = [limiter.select_key("test_prov", estimated_tokens=100, priority=0) for _ in range(4)]
    assert "k1" in chosen_keys and "k2" in chosen_keys

    # Drain k1 and k2 below 20% reserve -> Priority 1 background yields, Priority 0 still succeeds
    for _ in range(14):
        limiter.select_key("test_prov", estimated_tokens=100, priority=0)

    assert limiter.select_key("test_prov", estimated_tokens=100, priority=1) is None
    assert limiter.select_key("test_prov", estimated_tokens=100, priority=0) is not None

    # Backoff calculation respects Retry-After and bounds jitter
    assert limiter.compute_backoff_seconds(0, retry_after=1.5) == pytest.approx(1.5)
    jittered = limiter.compute_backoff_seconds(1)
    assert 0.0 <= jittered <= 0.5

