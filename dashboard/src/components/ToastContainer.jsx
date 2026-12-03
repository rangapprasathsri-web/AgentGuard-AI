import React from 'react';
import { CheckCircle2, AlertTriangle, XCircle, Info, X } from 'lucide-react';

const ICONS = {
  success: { icon: CheckCircle2, color: 'text-[#1E7B34] dark:text-[#4ADE80]', bg: 'bg-[#E9F7EE] dark:bg-[#10261A] border-[#1E7B34]/20 dark:border-[#4ADE80]/30' },
  warning: { icon: AlertTriangle, color: 'text-[#8A4B00] dark:text-[#FBBF24]', bg: 'bg-[#FFF6E8] dark:bg-[#2B2110] border-[#8A4B00]/20 dark:border-[#FBBF24]/30' },
  error: { icon: XCircle, color: 'text-[#C4001A] dark:text-[#FF6B6B]', bg: 'bg-[#FFECEE] dark:bg-[#2E1416] border-[#C4001A]/20 dark:border-[#FF6B6B]/30' },
  info: { icon: Info, color: 'text-[#6938EF] dark:text-[#7C5CF5]', bg: 'bg-[#F3EFFE] dark:bg-[#6938EF]/15 border-[#6938EF]/20 dark:border-[#7C5CF5]/30' },
};

export default function ToastContainer({ toasts, onDismiss }) {
  if (!toasts || toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="fixed bottom-4 right-4 z-[100] flex flex-col gap-2 max-w-sm w-full pointer-events-none"
    >
      {toasts.map((t) => {
        const style = ICONS[t.type] || ICONS.info;
        const Icon = style.icon;
        return (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-start gap-2.5 px-3.5 py-3 rounded-xl border shadow-lg backdrop-blur-md text-xs transition-all ${style.bg}`}
            style={{ color: 'var(--ink)' }}
          >
            <Icon className={`w-4 h-4 shrink-0 mt-0.5 ${style.color}`} />
            <div className="flex-1 min-w-0">
              {t.title && <div className="font-semibold leading-tight">{t.title}</div>}
              {t.message && <div className="opacity-85 mt-0.5 leading-snug">{t.message}</div>}
            </div>
            <button
              onClick={() => onDismiss(t.id)}
              aria-label="Dismiss notification"
              className="p-0.5 rounded hover:bg-black/10 dark:hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
            >
              <X className="w-3.5 h-3.5 opacity-60" />
            </button>
          </div>
        );
      })}
    </div>
  );
}

