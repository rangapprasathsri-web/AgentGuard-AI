from __future__ import annotations

from pydantic import BaseModel, Field


class CostComparisonRequest(BaseModel):
    monthly_requests: int = Field(default=500_000, ge=1)
    avg_input_tokens: int = Field(default=1200, ge=1)
    avg_output_tokens: int = Field(default=120, ge=1)
    cache_hit_rate: float = Field(default=0.35, ge=0.0, le=0.99)
    prefix_cache_ratio: float = Field(default=0.50, ge=0.0, le=0.95)
    tier0_skip_rate: float = Field(default=0.30, ge=0.0, le=0.95)
    tier1_share: float = Field(default=0.55, ge=0.0, le=1.0)
    tier1_input_usd_per_1m: float = Field(default=0.15, ge=0.0)
    tier1_output_usd_per_1m: float = Field(default=0.60, ge=0.0)
    tier2_input_usd_per_1m: float = Field(default=2.50, ge=0.0)
    tier2_output_usd_per_1m: float = Field(default=10.00, ge=0.0)
    gpu_hourly_rate_usd: float = Field(default=1.20, ge=0.0)  # e.g. L4/A10G
    gpu_idle_pct: float = Field(default=0.25, ge=0.0, le=0.95)
    monthly_ops_overhead_usd: float = Field(default=400.0, ge=0.0)


def compare_gpu_vs_api(req: CostComparisonRequest) -> dict:
    # 1. Baseline: 100% requests sent uncached to Tier 2
    baseline_per_req = (
        req.avg_input_tokens * req.tier2_input_usd_per_1m
        + req.avg_output_tokens * req.tier2_output_usd_per_1m
    ) / 1_000_000.0
    baseline_api_monthly = baseline_per_req * req.monthly_requests

    # 2. Optimized Cloud API (Tier 0 skip + Semantic Cache + Prefix Cache 50% input discount + Tier 1/2 mix)
    llm_call_fraction = max(0.0, (1.0 - req.tier0_skip_rate) * (1.0 - req.cache_hit_rate))
    eff_input_tokens = req.avg_input_tokens * (1.0 - 0.50 * req.prefix_cache_ratio)

    tier2_share = max(0.0, 1.0 - req.tier1_share)
    t1_per_req = (
        eff_input_tokens * req.tier1_input_usd_per_1m
        + req.avg_output_tokens * req.tier1_output_usd_per_1m
    ) / 1_000_000.0
    t2_per_req = (
        eff_input_tokens * req.tier2_input_usd_per_1m
        + req.avg_output_tokens * req.tier2_output_usd_per_1m
    ) / 1_000_000.0

    blended_per_req = req.tier1_share * t1_per_req + tier2_share * t2_per_req
    optimized_api_monthly = req.monthly_requests * llm_call_fraction * blended_per_req

    # 3. Self-hosted vLLM GPU TCO (730 hrs/mo adjusted by utilization + ops overhead)
    gpu_monthly_compute = req.gpu_hourly_rate_usd * 730.0
    effective_gpu_tco = gpu_monthly_compute + req.monthly_ops_overhead_usd

    # Hybrid: Self-hosted vLLM handles Tier 1, Cloud API handles Tier 2
    hybrid_monthly = (gpu_monthly_compute * (1.0 - req.gpu_idle_pct * 0.5)) + (
        req.monthly_requests * llm_call_fraction * tier2_share * t2_per_req
    ) + (req.monthly_ops_overhead_usd * 0.5)

    # Break-even requests/day vs optimized API
    eff_cost_per_call = max(1e-9, llm_call_fraction * blended_per_req)
    break_even_monthly_reqs = effective_gpu_tco / eff_cost_per_call
    break_even_per_day = int(round(break_even_monthly_reqs / 30.0))

    if optimized_api_monthly <= effective_gpu_tco * 0.85:
        recommendation = "Use Cloud API"
    elif hybrid_monthly < optimized_api_monthly and hybrid_monthly <= effective_gpu_tco:
        recommendation = "Hybrid: Local vLLM Tier 1 + Cloud Tier 2"
    else:
        recommendation = "Self-Host vLLM"

    return {
        "baseline_api_monthly_usd": round(baseline_api_monthly, 2),
        "optimized_api_monthly_usd": round(optimized_api_monthly, 2),
        "self_hosted_gpu_monthly_tco_usd": round(effective_gpu_tco, 2),
        "hybrid_monthly_usd": round(hybrid_monthly, 2),
        "break_even_requests_per_day": break_even_per_day,
        "monthly_savings_vs_baseline_usd": round(baseline_api_monthly - optimized_api_monthly, 2),
        "recommendation": recommendation,
    }

