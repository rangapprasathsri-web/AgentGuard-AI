import pytest
from guard.llm.budgets import TokenBudgetManager
from guard.llm.context_manager import ContextManager
from guard.llm.prompt_builder import PromptBuilder
from guard.llm.semantic_cache import SemanticCache


def test_semantic_cache_tenant_isolation_and_policy_invalidation():
    cache = SemanticCache(similarity_threshold=0.94, ttl_seconds=3600.0)
    sample_resp = {"consequences": ["Staging config update"], "suspicion_flags": [], "confidence": 0.9, "recommended_risk_delta": 5}

    cache.put(
        tenant_id="tenant_alpha",
        policy_version="pv_1",
        tool_name="staging_cfg",
        environment="staging",
        data_class="internal",
        intent_text="UPDATE staging_cfg key=feature_flag value=true",
        response=sample_resp,
    )

    # Same tenant + same policy_version -> exact hit
    hit, hit_type, _ = cache.get(
        tenant_id="tenant_alpha",
        policy_version="pv_1",
        tool_name="staging_cfg",
        environment="staging",
        data_class="internal",
        action_name="UPDATE",
        intent_text="UPDATE staging_cfg key=feature_flag value=true",
    )
    assert hit is not None
    assert hit_type == "exact"

    # Cross-tenant isolation -> MUST MISS
    cross, cross_type, _ = cache.get(
        tenant_id="tenant_beta",
        policy_version="pv_1",
        tool_name="staging_cfg",
        environment="staging",
        data_class="internal",
        action_name="UPDATE",
        intent_text="UPDATE staging_cfg key=feature_flag value=true",
    )
    assert cross is None
    assert cross_type == "miss"

    # Policy version change -> MUST MISS (invalidated)
    stale, stale_type, _ = cache.get(
        tenant_id="tenant_alpha",
        policy_version="pv_2",
        tool_name="staging_cfg",
        environment="staging",
        data_class="internal",
        action_name="UPDATE",
        intent_text="UPDATE staging_cfg key=feature_flag value=true",
    )
    assert stale is None
    assert stale_type == "miss"

    # Financial / destructive action disables semantic match (exact only)
    cache.put(
        tenant_id="tenant_alpha",
        policy_version="pv_1",
        tool_name="payments_api",
        environment="production",
        data_class="financial",
        intent_text="CREATE payments_api amount=5000 customer=cust_1",
        response=sample_resp,
    )
    fin_sem, fin_type, _ = cache.get(
        tenant_id="tenant_alpha",
        policy_version="pv_1",
        tool_name="payments_api",
        environment="production",
        data_class="financial",
        action_name="CREATE",
        intent_text="CREATE payments_api amount=5001 customer=cust_1",
    )
    assert fin_sem is None
    assert fin_type == "miss"


def test_prompt_builder_static_first_order():
    pb = PromptBuilder()
    assembled = pb.build(
        tenant_id="acme",
        policy_version="pv_42",
        tenant_policy_summary="Finance cap 50000 INR.",
        canonical_action_json='{"action":"CREATE","target":"payments_api"}',
        risk_factors=["prod_env"],
        rag_chunks=["Policy chunk 1"],
        history_summary="Last 3 turns...",
        content_excerpt="External email body",
    )
    assert "SECURITY INVARIANTS (I1-I12)" in assembled.system_prompt
    assert "TENANT POLICY CONTEXT (tenant=acme, policy_version=pv_42)" in assembled.system_prompt
    assert "CANONICAL ACTION & TRUSTED CONTEXT" in assembled.user_prompt
    assert assembled.prefix_token_count > 0
    assert assembled.dynamic_token_count > 0
    assert 0.0 < assembled.prefix_cache_ratio < 1.0


def test_context_manager_truncation_and_history_compression():
    cm = ContextManager(max_input_tokens=600, rag_token_budget=80, summary_token_budget=100)
    turns = [f"Turn {i}: READ sales_db" for i in range(1, 8)]
    packed, status = cm.pack(
        system_prefix="System rubric",
        canonical_action_json='{"action":"UPDATE","target":"sales_db"}',
        risk_factors=["medium_risk"],
        rag_chunks=["A " * 200, "B " * 200, "C " * 200],
        history_turns=turns,
        content_excerpt="External text " * 20,
    )
    assert status == "ok"
    assert packed is not None
    assert "Compressed earlier turns (4)" in packed["history_summary"]
    assert "Turn 7: READ sales_db" in packed["history_summary"]
    assert sum(cm.estimate_tokens(c) for c in packed["rag_chunks"]) <= 80

    # Overflow when fixed payload exceeds max_input_tokens
    overflow_packed, overflow_status = cm.pack(
        system_prefix="X " * 2000,
        canonical_action_json='{"action":"UPDATE"}',
        risk_factors=[],
        rag_chunks=[],
        max_input_tokens_override=100,
    )
    assert overflow_status == "context_overflow"
    assert overflow_packed is None


def test_token_budget_manager_runaway_loop_and_caps():
    bm = TokenBudgetManager()
    bm.loop_repeat_threshold = 4
    bm.loop_window_seconds = 60.0

    # First 3 identical actions allowed
    for i in range(3):
        res = bm.check_and_track("t1", "agent1", "sess1", "CREATE", "payments_api", 200, now=100.0 + i)
        assert res.allowed is True
        assert res.loop_detected is False

    # 4th identical action within 60s halts runaway loop
    res4 = bm.check_and_track("t1", "agent1", "sess1", "CREATE", "payments_api", 200, now=105.0)
    assert res4.allowed is False
    assert res4.loop_detected is True
    assert res4.reason == "runaway_loop_detected"

    # Per-tenant soft cap triggers force_tier_1, hard cap blocks advisory LLM
    bm.tenant_hourly_token_cap = 1000
    bm.tenant_soft_cap_ratio = 0.80
    bm.record_usage("t2", "agent2", "sess2", total_tokens=850, cost_usd=0.01, now=200.0)
    soft_res = bm.check_and_track("t2", "agent2", "sess2", "UPDATE", "cfg", 100, now=201.0)
    assert soft_res.allowed is True
    assert soft_res.force_tier_1 is True

    hard_res = bm.check_and_track("t2", "agent2", "sess2", "UPDATE", "cfg", 200, now=202.0)
    assert hard_res.allowed is False
    assert hard_res.reason == "tenant_hard_budget_exceeded"

