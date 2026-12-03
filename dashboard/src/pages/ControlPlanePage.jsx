import React, { useState, useEffect } from 'react';
import { Activity, Cpu, DollarSign, Zap, Server, Play, RefreshCw, Layers } from 'lucide-react';

export default function ControlPlanePage({ guardApi = 'http://localhost:8001' }) {
  const [metrics, setMetrics] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [streamLog, setStreamLog] = useState([]);
  const [streaming, setStreaming] = useState(false);

  // GPU vs API Estimator state
  const [simInput, setSimInput] = useState({
    monthly_requests: 500000,
    avg_input_tokens: 1200,
    avg_output_tokens: 120,
    cache_hit_rate: 0.35,
    prefix_cache_ratio: 0.50,
    gpu_hourly_rate_usd: 1.20,
    gpu_idle_pct: 0.25,
    monthly_ops_overhead_usd: 400,
  });
  const [simResult, setSimResult] = useState(null);

  const fetchMetrics = async () => {
    try {
      const [mRes, jRes] = await Promise.all([
        fetch(`${guardApi}/v2/metrics`),
        fetch(`${guardApi}/v2/jobs?limit=10`),
      ]);
      if (mRes.ok) setMetrics(await mRes.json());
      if (jRes.ok) {
        const jData = await jRes.json();
        setJobs(jData.jobs || []);
      }
    } catch {
      // ignore offline error
    }
  };

  useEffect(() => {
    fetchMetrics();
  }, [guardApi]);

  const switchProfile = async (profile) => {
    await fetch(`${guardApi}/v2/profile`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile }),
    });
    fetchMetrics();
  };

  const runCostCompare = async () => {
    const res = await fetch(`${guardApi}/v2/cost/compare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(simInput),
    });
    if (res.ok) setSimResult(await res.json());
  };

  const triggerJob = async (endpoint) => {
    await fetch(`${guardApi}/v2/jobs/${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenant_id: 'demo', payload: {} }),
    });
    fetchMetrics();
  };

  const runStreamDemo = async () => {
    setStreaming(true);
    setStreamLog([]);
    try {
      const res = await fetch(`${guardApi}/v2/authorize/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tenant_id: 'demo',
          agent_id: 'finance-agent-01',
          action: 'CREATE',
          target: 'payments_api',
          params: { amount: 9000, customer_id: 'cust_demo' },
          source: { type: 'user' },
        }),
      });
      const text = await res.text();
      setStreamLog(text.split('\n\n').filter(Boolean));
      fetchMetrics();
    } finally {
      setStreaming(false);
    }
  };

  const inf = metrics?.inference || {};
  const cache = metrics?.cache_stats || {};
  const vllm = metrics?.vllm || {};
  const cost = metrics?.cost || {};
  const activeProfile = metrics?.profile?.active_profile || 'realtime_interactive';

  return (
    <div className="space-y-6">
      {/* Header & Profile Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-4 bg-slate-900/70 border border-slate-800 rounded-xl p-4">
        <div>
          <h2 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-emerald-400" />
            <span>v2 Inference, Reliability & Cost Control Plane</span>
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Advisory LLM routing, semantic/prefix caching, vLLM PagedAttention telemetry, and GPU vs. API TCO.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => switchProfile('realtime_interactive')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${
              activeProfile === 'realtime_interactive'
                ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-800 text-slate-400 border-slate-700'
            }`}
          >
            Realtime Interactive
          </button>
          <button
            onClick={() => switchProfile('high_throughput_audit')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${
              activeProfile === 'high_throughput_audit'
                ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-800 text-slate-400 border-slate-700'
            }`}
          >
            High-Throughput Audit
          </button>
          <button
            onClick={fetchMetrics}
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
            title="Refresh Telemetry"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Telemetry Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <Zap className="w-3.5 h-3.5 text-amber-400" /> TTFT (p50 / p95)
          </div>
          <div className="text-xl font-mono text-slate-100 mt-2">
            {inf.ttft_ms?.p50 ?? 0}ms / {inf.ttft_ms?.p95 ?? 0}ms
          </div>
          <div className="text-[11px] text-slate-500 mt-1">Requests: {inf.total_requests ?? 0}</div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-cyan-400" /> Cache Hit Rate
          </div>
          <div className="text-xl font-mono text-slate-100 mt-2">
            {((cache.hit_rate ?? 0) * 100).toFixed(1)}%
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            Exact: {cache.exact_hits ?? 0} | Semantic: {cache.semantic_hits ?? 0}
          </div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <Server className="w-3.5 h-3.5 text-purple-400" /> vLLM PagedAttention
          </div>
          <div className="text-xl font-mono text-slate-100 mt-2">
            {((vllm.paged_attention?.gpu_cache_usage_perc ?? 0) * 100).toFixed(0)}% KV Used
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            Running: {vllm.continuous_batching?.num_requests_running ?? 0} | Waiting: {vllm.continuous_batching?.num_requests_waiting ?? 0}
          </div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4">
          <div className="text-xs text-slate-400 flex items-center gap-1.5">
            <DollarSign className="w-3.5 h-3.5 text-emerald-400" /> Cost & Savings
          </div>
          <div className="text-xl font-mono text-emerald-400 mt-2">
            ${(cost.total_cost_usd ?? 0).toFixed(4)}
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            Savings vs Baseline: {(cost.savings_pct ?? 0).toFixed(1)}%
          </div>
        </div>
      </div>

      {/* SSE Stream Demo & Async Jobs */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium text-slate-200 flex items-center gap-2">
              <Activity className="w-4 h-4 text-emerald-400" /> Live SSE Streamed Authorization
            </h3>
            <button
              onClick={runStreamDemo}
              disabled={streaming}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-medium text-white flex items-center gap-1.5"
            >
              <Play className="w-3 h-3" /> {streaming ? 'Streaming...' : 'Stream /v2/authorize'}
            </button>
          </div>
          <div className="bg-slate-950 border border-slate-800 rounded-lg p-3 h-48 overflow-y-auto font-mono text-[11px] text-slate-300 space-y-1.5">
            {streamLog.length === 0 ? (
              <div className="text-slate-500">Click "Stream /v2/authorize" to observe real-time stage, route, token, and decision SSE events.</div>
            ) : (
              streamLog.map((entry, idx) => (
                <pre key={idx} className="whitespace-pre-wrap border-b border-slate-900 pb-1">{entry}</pre>
              ))
            )}
          </div>
        </div>

        {/* Async Jobs & Batch Audit */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-slate-200">Async & Offline Batch Pipelines</h3>
            <div className="flex gap-2">
              <button onClick={() => triggerJob('policy-replay')} className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 border border-slate-700">
                Policy Replay
              </button>
              <button onClick={() => triggerJob('redteam-suite')} className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 border border-slate-700">
                Red-Team Sweep
              </button>
              <button onClick={() => triggerJob('batch-audit')} className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-emerald-300 border border-emerald-700/50">
                JSONL Batch Audit
              </button>
            </div>
          </div>
          <div className="space-y-1.5 max-h-48 overflow-y-auto">
            {jobs.length === 0 ? (
              <div className="text-xs text-slate-500">No background jobs queued yet.</div>
            ) : (
              jobs.map((j) => (
                <div key={j.job_id} className="flex items-center justify-between bg-slate-950 border border-slate-800 rounded px-3 py-1.5 text-xs">
                  <div>
                    <span className="font-mono text-slate-300">{j.job_id}</span>
                    <span className="ml-2 text-slate-400">{j.job_type}</span>
                  </div>
                  <span className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono text-[10px]">
                    {j.status} ({j.progress_pct}%)
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* GPU vs API Break-Even Simulator */}
      <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-slate-200">GPU vs. API Break-Even Cost Simulator</h3>
          <button
            onClick={runCostCompare}
            className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white"
          >
            Calculate TCO & Break-Even
          </button>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
          <label className="space-y-1">
            <span className="text-slate-400">Monthly Requests</span>
            <input
              type="number"
              value={simInput.monthly_requests}
              onChange={(e) => setSimInput({ ...simInput, monthly_requests: Number(e.target.value) })}
              className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1 text-slate-200"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">Cache Hit Rate (0-0.99)</span>
            <input
              type="number"
              step="0.05"
              value={simInput.cache_hit_rate}
              onChange={(e) => setSimInput({ ...simInput, cache_hit_rate: Number(e.target.value) })}
              className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1 text-slate-200"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">GPU Hourly Rate ($)</span>
            <input
              type="number"
              step="0.1"
              value={simInput.gpu_hourly_rate_usd}
              onChange={(e) => setSimInput({ ...simInput, gpu_hourly_rate_usd: Number(e.target.value) })}
              className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1 text-slate-200"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-400">Monthly Ops Overhead ($)</span>
            <input
              type="number"
              value={simInput.monthly_ops_overhead_usd}
              onChange={(e) => setSimInput({ ...simInput, monthly_ops_overhead_usd: Number(e.target.value) })}
              className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1 text-slate-200"
            />
          </label>
        </div>

        {simResult && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3 bg-slate-950 border border-slate-800 rounded-lg p-3 text-xs">
            <div>
              <div className="text-slate-400">Baseline API/mo</div>
              <div className="font-mono text-rose-400 text-sm">${simResult.baseline_api_monthly_usd}</div>
            </div>
            <div>
              <div className="text-slate-400">Optimized API/mo</div>
              <div className="font-mono text-emerald-400 text-sm">${simResult.optimized_api_monthly_usd}</div>
            </div>
            <div>
              <div className="text-slate-400">Self-Hosted GPU TCO/mo</div>
              <div className="font-mono text-slate-200 text-sm">${simResult.self_hosted_gpu_monthly_tco_usd}</div>
            </div>
            <div>
              <div className="text-slate-400">Break-Even Req/Day</div>
              <div className="font-mono text-cyan-400 text-sm">{simResult.break_even_requests_per_day.toLocaleString()}</div>
            </div>
            <div>
              <div className="text-slate-400">Recommendation</div>
              <div className="font-semibold text-amber-300 text-xs mt-0.5">{simResult.recommendation}</div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

