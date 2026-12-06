import React from 'react';
import { FileText, AlertOctagon, RefreshCw } from 'lucide-react';

export default function AuditTrail({
  auditEvents = [],
  auditVerify = {},
  tampering = false,
  resetting = false,
  onTriggerTamper,
  onTriggerReset,
}) {
  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 text-xs"
        style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
      >
        <div className="flex items-center gap-2">
          <FileText className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
          <span className="font-semibold text-sm">HMAC-SHA256 Audit Chain</span>
          <span className="font-mono" style={{ color: 'var(--muted)' }}>
            ({auditVerify.records_checked || 0} records)
          </span>
        </div>
        <div className="flex gap-2">
          <button
            onClick={onTriggerTamper}
            disabled={tampering}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24] font-semibold"
          >
            <AlertOctagon className="w-3.5 h-3.5" /> Simulate Tamper
          </button>
          <button
            onClick={onTriggerReset}
            disabled={resetting}
            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full border font-semibold"
            style={{ borderColor: 'var(--border-strong)' }}
          >
            <RefreshCw className="w-3.5 h-3.5" /> Reset Demo
          </button>
        </div>
      </div>

      <div className="rounded-2xl border overflow-hidden" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead style={{ backgroundColor: 'var(--surface)', color: 'var(--muted)' }}>
              <tr>
                <th className="px-4 py-2.5 font-semibold">Event</th>
                <th className="px-4 py-2.5 font-semibold">Decision ID</th>
                <th className="px-4 py-2.5 font-semibold">HMAC Hash</th>
                <th className="px-4 py-2.5 font-semibold">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y" style={{ borderColor: 'var(--border)' }}>
              {auditEvents.map((ev, i) => (
                <tr key={ev.id || i}>
                  <td className="px-4 py-2.5 font-mono font-medium">{ev.event_type}</td>
                  <td className="px-4 py-2.5 font-mono">{ev.decision_id || '—'}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] truncate max-w-[200px]" style={{ color: 'var(--muted)' }}>
                    {ev.entry_hash || ev.hmac_sig || '—'}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-[11px]" style={{ color: 'var(--muted)' }}>
                    {ev.timestamp}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

