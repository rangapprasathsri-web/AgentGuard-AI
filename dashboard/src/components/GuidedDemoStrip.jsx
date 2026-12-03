import React from 'react';
import { Sparkles, Activity, ShieldAlert, Zap, Repeat, X } from 'lucide-react';

export default function GuidedDemoStrip({ onDismiss, onRunDemo, runningDemo }) {
  const demos = [
    {
      id: 'stream',
      label: '1. Live Streamed Governance',
      desc: 'Stream live authorization TTFT & tokens',
      icon: Activity,
    },
    {
      id: 'failover',
      label: '2. Provider Outage Failover',
      desc: 'Fallback chain -> safe REVIEW',
      icon: ShieldAlert,
    },
    {
      id: 'cache',
      label: '3. Semantic & Prefix Cache Hit',
      desc: '0ms incremental cache savings',
      icon: Zap,
    },
    {
      id: 'loop',
      label: '4. Runaway Agent Loop Block',
      desc: '4x rapid calls halted by budget',
      icon: Repeat,
    },
  ];

  return (
    <div
      className="rounded-2xl border p-4 mb-5"
      style={{
        backgroundColor: 'var(--card)',
        borderColor: 'var(--border)',
        boxShadow: 'var(--shadow-card)',
      }}
    >
      <div className="flex items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2 text-xs font-semibold">
          <span className="inline-flex items-center justify-center w-6 h-6 rounded-lg bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD]">
            <Sparkles className="w-3.5 h-3.5" />
          </span>
          <span>Guided Demo Walkthrough</span>
          <span className="text-[11px] font-normal hidden sm:inline" style={{ color: 'var(--muted)' }}>
            One-click end-to-end demonstrations against the Guard Control Plane
          </span>
        </div>
        <button
          onClick={onDismiss}
          aria-label="Dismiss guided demo walkthrough"
          className="p-1 rounded-lg hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          style={{ color: 'var(--muted)' }}
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5">
        {demos.map((d) => {
          const Icon = d.icon;
          const isRunning = runningDemo === d.id;
          return (
            <button
              key={d.id}
              onClick={() => onRunDemo(d.id)}
              disabled={Boolean(runningDemo)}
              className="text-left rounded-xl border p-3 transition-all hover:-translate-y-0.5 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
              style={{
                backgroundColor: 'var(--surface)',
                borderColor: 'var(--border)',
              }}
            >
              <div className="flex items-center gap-2 text-xs font-semibold">
                <Icon className="w-3.5 h-3.5 text-[#6938EF] dark:text-[#7C5CF5] shrink-0" />
                <span className="truncate">{isRunning ? 'Running...' : d.label}</span>
              </div>
              <div className="text-[11px] mt-1 truncate" style={{ color: 'var(--muted)' }}>
                {d.desc}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

