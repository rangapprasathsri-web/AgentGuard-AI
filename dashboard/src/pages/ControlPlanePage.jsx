import React, { useState, useEffect } from 'react';
import {
  Activity, Cpu, DollarSign, Zap, Server, Play, RefreshCw, Layers,
  ShieldCheck, ChevronDown, ChevronRight, CheckCircle2, AlertTriangle
} from 'lucide-react';

const PIPELINE_STEPS = [
  { id: 'context', label: 'Context' },
  { id: 'policy', label: 'Deterministic Policy' },
  { id: 'router', label: 'Router / Cache' },
  { id: 'llm', label: 'Advisory LLM Stream' },
  { id: 'decision', label: 'Decision + Audit Hash' },
];

export default function ControlPlanePage({ guardApi = 'http://localhost:8001', onNotify }) {
  const [subTab, setSubTab] = useState('stream'); // 'stream' | 'resilience' | 'cost_jobs'
  const [metrics, setMetrics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [jobs, setJobs] = useState([]);
  const [vllmOpen, setVllmOpen] = useState(false);

  // Live Stream & Pipeline Stepper state
  const [streaming, setStreaming] = useState(false);
  const [stepStates, setStepStates] = useState({}); // stepId -> { status: 'done'|'active', ms?: number }
  const [routeMeta, setRouteMeta] = useState(null);
  const [streamTokens, setStreamTokens] = useState('');
  const [decisionMeta, setDecisionMeta] = useState(null);
  const [actionTarget, setActionTarget] = useState('payments_api');
  const [actionAmount, setActionAmount] = useState(9000);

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
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchMetrics();
  }, [guardApi]);

  const switchProfile = async (profile) => {
    try {
      const res = await fetch(`${guardApi}/v2/profile`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profile }),
      });
      if (res.ok && onNotify) {
        onNotify('success', 'Execution profile updated', `Switched to ${profile}`);
      }
      fetchMetrics();
    } catch {
      if (onNotify) onNotify('error', 'Profile switch failed', 'Guard service unreachable.');
    }
  };

  const runCostCompare = async () => {
    try {
      const res = await fetch(`${guardApi}/v2/cost/compare`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(simInput),
      });
      if (res.ok) {
        setSimResult(await res.json());
        if (onNotify) onNotify('info', 'TCO Calculated', 'Updated GPU vs. API break-even model.');
      }
    } catch {
      if (onNotify) onNotify('error', 'Calculation failed', 'Guard service unreachable.');
    }
  };

  const triggerJob = async (endpoint, label) => {
    try {
      const res = await fetch(`${guardApi}/v2/jobs/${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tenant_id: 'demo', payload: {} }),
      });
      if (res.ok && onNotify) {
        onNotify('success', `${label} queued`, 'Background job completed in SQLite queue.');
      }
      fetchMetrics();
    } catch {
      if (onNotify) onNotify('error', 'Job enqueue failed', 'Guard service unreachable.');
    }
  };

  const runStreamDemo = async () => {
    setStreaming(true);
    setStepStates({ context: { status: 'active' } });
    setRouteMeta(null);
    setStreamTokens('');
    setDecisionMeta(null);

    try {
      const res = await fetch(`${guardApi}/v2/authorize/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tenant_id: 'demo',
          agent_id: 'finance-agent-01',
          action: 'CREATE',
          target: actionTarget,
          params: { amount: Number(actionAmount), customer_id: 'cust_demo' },
          source: { type: 'user' },
        }),
      });
      const text = await res.text();
      const blocks = text.split('\n\n').filter(Boolean);
      let tokensBuf = '';

      for (const block of blocks) {
        const lines = block.split('\n');
        const evtLine = lines.find((l) => l.startsWith('event:'));
        const dataLine = lines.find((l) => l.startsWith('data:'));
        if (!evtLine || !dataLine) continue;
        const evt = evtLine.replace('event:', '').trim();
        const payload = JSON.parse(dataLine.replace('data:', '').trim());

        if (evt === 'stage') {
          if (payload.stage === 'context_resolved') {
            setStepStates((s) => ({ ...s, context: { status: 'done', ms: payload.ms }, policy: { status: 'active' } }));
          } else if (payload.stage === 'deterministic_policy') {
            setStepStates((s) => ({ ...s, policy: { status: 'done', ms: payload.ms }, router: { status: 'active' } }));
          }
        } else if (evt === 'route') {
          setRouteMeta(payload);
          setStepStates((s) => ({ ...s, router: { status: 'done' }, llm: { status: 'active' } }));
        } else if (evt === 'token') {
          tokensBuf += payload.delta || '';
          setStreamTokens(tokensBuf);
          setStepStates((s) => ({ ...s, llm: { status: 'done', ms: payload.ttft_ms }, decision: { status: 'active' } }));
        } else if (evt === 'decision') {
          setDecisionMeta(payload);
          setStepStates((s) => ({ ...s, decision: { status: 'done', ms: payload.total_ms } }));
        }
      }
      fetchMetrics();
    } catch {
      if (onNotify) onNotify('error', 'Stream failed', 'Could not reach the streaming authorization endpoint.');
    } finally {
      setStreaming(false);
    }
  };

  const inf = metrics?.inference || {};
  const cache = metrics?.cache_stats || {};
  const vllm = metrics?.vllm || {};
  const cost = metrics?.cost || {};
  const circuits = metrics?.circuit_breakers || {};
  const activeProfile = metrics?.profile?.active_profile || 'realtime_interactive';

  const openCircuits = Object.values(circuits).filter((s) => s === 'open').length;
  const tierCounts = inf.tier_counts || {};
  const totalTiers = Math.max(1, Object.values(tierCounts).reduce((a, b) => a + b, 0));

  return (
    <div className="space-y-5">
      {/* 4 Crisp KPI Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {loading ? (
          Array.from({ length: 4 }).map((_, i) => (
            <div
              key={i}
              className="h-24 rounded-2xl border animate-pulse"
              style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
            />
          ))
        ) : (
          <>
            <div
              className="rounded-2xl border p-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="text-xs font-medium flex items-center gap-1.5" style={{ color: 'var(--muted)' }}>
                <Zap className="w-3.5 h-3.5 text-[#6938EF] dark:text-[#7C5CF5]" /> TTFT (p50 / p95)
              </div>
              <div className="text-xl font-bold font-mono tabular-nums mt-2" style={{ color: 'var(--ink)' }}>
                {inf.ttft_ms?.p50 ?? 0}ms / {inf.ttft_ms?.p95 ?? 0}ms
              </div>
              <div className="text-[11px] mt-1 tabular-nums" style={{ color: 'var(--muted)' }}>
                {inf.total_requests ?? 0} total traced requests
              </div>
            </div>

            <div
              className="rounded-2xl border p-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="text-xs font-medium flex items-center gap-1.5" style={{ color: 'var(--muted)' }}>
                <Layers className="w-3.5 h-3.5 text-[#6938EF] dark:text-[#7C5CF5]" /> Cache Hit Rate
              </div>
              <div className="text-xl font-bold font-mono tabular-nums mt-2" style={{ color: 'var(--ink)' }}>
                {((cache.hit_rate ?? 0) * 100).toFixed(1)}%
              </div>
              <div className="text-[11px] mt-1 tabular-nums" style={{ color: 'var(--muted)' }}>
                Exact: {cache.exact_hits ?? 0} · Semantic: {cache.semantic_hits ?? 0}
              </div>
            </div>

            <div
              className="rounded-2xl border p-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="text-xs font-medium flex items-center gap-1.5" style={{ color: 'var(--muted)' }}>
                <DollarSign className="w-3.5 h-3.5 text-[#1E7B34] dark:text-[#4ADE80]" /> Total Cost Saved
              </div>
              <div className="text-xl font-bold font-mono tabular-nums mt-2 text-[#1E7B34] dark:text-[#4ADE80]">
                {(cost.savings_pct ?? 0).toFixed(1)}%
              </div>
              <div className="text-[11px] mt-1 tabular-nums" style={{ color: 'var(--muted)' }}>
                Spend: ${(cost.total_cost_usd ?? 0).toFixed(4)} vs ${(cost.total_baseline_usd ?? 0).toFixed(4)}
              </div>
            </div>

            <div
              className="rounded-2xl border p-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="text-xs font-medium flex items-center gap-1.5" style={{ color: 'var(--muted)' }}>
                <ShieldCheck className="w-3.5 h-3.5 text-[#1E7B34] dark:text-[#4ADE80]" /> Provider Health
              </div>
              <div className="text-xl font-bold mt-2 flex items-center gap-2">
                {openCircuits === 0 ? (
                  <span className="text-[#1E7B34] dark:text-[#4ADE80]">All Healthy</span>
                ) : (
                  <span className="text-[#8A4B00] dark:text-[#FBBF24]">{openCircuits} Degraded</span>
                )}
              </div>
              <div className="text-[11px] mt-1" style={{ color: 'var(--muted)' }}>
                Failover chain: Cloud → vLLM → REVIEW
              </div>
            </div>
          </>
        )}
      </div>

      {/* Sub-Tabs Navigation + Refresh */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="inline-flex rounded-full p-1 border"
          style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
        >
          {[
            { id: 'stream', label: 'Live Stream & Pipeline Trace' },
            { id: 'resilience', label: 'Routing, Cache & Resilience' },
            { id: 'cost_jobs', label: 'Cost Ops & Async Jobs' },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setSubTab(t.id)}
              className={`px-4 py-1.5 rounded-full text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF] ${
                subTab === t.id
                  ? 'bg-[#6938EF] dark:bg-[#7C5CF5] text-white'
                  : 'opacity-75 hover:opacity-100'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <button
          onClick={fetchMetrics}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-medium hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          style={{ borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
        >
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {/* SUB-TAB 1: Live Stream & Pipeline Trace */}
      {subTab === 'stream' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left: Trigger & Execution Profile */}
          <div
            className="lg:col-span-4 rounded-2xl border p-5 space-y-4"
            style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
          >
            <h3 className="text-sm font-semibold flex items-center gap-2">
              <Activity className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
              <span>Stream Authorization</span>
            </h3>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-medium mb-1" style={{ color: 'var(--muted)' }}>Execution Profile</label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    onClick={() => switchProfile('realtime_interactive')}
                    className={`px-2.5 py-2 rounded-xl border text-[11px] font-semibold transition-colors ${
                      activeProfile === 'realtime_interactive'
                        ? 'bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD] border-[#6938EF]/40'
                        : ''
                    }`}
                    style={activeProfile !== 'realtime_interactive' ? { borderColor: 'var(--border-strong)', color: 'var(--muted)' } : undefined}
                  >
                    Realtime Low-Latency
                  </button>
                  <button
                    onClick={() => switchProfile('high_throughput_audit')}
                    className={`px-2.5 py-2 rounded-xl border text-[11px] font-semibold transition-colors ${
                      activeProfile === 'high_throughput_audit'
                        ? 'bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD] border-[#6938EF]/40'
                        : ''
                    }`}
                    style={activeProfile !== 'high_throughput_audit' ? { borderColor: 'var(--border-strong)', color: 'var(--muted)' } : undefined}
                  >
                    High-Throughput Batch
                  </button>
                </div>
              </div>

              <div>
                <label className="block font-medium mb-1" style={{ color: 'var(--muted)' }}>Target Resource</label>
                <select
                  value={actionTarget}
                  onChange={(e) => setActionTarget(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border text-xs"
                  style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
                >
                  <option value="payments_api">payments_api (Production / Financial)</option>
                  <option value="sales_db">sales_db (Read-Only / Low Risk)</option>
                  <option value="customers_prod">customers_prod (PII / Critical)</option>
                </select>
              </div>

              <div>
                <label className="block font-medium mb-1" style={{ color: 'var(--muted)' }}>Amount (INR)</label>
                <input
                  type="number"
                  value={actionAmount}
                  onChange={(e) => setActionAmount(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border font-mono tabular-nums text-xs"
                  style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
                />
              </div>

              <button
                onClick={runStreamDemo}
                disabled={streaming}
                className="w-full flex items-center justify-center gap-2 py-2.5 rounded-full bg-[#6938EF] hover:bg-[#5728D8] dark:bg-[#7C5CF5] text-white text-xs font-semibold transition-colors disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                <span>{streaming ? 'Streaming Pipeline...' : 'Run Live SSE Trace'}</span>
              </button>
            </div>
          </div>

          {/* Right: 5-Step Horizontal Pipeline Stepper + Token Output */}
          <div
            className="lg:col-span-8 rounded-2xl border p-5 space-y-5"
            style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">5-Stage Governance Pipeline Trace</h3>
              {routeMeta && (
                <span className="px-2.5 py-1 rounded-full text-[11px] font-mono bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD]">
                  {routeMeta.tier} · {routeMeta.provider} · cache={routeMeta.cache}
                </span>
              )}
            </div>

            {/* 5-Step Horizontal Stepper */}
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              {PIPELINE_STEPS.map((step, idx) => {
                const st = stepStates[step.id];
                const isDone = st?.status === 'done';
                const isActive = st?.status === 'active';
                return (
                  <div
                    key={step.id}
                    className={`rounded-xl border p-2.5 text-xs transition-colors ${
                      isDone
                        ? 'border-[#1E7B34]/30 bg-[#E9F7EE] dark:bg-[#10261A]'
                        : isActive
                        ? 'border-[#6938EF]/40 bg-[#F3EFFE] dark:bg-[#7C5CF5]/15'
                        : ''
                    }`}
                    style={!isDone && !isActive ? { backgroundColor: 'var(--surface)', borderColor: 'var(--border)' } : undefined}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-mono opacity-60">0{idx + 1}</span>
                      {st?.ms !== undefined && (
                        <span className="text-[10px] font-mono tabular-nums font-semibold text-[#1E7B34] dark:text-[#4ADE80]">
                          {st.ms}ms
                        </span>
                      )}
                    </div>
                    <div className="font-semibold mt-1 leading-tight">{step.label}</div>
                  </div>
                );
              })}
            </div>

            {/* Streaming Token Output */}
            <div
              className="rounded-xl border p-4 font-mono text-xs min-h-[110px]"
              style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
            >
              <div className="text-[10px] uppercase tracking-wider mb-1.5" style={{ color: 'var(--muted)' }}>
                Advisory LLM Token Stream
              </div>
              {streamTokens ? (
                <p className="leading-relaxed">{streamTokens}</p>
              ) : (
                <p style={{ color: 'var(--muted)' }}>
                  Click &ldquo;Run Live SSE Trace&rdquo; to watch context resolution, policy checks, routing, and token streaming in real time.
                </p>
              )}
            </div>

            {decisionMeta && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 text-xs" style={{ borderColor: 'var(--border)' }}>
                <div className="flex items-center gap-2">
                  <span
                    className={`px-2.5 py-0.5 rounded-full font-bold ${
                      decisionMeta.final_decision === 'ALLOW'
                        ? 'bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]'
                        : decisionMeta.final_decision === 'REVIEW'
                        ? 'bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24]'
                        : 'bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]'
                    }`}
                  >
                    {decisionMeta.final_decision}
                  </span>
                  <span className="font-mono tabular-nums">Score: {decisionMeta.risk_score}</span>
                  <span style={{ color: 'var(--muted)' }}>Source: {decisionMeta.decision_source}</span>
                </div>
                <div className="font-mono text-[11px] tabular-nums" style={{ color: 'var(--muted)' }}>
                  TTFT: {decisionMeta.ttft_ms}ms · Total: {decisionMeta.total_ms}ms · Cost: ${decisionMeta.cost_usd}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUB-TAB 2: Routing, Cache & Resilience */}
      {subTab === 'resilience' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {/* Tier Distribution & Cache Ratios */}
          <div
            className="rounded-2xl border p-5 space-y-4"
            style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
          >
            <h3 className="text-sm font-semibold">Tier 0 / 1 / 2 Routing Distribution</h3>
            <div className="space-y-3 text-xs">
              {['tier_0', 'tier_1', 'tier_2'].map((tier) => {
                const count = tierCounts[tier] || 0;
                const pct = Math.round((count / totalTiers) * 100);
                return (
                  <div key={tier} className="space-y-1">
                    <div className="flex justify-between font-mono tabular-nums">
                      <span>{tier}</span>
                      <span>{count} reqs ({pct}%)</span>
                    </div>
                    <div className="h-2 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--surface)' }}>
                      <div
                        className="h-full rounded-full bg-[#6938EF] dark:bg-[#7C5CF5]"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="pt-3 border-t text-xs flex justify-between" style={{ borderColor: 'var(--border)' }}>
              <span style={{ color: 'var(--muted)' }}>Avg Prefix Cache Ratio</span>
              <span className="font-mono tabular-nums font-semibold">
                {((inf.cache?.avg_prefix_cache_ratio ?? 0) * 100).toFixed(1)}%
              </span>
            </div>
          </div>

          {/* Circuit Breakers & Resilience */}
          <div
            className="rounded-2xl border p-5 space-y-4"
            style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
          >
            <h3 className="text-sm font-semibold">Provider Circuit Breakers</h3>
            {Object.keys(circuits).length === 0 ? (
              <div className="rounded-xl border p-4 text-xs" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--muted)' }}>
                All providers in nominal <span className="font-mono font-semibold text-[#1E7B34] dark:text-[#4ADE80]">CLOSED</span> state. Trigger a live request or demo failover to inspect circuit transitions.
              </div>
            ) : (
              <div className="space-y-2">
                {Object.entries(circuits).map(([prov, state]) => (
                  <div
                    key={prov}
                    className="flex items-center justify-between px-3 py-2 rounded-xl border text-xs"
                    style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
                  >
                    <span className="font-mono font-medium">{prov}</span>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold uppercase ${
                        state === 'closed'
                          ? 'bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]'
                          : state === 'half_open'
                          ? 'bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24]'
                          : 'bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]'
                      }`}
                    >
                      {state}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUB-TAB 3: Cost Ops & Async Jobs */}
      {subTab === 'cost_jobs' && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            {/* Left: GPU vs API Break-Even Estimator */}
            <div
              className="rounded-2xl border p-5 space-y-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold">GPU vs. API Break-Even Estimator</h3>
                <button
                  onClick={runCostCompare}
                  className="px-3.5 py-1.5 rounded-full bg-[#6938EF] hover:bg-[#5728D8] dark:bg-[#7C5CF5] text-white text-xs font-semibold"
                >
                  Calculate TCO
                </button>
              </div>

              <div className="space-y-3 text-xs">
                <label className="block space-y-1">
                  <div className="flex justify-between">
                    <span style={{ color: 'var(--muted)' }}>Monthly Requests</span>
                    <span className="font-mono tabular-nums font-semibold">{simInput.monthly_requests.toLocaleString()}</span>
                  </div>
                  <input
                    type="range"
                    min="50000"
                    max="5000000"
                    step="50000"
                    value={simInput.monthly_requests}
                    onChange={(e) => setSimInput({ ...simInput, monthly_requests: Number(e.target.value) })}
                    className="w-full accent-[#6938EF]"
                  />
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between">
                    <span style={{ color: 'var(--muted)' }}>GPU Idle Time (%)</span>
                    <span className="font-mono tabular-nums font-semibold">{Math.round(simInput.gpu_idle_pct * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0"
                    max="0.8"
                    step="0.05"
                    value={simInput.gpu_idle_pct}
                    onChange={(e) => setSimInput({ ...simInput, gpu_idle_pct: Number(e.target.value) })}
                    className="w-full accent-[#6938EF]"
                  />
                </label>

                <label className="block space-y-1">
                  <div className="flex justify-between">
                    <span style={{ color: 'var(--muted)' }}>Monthly Ops Overhead ($)</span>
                    <span className="font-mono tabular-nums font-semibold">${simInput.monthly_ops_overhead_usd}</span>
                  </div>
                  <input
                    type="range"
                    min="0"
                    max="2500"
                    step="100"
                    value={simInput.monthly_ops_overhead_usd}
                    onChange={(e) => setSimInput({ ...simInput, monthly_ops_overhead_usd: Number(e.target.value) })}
                    className="w-full accent-[#6938EF]"
                  />
                </label>
              </div>

              {simResult && (
                <div className="rounded-xl border p-3.5 space-y-2 text-xs" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
                  <div className="flex items-center justify-between">
                    <span style={{ color: 'var(--muted)' }}>Recommendation</span>
                    <span className="px-2.5 py-0.5 rounded-full font-semibold bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD]">
                      {simResult.recommendation}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 pt-1 font-mono tabular-nums">
                    <div>
                      <div className="text-[10px]" style={{ color: 'var(--muted)' }}>Baseline API</div>
                      <div className="text-[#C4001A] dark:text-[#FF6B6B] font-semibold">${simResult.baseline_api_monthly_usd}</div>
                    </div>
                    <div>
                      <div className="text-[10px]" style={{ color: 'var(--muted)' }}>Optimized API</div>
                      <div className="text-[#1E7B34] dark:text-[#4ADE80] font-semibold">${simResult.optimized_api_monthly_usd}</div>
                    </div>
                    <div>
                      <div className="text-[10px]" style={{ color: 'var(--muted)' }}>GPU TCO</div>
                      <div className="font-semibold">${simResult.self_hosted_gpu_monthly_tco_usd}</div>
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Right: Background Jobs & Batch Audit Queue */}
            <div
              className="rounded-2xl border p-5 space-y-4"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">Async &amp; Batch Audit Queue</h3>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    onClick={() => triggerJob('policy-replay', 'Policy Replay')}
                    className="px-2.5 py-1 rounded-full border text-[11px] font-medium hover:bg-black/5 dark:hover:bg-white/5"
                    style={{ borderColor: 'var(--border-strong)' }}
                  >
                    Policy Replay
                  </button>
                  <button
                    onClick={() => triggerJob('redteam-suite', 'Red-Team Sweep')}
                    className="px-2.5 py-1 rounded-full border text-[11px] font-medium hover:bg-black/5 dark:hover:bg-white/5"
                    style={{ borderColor: 'var(--border-strong)' }}
                  >
                    Red-Team
                  </button>
                  <button
                    onClick={() => triggerJob('batch-audit', 'JSONL Batch Audit')}
                    className="px-2.5 py-1 rounded-full bg-[#6938EF]/15 dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD] text-[11px] font-semibold"
                  >
                    JSONL Batch
                  </button>
                </div>
              </div>

              <div className="space-y-2 max-h-64 overflow-y-auto">
                {jobs.length === 0 ? (
                  <div className="rounded-xl border p-5 text-center text-xs" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--muted)' }}>
                    No async jobs queued yet. Trigger a Policy Replay, Red-Team Sweep, or JSONL Batch Audit above.
                  </div>
                ) : (
                  jobs.map((j) => (
                    <div
                      key={j.job_id}
                      className="rounded-xl border p-2.5 text-xs space-y-1.5"
                      style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
                    >
                      <div className="flex items-center justify-between">
                        <div>
                          <span className="font-mono font-semibold">{j.job_id}</span>
                          <span className="ml-2" style={{ color: 'var(--muted)' }}>{j.job_type}</span>
                        </div>
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]">
                          {j.status} · {j.progress_pct}%
                        </span>
                      </div>
                      <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--border)' }}>
                        <div
                          className="h-full rounded-full bg-[#6938EF] dark:bg-[#7C5CF5]"
                          style={{ width: `${j.progress_pct}%` }}
                        />
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>

          {/* Collapsible Self-Hosted vLLM Telemetry Accordion */}
          <div
            className="rounded-2xl border overflow-hidden"
            style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
          >
            <button
              onClick={() => setVllmOpen((o) => !o)}
              className="w-full px-5 py-3.5 flex items-center justify-between text-xs font-semibold hover:bg-black/5 dark:hover:bg-white/5"
            >
              <span className="flex items-center gap-2">
                <Server className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
                Self-Hosted vLLM Telemetry (Optional)
              </span>
              {vllmOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
            </button>
            {vllmOpen && (
              <div className="px-5 pb-4 pt-2 border-t grid grid-cols-2 md:grid-cols-4 gap-3 text-xs font-mono tabular-nums" style={{ borderColor: 'var(--border)' }}>
                <div>
                  <div className="text-[10px]" style={{ color: 'var(--muted)' }}>Mode</div>
                  <div>{vllm.mode || 'mock_simulator'}</div>
                </div>
                <div>
                  <div className="text-[10px]" style={{ color: 'var(--muted)' }}>PagedAttention KV Usage</div>
                  <div>{((vllm.paged_attention?.gpu_cache_usage_perc ?? 0) * 100).toFixed(0)}% (block=16)</div>
                </div>
                <div>
                  <div className="text-[10px]" style={{ color: 'var(--muted)' }}>Continuous Batching</div>
                  <div>Run: {vllm.continuous_batching?.num_requests_running ?? 0} | Wait: {vllm.continuous_batching?.num_requests_waiting ?? 0}</div>
                </div>
                <div>
                  <div className="text-[10px]" style={{ color: 'var(--muted)' }}>Speculative Speedup</div>
                  <div>{vllm.latency?.speculative_speedup_x ?? 1.0}x</div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
