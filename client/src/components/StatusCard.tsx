import type { ReactNode } from 'react';

type StatusTone = 'ok' | 'warning' | 'error' | 'neutral';

interface StatusCardProps {
  icon: ReactNode;
  label: string;
  value: string;
  detail: string;
  tone?: StatusTone;
}

const toneStyles: Record<StatusTone, string> = {
  ok: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  warning: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
  error: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
  neutral: 'border-slate-700 bg-slate-800/70 text-slate-300',
};

export function StatusCard({
  icon,
  label,
  value,
  detail,
  tone = 'neutral',
}: StatusCardProps) {
  return (
    <div className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex items-center justify-between gap-3">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        <span className="text-slate-400" aria-hidden="true">
          {icon}
        </span>
      </div>
      <div className="space-y-2">
        <span
          className={`inline-flex items-center rounded-md border px-2.5 py-1 text-xs font-medium ${toneStyles[tone]}`}
        >
          {value}
        </span>
        <p className="text-sm text-slate-400">{detail}</p>
      </div>
    </div>
  );
}
