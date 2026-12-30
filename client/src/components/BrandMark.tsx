import { TerminalSquare } from 'lucide-react';

interface BrandMarkProps {
  compact?: boolean;
}

export function BrandMark({ compact = false }: BrandMarkProps) {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-accent/30 bg-accent-wash text-accent">
        <TerminalSquare className="h-4 w-4" aria-hidden="true" />
      </div>
      {!compact && (
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm font-semibold leading-4 tracking-[-0.02em] text-text-primary">
            DeLogs
          </span>
          <span className="truncate text-[10px] leading-3 text-text-muted">
            From incident to insight.
          </span>
        </div>
      )}
    </div>
  );
}
