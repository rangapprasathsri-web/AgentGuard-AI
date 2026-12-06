import React from 'react';
import { Server, ChevronDown, ChevronRight } from 'lucide-react';

export default function CostMetrics({
  simInput,
  setSimInput,
  simResult,
  onRunCostCompare,
  jobs = [],
  onTriggerJob,
  vllm = {},
  vllmOpen,
  setVllmOpen,
}) {
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div
          className="rounded-2xl border p-5 space-y-4"
          style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">GPU vs. API Break-Even Estimator</h3>
            <button
              onClick={onRunCostCompare}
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

        <div
          className="rounded-2xl border p-5 space-y-4"
          style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', boxShadow: 'var(--shadow-card)' }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">Async &amp; Batch Audit Queue</h3>
            <div className="flex flex-wrap gap-1.5">
              <button
                onClick={() => onTriggerJob('policy-replay', 'Policy Replay')}
                className="px-2.5 py-1 rounded-full border text-[11px] font-medium hover:bg-black/5 dark:hover:bg-white/5"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                Policy Replay
              </button>
              <button
                onClick={() => onTriggerJob('redteam-suite', 'Red-Team Sweep')}
                className="px-2.5 py-1 rounded-full border text-[11px] font-medium hover:bg-black/5 dark:hover:bg-white/5"
                style={{ borderColor: 'var(--border-strong)' }}
              >
                Red-Team
              </button>
              <button
                onClick={() => onTriggerJob('batch-audit', 'JSONL Batch Audit')}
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
  );
}

