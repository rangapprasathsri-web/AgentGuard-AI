import os
import yaml
from typing import Any, Dict, List, Optional, Tuple
from common.canonical import canonical_json
from common.context_limiter import ContextLimiter
from common.llm_client import LLMClient
from common.schemas import AnalyzerOutput
from guard.llm.budgets import TokenBudgetManager
from guard.llm.context_manager import ContextManager
from guard.llm.fallback import FallbackExecutor
from guard.llm.prompt_builder import PromptBuilder
from guard.llm.rate_limiter import ProviderRateLimiter
from guard.llm.router import ModelRouter
from guard.llm.semantic_cache import SemanticCache
from guard.llm.types import LLMRequest, LLMResponse, ModelTier, RoutingDecision


class ConsequenceAnalyzer:
    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        context_limiter: Optional[ContextLimiter] = None,
        config_path: str = "config/analyzer.yaml",
        router: Optional[ModelRouter] = None,
        rate_limiter: Optional[ProviderRateLimiter] = None,
        fallback_executor: Optional[FallbackExecutor] = None,
        semantic_cache: Optional[SemanticCache] = None,
        prompt_builder: Optional[PromptBuilder] = None,
        context_manager: Optional[ContextManager] = None,
        budget_manager: Optional[TokenBudgetManager] = None,
    ):
        if llm_client is not None:
            self.llm_client = llm_client
        else:
            if os.getenv("LLM_MODE", "mock").lower() == "mock" and not os.getenv("LLM_MODEL"):
                os.environ["LLM_MODEL"] = "qwen/qwen-2.5-72b-instruct"
            self.llm_client = LLMClient()
        self.context_limiter = context_limiter or ContextLimiter()
        self.config_path = config_path
        self.model_preference = "qwen/qwen-2.5-72b-instruct"
        self.timeout = 4.0
        self.router = router or ModelRouter()
        self.rate_limiter = rate_limiter or ProviderRateLimiter()
        self.fallback_executor = fallback_executor or FallbackExecutor(rate_limiter=self.rate_limiter)
        self.semantic_cache = semantic_cache or SemanticCache()
        self.prompt_builder = prompt_builder or PromptBuilder()
        self.context_manager = context_manager or ContextManager()
        self.budget_manager = budget_manager or TokenBudgetManager()
        self.last_routing: Optional[RoutingDecision] = None
        self.last_response: Optional[LLMResponse] = None
        self.load_config()

    def load_config(self) -> None:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
                self.model_preference = cfg.get("model", self.model_preference)
                self.timeout = float(cfg.get("timeout_seconds", self.timeout))

    async def analyze(
        self,
        canonical_action: Dict[str, Any],
        resolved_context: Dict[str, Any],
        risk_factors: List[str],
        retrieved_policy_chunks: List[str],
        content_excerpt: Optional[str] = None,
        deterministic_score: int = 0,
        deterministic_decision: str = "ALLOW",
        cumulative_proximity: float = 0.0,
        multi_step_flags: Optional[List[str]] = None,
        priority: int = 0,
        policy_version: str = "v1",
        tenant_policy_summary: str = "",
        history_turns: Optional[List[str]] = None,
        session_id: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], str, str]:
        """
        Runs GenAI consequence analyzer through the v2 Control Plane:
          1. Tier 0 skip check
          2. TokenBudgetManager & runaway loop check
          3. SemanticCache lookup (strict tenant + policy_version + tool + env + data_class partition)
          4. ContextManager + PromptBuilder (static-first prefix-cache layout)
          5. FallbackExecutor + ProviderRateLimiter
          6. Invariant I4 one-way clamping
        """
        tenant_id = str(canonical_action.get("tenant_id", "demo"))
        agent_id = str(canonical_action.get("agent_id", ""))
        action_name = str(canonical_action.get("action", ""))
        tool_name = str(canonical_action.get("target", ""))
        res_ctx = resolved_context.get("resource") or {}
        environment = str(res_ctx.get("environment", resolved_context.get("environment", "unknown")))
        data_class = str(res_ctx.get("data_class", resolved_context.get("data_class", "unknown")))

        # Estimate tokens for budget check
        canonical_text = canonical_json({
            "action": canonical_action,
            "resolved_context": resolved_context,
        })
        est_input_tokens = max(128, (len(canonical_text) + len("\n".join(risk_factors))) // 4 + 256)

        # 1. Initial routing check (Tier 0 skip)
        routing = self.router.route(
            canonical_action=canonical_action,
            resolved_context=resolved_context,
            deterministic_score=deterministic_score,
            deterministic_decision=deterministic_decision,
            cumulative_proximity=cumulative_proximity,
            multi_step_flags=multi_step_flags,
        )
        self.last_routing = routing

        if routing.tier == ModelTier.TIER_0:
            status = "skipped_hard_block" if deterministic_decision == "BLOCK" else "skipped_low_risk"
            self.last_response = LLMResponse(
                content={
                    "consequences": [],
                    "suspicion_flags": [],
                    "confidence": 1.0,
                    "recommended_risk_delta": 0,
                },
                provider_used="none",
                tier_used=ModelTier.TIER_0,
                advisory_status=status,
            )
            return dict(self.last_response.content), status, "none"

        # 2. Token Budget & Runaway Loop Breaker
        budget_check = self.budget_manager.check_and_track(
            tenant_id=tenant_id,
            agent_id=agent_id,
            session_id=session_id,
            action_name=action_name,
            target=tool_name,
            estimated_input_tokens=est_input_tokens,
        )
        if not budget_check.allowed:
            status = "runaway_loop_detected" if budget_check.loop_detected else "budget_exhausted"
            content = {
                "consequences": [f"Advisory LLM halted: {budget_check.reason}"],
                "suspicion_flags": [budget_check.reason],
                "confidence": 0.0,
                "recommended_risk_delta": 0,
            }
            self.last_response = LLMResponse(
                content=content,
                provider_used="none",
                tier_used=routing.tier,
                advisory_status=status,
            )
            return content, status, "none"

        if budget_check.force_tier_1 and routing.tier == ModelTier.TIER_2:
            routing = self.router.route(
                canonical_action=canonical_action,
                resolved_context=resolved_context,
                deterministic_score=deterministic_score,
                deterministic_decision=deterministic_decision,
                cumulative_proximity=cumulative_proximity,
                multi_step_flags=multi_step_flags,
                force_tier_1=True,
            )
            self.last_routing = routing

        # 3. Scoped Semantic Cache Lookup
        intent_text = canonical_json({
            "action": action_name,
            "target": tool_name,
            "params": canonical_action.get("params", {}),
            "factors": risk_factors,
        })
        cached_resp, cache_hit, saved_usd = self.semantic_cache.get(
            tenant_id=tenant_id,
            policy_version=policy_version,
            tool_name=tool_name,
            environment=environment,
            data_class=data_class,
            action_name=action_name,
            intent_text=intent_text,
        )
        if cached_resp is not None:
            resp = LLMResponse(
                content=cached_resp,
                provider_used="semantic_cache",
                model_used="cache",
                tier_used=routing.tier,
                advisory_status="success",
                cache_hit=cache_hit,
            )
            resp.usage.saved_by_cache_usd = saved_usd
            self.last_response = resp
            return cached_resp, "success", "semantic_cache"

        # 4. Context Window Packing & Static-First Prompt Assembly
        packed, pack_status = self.context_manager.pack(
            system_prefix=tenant_policy_summary or "standard",
            canonical_action_json=canonical_text,
            risk_factors=risk_factors,
            rag_chunks=retrieved_policy_chunks,
            history_turns=history_turns,
            content_excerpt=content_excerpt,
        )
        if pack_status == "context_overflow" or packed is None:
            content = {
                "consequences": ["Context overflow: payload exceeded token limit"],
                "suspicion_flags": ["context_overflow"],
                "confidence": 0.0,
                "recommended_risk_delta": 0,
            }
            self.last_response = LLMResponse(
                content=content,
                provider_used="none",
                tier_used=routing.tier,
                advisory_status="context_overflow",
            )
            return content, "context_overflow", "none"

        assembled = self.prompt_builder.build(
            tenant_id=tenant_id,
            policy_version=policy_version,
            tenant_policy_summary=tenant_policy_summary,
            canonical_action_json=packed["canonical_action_json"],
            risk_factors=packed["risk_factors"],
            rag_chunks=packed["rag_chunks"],
            history_summary=packed["history_summary"],
            content_excerpt=packed["content_excerpt"],
        )

        # 5. Execute via FallbackExecutor + ProviderRateLimiter
        llm_req = LLMRequest(
            tenant_id=tenant_id,
            agent_id=agent_id,
            session_id=session_id,
            system_prompt=assembled.system_prompt,
            user_prompt=assembled.user_prompt,
            tier=routing.tier,
            model_preference=routing.model_preference or self.model_preference,
            max_output_tokens=self.budget_manager.max_output_tokens,
            timeout_seconds=routing.timeout_seconds or self.timeout,
            priority=priority,
        )

        chain = list(routing.fallback_chain)
        if self.llm_client.mode == "mock" and "mock" not in chain:
            chain = ["mock"] + chain

        async def _invoke(provider: str, key_id: str, req: LLMRequest) -> Dict[str, Any]:
            raw_result, _, _ = await self.llm_client.complete(
                system=req.system_prompt,
                user_prompt=req.user_prompt,
                schema_model=AnalyzerOutput,
                model_override=req.model_preference,
            )
            if raw_result is None:
                raise RuntimeError(f"provider_{provider}_failed")
            raw_result["_usage"] = {
                "model_used": req.model_preference or provider,
                "input_tokens": assembled.prefix_token_count + assembled.dynamic_token_count,
                "output_tokens": 64,
            }
            return raw_result

        total_in_tokens = assembled.prefix_token_count + assembled.dynamic_token_count
        llm_resp = await self.fallback_executor.execute(
            request=llm_req,
            fallback_chain=chain,
            invoker=_invoke,
            estimated_tokens=total_in_tokens,
        )
        llm_resp.usage.prefix_token_count = assembled.prefix_token_count
        llm_resp.usage.dynamic_token_count = assembled.dynamic_token_count
        llm_resp.usage.prefix_cache_ratio = assembled.prefix_cache_ratio
        self.last_response = llm_resp

        if llm_resp.advisory_status == "degraded_fallback" or llm_resp.content is None:
            return (
                llm_resp.content
                or {
                    "consequences": ["Analyzer unavailable: provider failure or timeout"],
                    "suspicion_flags": ["advisory_degraded_fallback"],
                    "confidence": 0.0,
                    "recommended_risk_delta": 0,
                },
                "degraded_fallback",
                llm_resp.provider_used,
            )

        # 6. Strict Code-Level Enforcement of Invariant I4
        raw_result = dict(llm_resp.content)
        raw_delta = int(raw_result.get("recommended_risk_delta", 0))
        clamped_delta = max(0, min(15, raw_delta))
        raw_result["recommended_risk_delta"] = clamped_delta

        # Update semantic cache & token budget usage
        est_cost = (llm_resp.usage.input_tokens * 0.15 + llm_resp.usage.output_tokens * 0.60) / 1_000_000.0
        llm_resp.usage.cost_usd = round(est_cost, 6)
        self.budget_manager.record_usage(
            tenant_id=tenant_id,
            agent_id=agent_id,
            session_id=session_id,
            total_tokens=llm_resp.usage.total_tokens,
            cost_usd=est_cost,
        )
        self.semantic_cache.put(
            tenant_id=tenant_id,
            policy_version=policy_version,
            tool_name=tool_name,
            environment=environment,
            data_class=data_class,
            intent_text=intent_text,
            response=raw_result,
            estimated_saved_usd=max(0.0002, est_cost),
        )

        return raw_result, "success", llm_resp.provider_used
