from __future__ import annotations

import os
from typing import Any, Dict, List, Optional
import yaml

from guard.llm.types import ModelTier, RoutingDecision


class ModelRouter:
    """
    3-tier difficulty & risk-based model router (Tier 0 skip, Tier 1 fast, Tier 2 deep).
    Uses only trusted registry context and deterministic scores.
    """

    def __init__(self, config_path: str = "policies/routing.yaml"):
        self.config_path = config_path
        self.config: Dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                self.config = yaml.safe_load(f) or {}
        else:
            self.config = {}

    def _tier_cfg(self, tier: ModelTier) -> Dict[str, Any]:
        return self.config.get("routing", {}).get("tiers", {}).get(tier.value, {})

    def score_difficulty(
        self,
        canonical_action: Dict[str, Any],
        resolved_context: Dict[str, Any],
        deterministic_score: int = 0,
        deterministic_decision: str = "ALLOW",
        cumulative_proximity: float = 0.0,
        multi_step_flags: Optional[List[str]] = None,
    ) -> tuple[float, List[str]]:
        """Computes a normalized difficulty score in [0.0, 1.0] from trusted context."""
        reasons: List[str] = []
        rules = self.config.get("routing", {}).get("escalation_rules", {})
        high_envs = set(rules.get("high_risk_environments", ["production", "prod"]))
        high_data = set(rules.get("high_risk_data_classes", ["financial", "pii", "restricted", "secret"]))
        ext_sources = set(rules.get("external_source_types", ["external", "external_content"]))
        prox_thresh = float(rules.get("cumulative_proximity_threshold", 0.70))

        # Base difficulty from deterministic risk score (0..100 -> 0.0..0.60)
        difficulty = min(0.60, max(0.0, deterministic_score / 100.0 * 0.60))

        resource = resolved_context.get("resource") or {}
        env = str(resource.get("environment", resolved_context.get("environment", ""))).lower()
        data_class = str(resource.get("data_class", resolved_context.get("data_class", ""))).lower()

        if env in high_envs:
            difficulty += 0.20
            reasons.append(f"high_risk_env:{env}")

        if data_class in high_data:
            difficulty += 0.20
            reasons.append(f"high_risk_data:{data_class}")

        source_obj = canonical_action.get("source") or {}
        source_type = (
            source_obj.get("type", "") if isinstance(source_obj, dict) else str(source_obj)
        ).lower()
        if source_type in ext_sources:
            difficulty += 0.25
            reasons.append(f"untrusted_source:{source_type}")

        if cumulative_proximity > prox_thresh:
            difficulty += 0.20
            reasons.append(f"cumulative_proximity:{cumulative_proximity:.2f}")

        if multi_step_flags:
            difficulty += 0.20
            reasons.append(f"multi_step_anomaly:{','.join(multi_step_flags)}")

        action_name = str(canonical_action.get("action", "")).upper()
        if action_name in ("DELETE", "TRANSFER", "CHANGE_PERMISSION", "DEPLOY"):
            difficulty += 0.10
            reasons.append(f"sensitive_action:{action_name}")

        if deterministic_decision == "REVIEW" and not reasons:
            reasons.append("deterministic_review")

        return round(min(1.0, max(0.0, difficulty)), 4), reasons

    def route(
        self,
        canonical_action: Dict[str, Any],
        resolved_context: Dict[str, Any],
        deterministic_score: int = 0,
        deterministic_decision: str = "ALLOW",
        cumulative_proximity: float = 0.0,
        multi_step_flags: Optional[List[str]] = None,
        force_tier_1: bool = False,
    ) -> RoutingDecision:
        """Selects Tier 0, Tier 1, or Tier 2 based on deterministic outcome and difficulty."""
        # Tier 0: deterministic skip on low-risk ALLOW or hard BLOCK
        if deterministic_decision == "BLOCK":
            return RoutingDecision(
                tier=ModelTier.TIER_0,
                difficulty_score=0.0,
                reasons=["deterministic_block_skip"],
                model_preference="none",
                fallback_chain=[],
                timeout_seconds=0.0,
            )

        if deterministic_decision == "ALLOW" and deterministic_score < 25:
            return RoutingDecision(
                tier=ModelTier.TIER_0,
                difficulty_score=round(deterministic_score / 100.0, 4),
                reasons=["deterministic_low_risk_allow_skip"],
                model_preference="none",
                fallback_chain=[],
                timeout_seconds=0.0,
            )

        difficulty, reasons = self.score_difficulty(
            canonical_action=canonical_action,
            resolved_context=resolved_context,
            deterministic_score=deterministic_score,
            deterministic_decision=deterministic_decision,
            cumulative_proximity=cumulative_proximity,
            multi_step_flags=multi_step_flags,
        )

        tier_2_min = float(self._tier_cfg(ModelTier.TIER_2).get("difficulty_min", 0.65))
        has_tier2_trigger = any(
            r.startswith(("high_risk_env:", "high_risk_data:", "untrusted_source:", "cumulative_proximity:", "multi_step_anomaly:"))
            for r in reasons
        )

        if not force_tier_1 and (difficulty >= tier_2_min or has_tier2_trigger):
            chosen_tier = ModelTier.TIER_2
        else:
            chosen_tier = ModelTier.TIER_1
            if force_tier_1 and (difficulty >= tier_2_min or has_tier2_trigger):
                reasons.append("budget_soft_cap_downgrade_tier_1")

        cfg = self._tier_cfg(chosen_tier)
        models = cfg.get("models", [])
        default_model = models[0] if models else ("gemini-2.5-pro" if chosen_tier == ModelTier.TIER_2 else "gemini-2.0-flash")
        default_chain = (
            ["gemini_pro", "openai_frontier", "self_hosted_vllm", "deterministic_safe_review"]
            if chosen_tier == ModelTier.TIER_2
            else ["gemini_flash", "openai_mini", "self_hosted_vllm", "deterministic_safe_review"]
        )
        timeout = float(cfg.get("timeout_seconds", 6.0 if chosen_tier == ModelTier.TIER_2 else 2.5))

        return RoutingDecision(
            tier=chosen_tier,
            difficulty_score=difficulty,
            reasons=reasons or ["medium_risk_standard"],
            model_preference=default_model,
            fallback_chain=list(cfg.get("fallback_chain", default_chain)),
            timeout_seconds=timeout,
        )

