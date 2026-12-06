import React from 'react';
import { Clock, CheckCircle, XCircle } from 'lucide-react';

export default function ApprovalQueue({
  approvals = [],
  approverInput,
  setApproverInput,
  onSetToken,
  onApprove,
  onReject,
  rejectingId,
  setRejectingId,
  rejectReason,
  setRejectReason,
}) {
  const pendingCount = approvals.filter((a) => a.status === 'PENDING').length;

  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3"
        style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
      >
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Clock className="w-4 h-4 text-[#8A4B00] dark:text-[#FBBF24]" />
          <span>Human-in-the-Loop Approval Queue ({pendingCount} Pending)</span>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <input
            type="password"
            value={approverInput}
            onChange={(e) => setApproverInput(e.target.value)}
            placeholder="Approver Bearer Token"
            className="px-3 py-1.5 rounded-xl border text-xs"
            style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
          />
          <button
            onClick={onSetToken}
            className="px-3 py-1.5 rounded-full bg-[#6938EF] text-white font-semibold"
          >
            Set Token
          </button>
        </div>
      </div>

      {approvals.length === 0 ? (
        <div
          className="rounded-2xl border p-10 text-center text-xs"
          style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', color: 'var(--muted)' }}
        >
          Approval queue is empty. High-risk actions in the REVIEW band appear here.
        </div>
      ) : (
        <div className="space-y-2.5">
          {approvals.map((a) => (
            <div
              key={a.id}
              className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 text-xs"
              style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
            >
              <div>
                <div className="font-mono font-semibold">{a.id} · {a.status}</div>
                <div className="mt-1" style={{ color: 'var(--muted)' }}>
                  Agent: {a.agent_id} · Risk Score: {a.risk_score}
                </div>
              </div>
              {a.status === 'PENDING' && (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => onApprove(a.id)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#1E7B34] text-white font-semibold"
                  >
                    <CheckCircle className="w-3.5 h-3.5" /> Approve
                  </button>
                  {rejectingId === a.id ? (
                    <div className="flex items-center gap-1.5">
                      <input
                        type="text"
                        value={rejectReason}
                        onChange={(e) => setRejectReason(e.target.value)}
                        placeholder="Reason"
                        className="px-2.5 py-1 rounded-lg border text-xs"
                        style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)' }}
                      />
                      <button
                        onClick={() => onReject(a.id)}
                        className="px-3 py-1.5 rounded-full bg-[#C4001A] text-white font-semibold"
                      >
                        Confirm
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setRejectingId(a.id)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B] font-semibold"
                    >
                      <XCircle className="w-3.5 h-3.5" /> Reject
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

