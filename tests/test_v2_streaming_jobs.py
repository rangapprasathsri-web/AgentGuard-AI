import json
import os
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("LLM_MODE", "mock")
os.environ.setdefault("LLM_MODEL", "qwen/qwen-2.5-72b-instruct")
os.environ.setdefault("SERVICE_KEY", "ag_unit_svckey_alpha_bravo_charlie")
os.environ.setdefault("AUDIT_HMAC_KEY", "ag_unit_hmackey_alpha_bravo_charlie")

from guard.jobs.batch_audit import BatchAuditRunner
from guard.jobs.queue import AsyncJobQueue
from guard.jobs.worker import JobWorker
from guard.llm.vllm_adapter import VLLMAdapter
from guard.main import app


def test_v2_authorize_stream_and_metrics():
    client = TestClient(app)
    payload = {
        "tenant_id": "demo",
        "agent_id": "finance-agent-01",
        "action": "CREATE",
        "target": "payments_api",
        "params": {"amount": 9000, "customer_id": "cust_1"},
        "source": {"type": "user"},
    }
    resp = client.post("/v2/authorize/stream", json=payload)
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")

    body = resp.text
    assert "event: stage" in body
    assert "event: route" in body
    assert "event: token" in body
    assert "event: decision" in body

    metrics_resp = client.get("/v2/metrics")
    assert metrics_resp.status_code == 200
    m = metrics_resp.json()
    assert m["inference"]["total_requests"] >= 1
    assert "p50" in m["inference"]["ttft_ms"]
    assert m["vllm"]["mode"] == "mock_simulator"
    assert m["vllm"]["paged_attention"]["block_size"] == 16


def test_v2_profile_switch():
    client = TestClient(app)
    r1 = client.post("/v2/profile", json={"profile": "high_throughput_audit"})
    assert r1.status_code == 200
    assert r1.json()["active_profile"] == "high_throughput_audit"
    assert r1.json()["batch_size"] == 16

    r2 = client.post("/v2/profile", json={"profile": "realtime_interactive"})
    assert r2.status_code == 200
    assert r2.json()["active_profile"] == "realtime_interactive"
    assert r2.json()["streaming"] is True

    r_bad = client.post("/v2/profile", json={"profile": "unknown_profile"})
    assert r_bad.status_code == 400


def test_vllm_prometheus_parser():
    sample_prom = """
# HELP vllm:num_requests_running Number of requests currently running on GPU.
vllm:num_requests_running{model_name="Qwen2.5-7B"} 12
vllm:num_requests_waiting{model_name="Qwen2.5-7B"} 3
vllm:gpu_cache_usage_perc{model_name="Qwen2.5-7B"} 0.64
vllm:time_to_first_token_seconds_sum{model_name="Qwen2.5-7B"} 0.045
"""
    parsed = VLLMAdapter.parse_prometheus_metrics(sample_prom)
    assert parsed["num_requests_running"] == 12.0
    assert parsed["num_requests_waiting"] == 3.0
    assert parsed["gpu_cache_usage_perc"] == pytest.approx(0.64)


def test_async_jobs_and_batch_audit(tmp_path):
    q = AsyncJobQueue(db_path=str(tmp_path / "jobs.db"))
    runner = BatchAuditRunner(export_dir=str(tmp_path / "batch"))
    worker = JobWorker(queue=q, batch_runner=runner)

    job_id = q.enqueue(
        "batch_audit",
        {
            "records": [
                {"decision_id": "d1", "decision": "ALLOW", "risk_score": 15, "target": "sales_db"},
                {"decision_id": "d2", "decision": "BLOCK", "risk_score": 95, "target": "customers_prod"},
            ]
        },
        tenant_id="demo",
    )
    done = worker.process_one()
    assert done is not None
    assert done["status"] == "completed"
    assert done["progress_pct"] == 100
    assert done["result"]["records_processed"] == 2
    assert done["result"]["batch_discount_pct"] == 50.0
    assert os.path.exists(done["result"]["jsonl_path"])

    # Test API endpoints for jobs
    client = TestClient(app)
    r_replay = client.post("/v2/jobs/policy-replay", json={"tenant_id": "demo", "payload": {}})
    assert r_replay.status_code == 200
    assert r_replay.json()["status"] == "completed"

    r_get = client.get(f"/v2/jobs/{r_replay.json()['job_id']}")
    assert r_get.status_code == 200
    assert r_get.json()["job_type"] == "policy_replay"


def test_v2_cost_compare_and_summary():
    client = TestClient(app)
    r = client.post(
        "/v2/cost/compare",
        json={
            "monthly_requests": 1000000,
            "avg_input_tokens": 1200,
            "avg_output_tokens": 120,
            "cache_hit_rate": 0.4,
            "prefix_cache_ratio": 0.5,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["optimized_api_monthly_usd"] < data["baseline_api_monthly_usd"]
    assert data["recommendation"] in (
        "Use Cloud API",
        "Hybrid: Local vLLM Tier 1 + Cloud Tier 2",
        "Self-Host vLLM",
    )

    s = client.get("/v2/cost/summary")
    assert s.status_code == 200
    assert "total_cost_usd" in s.json()


def test_healthz_readyz_and_prometheus_metrics():
    client = TestClient(app)
    hz = client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json()["status"] == "alive"

    rz = client.get("/readyz")
    assert rz.status_code == 200
    assert rz.json()["status"] == "ready"
    assert rz.json()["checks"]["database"]["ok"] is True

    pm = client.get("/metrics")
    assert pm.status_code == 200
    assert "agentguard_requests_total" in pm.text
