import React from 'react';
import { ShieldAlert, Database, Lock, Power } from 'lucide-react';

export default function PolicyManager({
  agents = {},
  resources = {},
  policyVersion = '',
  onToggleAgentStatus,
}) {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 text-xs">
      <div className="rounded-2xl border p-5 space-y-3" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" /> Registered Agents
          </h3>
          <span className="font-mono text-[11px]" style={{ color: 'var(--muted)' }}>
            Policy: {policyVersion ? policyVersion.slice(0, 12) : '—'}
          </span>
        </div>
        <div className="space-y-2">
          {Object.entries(agents).map(([aid, info]) => (
            <div key={aid} className="flex items-center justify-between p-3 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
              <div>
                <div className="font-mono font-semibold">{aid}</div>
                <div style={{ color: 'var(--muted)' }}>{info.department} · {info.status}</div>
              </div>
              <button
                onClick={() => onToggleAgentStatus(aid, info.status)}
                className={`inline-flex items-center gap-1 px-3 py-1 rounded-full font-semibold ${
                  info.status === 'ACTIVE'
                    ? 'bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]'
                    : 'bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]'
                }`}
              >
                <Power className="w-3 h-3" /> {info.status === 'ACTIVE' ? 'Kill' : 'Activate'}
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-2xl border p-5 space-y-3" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
        <h3 className="text-sm font-semibold flex items-center gap-2">
          <Database className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" /> Protected Resources
        </h3>
        <div className="space-y-2">
          {Object.entries(resources).map(([rid, info]) => (
            <div key={rid} className="flex items-center justify-between p-3 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
              <div>
                <div className="font-mono font-semibold">{rid}</div>
                <div style={{ color: 'var(--muted)' }}>{info.environment} · {info.data_class}</div>
              </div>
              <Lock className="w-3.5 h-3.5" style={{ color: 'var(--muted)' }} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

