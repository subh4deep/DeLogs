import { TerminalSquare } from 'lucide-react';

interface BrandMarkProps {
  compact?: boolean;
}

export function BrandMark({ compact = false }: BrandMarkProps) {
  return (
    <div className="flex items-center gap-3">
      <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-sky-500/30 bg-sky-500/10 text-sky-400">
        <TerminalSquare className="h-5 w-5" aria-hidden="true" />
      </div>
      <div className="flex flex-col">
        <span className="text-base font-semibold tracking-tight text-slate-50">
          DeLogs
        </span>
        {!compact && (
          <span className="text-xs text-slate-400">
            AI Production Incident Investigator
          </span>
        )}
      </div>
    </div>
  );
}
