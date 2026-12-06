from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, Optional
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from common.schemas import ActionRequest, DecisionOutcome
from guard.cost.estimator import CostComparisonRequest, compare_gpu_vs_api
from guard.policy_version import get_policy_version
from guard.state import (
    agent_reg,
    analyzer_v2,
    cost_ledger_v2,
    job_queue_v2,
    job_worker_v2,
    metrics_v2,
    pipeline,
    profile_mgr_v2,
    rag_engine,
    res_reg,
    risk_engine,
    rules_engine,
    verify_service_key,
    vllm_adapter_v2,
)

router = APIRouter()


def _sse_event(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


class ProfileSwitchBody(BaseModel):
    profile: str


class AsyncJobBody(BaseModel):
    tenant_id: str = "demo"
    payload: Dict[str, Any] = {}
    run_immediately: bool = True


@router.post("/v2/authorize/stream")
async def authorize_stream_v2(
    request: ActionRequest,
    x_service_key: Optional[str] = Header(None),
):
    if x_service_key:
        verify_service_key(x_service_key)

    async def event_generator():
        t_start = time.monotonic()

        agent = agent_reg.get(request.agent_id, tenant_id=request.tenant_id)
        resource = res_reg.get(request.target, tenant_id=request.tenant_id)
        is_known = res_reg.is_known(request.target, tenant_id=request.tenant_id)
        yield _sse_event("stage", {
            "stage": "context_resolved",
            "ms": round((time.monotonic() - t_start) * 1000.0, 2),
        })

        matched = rules_engine.evaluate_all(request, agent, resource, is_known)
        hard_block = any(p.severity == DecisionOutcome.BLOCK for p in matched)
        det_score, _, factors, det_decision = risk_engine.evaluate(request, agent, resource, is_known)
        yield _sse_event("stage", {
            "stage": "deterministic_policy",
            "decision": "BLOCK" if hard_block else det_decision.value,
            "score": det_score,
            "ms": round((time.monotonic() - t_start) * 1000.0, 2),
        })

        t_llm = time.monotonic()
        resolved_ctx = {
            "agent": agent.to_dict() if agent else {},
            "resource": resource.to_dict() if resource else {"environment": "unknown", "data_class": "unknown"},
        }
        canonical_action = {
            "tenant_id": request.tenant_id,
            "agent_id": request.agent_id,
            "action": request.action.value,
            "target": request.target,
            "params": request.params,
            "source": request.source.model_dump(),
        }
        policy_ver = get_policy_version(tenant_id=request.tenant_id, rag_engine=rag_engine)
        rag_chunks, rag_citations, _ = rag_engine.retrieve(
            action=request.action.value,
            target=request.target,
            department=agent.department if agent else "",
            top_k=3,
            tenant_id=request.tenant_id,
        )
        analyzer_result, analyzer_status, provider_used = await analyzer_v2.analyze(
            canonical_action=canonical_action,
            resolved_context=resolved_ctx,
            risk_factors=factors,
            retrieved_policy_chunks=rag_chunks,
            content_excerpt=request.source.content_excerpt,
            deterministic_score=det_score,
            deterministic_decision="BLOCK" if hard_block else det_decision.value,
            policy_version=policy_ver,
        )
        routing = analyzer_v2.last_routing
        llm_resp = analyzer_v2.last_response

        yield _sse_event("route", {
            "tier": routing.tier.value if routing else "tier_0",
            "provider": provider_used,
            "cache": llm_resp.cache_hit if llm_resp else "miss",
            "difficulty_score": routing.difficulty_score if routing else 0.0,
        })

        consequences_text = "; ".join(analyzer_result.get("consequences", [])) or "Deterministic evaluation complete."
        words = consequences_text.split(" ")
        first_token_ms = None
        for idx, word in enumerate(words):
            if first_token_ms is None:
                first_token_ms = round((time.monotonic() - t_llm) * 1000.0, 2)
            chunk_text = word + (" " if idx < len(words) - 1 else "")
            yield _sse_event("token", {"delta": chunk_text, "ttft_ms": first_token_ms})
            await asyncio.sleep(0)

        analyzer_payload = dict(analyzer_result)
        analyzer_payload["status"] = analyzer_status
        eval_resp = pipeline.evaluate(
            request,
            analyzer_output=analyzer_payload,
            rag_citations=rag_citations,
        )
        total_ms = round((time.monotonic() - t_start) * 1000.0, 2)
        ttft_ms = first_token_ms or total_ms

        in_tok = llm_resp.usage.input_tokens if llm_resp else 0
        out_tok = llm_resp.usage.output_tokens if llm_resp else 0
        cost_usd = llm_resp.usage.cost_usd if llm_resp else 0.0
        saved_cache_usd = llm_resp.usage.saved_by_cache_usd if llm_resp else 0.0
        prefix_ratio = llm_resp.usage.prefix_cache_ratio if llm_resp else 0.0
        cache_hit = llm_resp.cache_hit if llm_resp else "miss"
        tier_val = routing.tier.value if routing else "tier_0"

        metrics_v2.record(
            ttft_ms=ttft_ms,
            total_latency_ms=total_ms,
            tokens_per_second=(out_tok / max(0.001, total_ms / 1000.0)) if out_tok else 0.0,
            tier=tier_val,
            provider=provider_used,
            cache_hit=cache_hit,
            prefix_cache_ratio=prefix_ratio,
            decision=eval_resp.decision.value,
            decision_source=eval_resp.decision_source,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost_usd,
        )
        cost_ledger_v2.record(
            decision_id=eval_resp.decision_id,
            tenant_id=request.tenant_id,
            agent_id=request.agent_id,
            tier=tier_val,
            provider=provider_used,
            cache_hit=cache_hit,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost_usd,
            saved_by_cache_usd=saved_cache_usd,
        )

        yield _sse_event("decision", {
            "decision_id": eval_resp.decision_id,
            "final_decision": eval_resp.decision.value,
            "risk_score": eval_resp.risk_score,
            "decision_source": eval_resp.decision_source,
            "action_hash": eval_resp.action_hash,
            "approval_id": eval_resp.approval_id,
            "cost_usd": cost_usd,
            "ttft_ms": ttft_ms,
            "total_ms": total_ms,
        })

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/v2/metrics")
async def get_metrics_v2(tenant_id: Optional[str] = Query(None)):
    vllm_stats = await vllm_adapter_v2.get_telemetry()
    return {
        "inference": metrics_v2.summary(),
        "cache_stats": analyzer_v2.semantic_cache.stats(),
        "circuit_breakers": analyzer_v2.fallback_executor.circuit_states(),
        "rate_limits": analyzer_v2.rate_limiter.snapshot(),
        "profile": profile_mgr_v2.to_dict(),
        "vllm": vllm_stats,
        "cost": cost_ledger_v2.summary(tenant_id=tenant_id),
    }


@router.post("/v2/profile")
async def switch_profile_v2(body: ProfileSwitchBody):
    try:
        profile_mgr_v2.set_profile(body.profile)
        return profile_mgr_v2.to_dict()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/v2/jobs/policy-replay")
async def enqueue_policy_replay_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("policy_replay", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@router.post("/v2/jobs/redteam-suite")
async def enqueue_redteam_suite_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("redteam_suite", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@router.post("/v2/jobs/batch-audit")
async def enqueue_batch_audit_v2(body: AsyncJobBody):
    job_id = job_queue_v2.enqueue("batch_audit", body.payload, tenant_id=body.tenant_id)
    if body.run_immediately:
        job_worker_v2.process_one()
    return job_queue_v2.get_job(job_id)


@router.get("/v2/jobs")
async def list_jobs_v2(tenant_id: Optional[str] = Query(None), limit: int = Query(50, ge=1, le=200)):
    return {"jobs": job_queue_v2.list_jobs(tenant_id=tenant_id, limit=limit)}


@router.get("/v2/jobs/{job_id}")
async def get_job_v2(job_id: str, tenant_id: Optional[str] = Query(None)):
    job = job_queue_v2.get_job(job_id, tenant_id=tenant_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/v2/cost/compare")
async def compare_cost_v2(body: CostComparisonRequest):
    return compare_gpu_vs_api(body)


@router.get("/v2/cost/summary")
async def cost_summary_v2(tenant_id: Optional[str] = Query(None)):
    return cost_ledger_v2.summary(tenant_id=tenant_id)

