from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ModelTier(str, Enum):
    TIER_0 = "tier_0"  # skip_llm
    TIER_1 = "tier_1"  # fast_tier
    TIER_2 = "tier_2"  # deep_tier


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class ExecutionProfileName(str, Enum):
    REALTIME_INTERACTIVE = "realtime_interactive"
    HIGH_THROUGHPUT_AUDIT = "high_throughput_audit"


class UsageMetrics(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    prefix_token_count: int = 0
    dynamic_token_count: int = 0
    prefix_cache_ratio: float = 0.0
    ttft_ms: float = 0.0
    total_latency_ms: float = 0.0
    tokens_per_second: float = 0.0
    cost_usd: float = 0.0
    saved_by_routing_usd: float = 0.0
    saved_by_cache_usd: float = 0.0


class RoutingDecision(BaseModel):
    tier: ModelTier
    difficulty_score: float = Field(ge=0.0, le=1.0)
    reasons: List[str] = Field(default_factory=list)
    model_preference: str = "none"
    fallback_chain: List[str] = Field(default_factory=list)
    timeout_seconds: float = 4.0


class LLMRequest(BaseModel):
    tenant_id: str = "demo"
    agent_id: str = ""
    session_id: Optional[str] = None
    system_prompt: str
    user_prompt: str
    tier: ModelTier = ModelTier.TIER_1
    model_preference: Optional[str] = None
    max_output_tokens: int = 512
    timeout_seconds: float = 4.0
    priority: int = 0  # 0 = live gateway, 1 = background job
    stream: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    content: Optional[Dict[str, Any]] = None
    raw_text: str = ""
    provider_used: str = "none"
    model_used: str = "none"
    tier_used: ModelTier = ModelTier.TIER_0
    advisory_status: str = "success"  # success | skipped_low_risk | skipped_hard_block | degraded_fallback | budget_exhausted | context_overflow
    cache_hit: str = "miss"  # exact | semantic | miss
    prompt_hash: str = ""
    usage: UsageMetrics = Field(default_factory=UsageMetrics)
    error: Optional[str] = None


class StreamChunk(BaseModel):
    event: str  # stage | route | token | decision | error
    data: Dict[str, Any] = Field(default_factory=dict)

