import type { ReactNode } from 'react';

type PanelSurface = 'surface' | 'elevated' | 'inset';

interface PanelProps {
  children: ReactNode;
  surface?: PanelSurface;
  className?: string;
}

const surfaceClasses: Record<PanelSurface, string> = {
  surface: 'bg-bg-surface border-border-subtle',
  elevated: 'bg-bg-elevated border-border-default',
  inset: 'bg-bg-inset border-border-subtle',
};

export function Panel({ children, surface = 'surface', className = '' }: PanelProps) {
  return (
    <div className={`rounded-lg border ${surfaceClasses[surface]} ${className}`}>
      {children}
    </div>
  );
}

interface PanelHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function PanelHeader({
  title,
  description,
  actions,
  className = '',
}: PanelHeaderProps) {
  return (
    <div
      className={`flex flex-wrap items-start justify-between gap-3 border-b border-border-subtle px-4 py-3 sm:px-5 ${className}`}
    >
      <div className="min-w-0 space-y-0.5">
        <h2 className="text-[13px] font-semibold leading-5 text-text-primary">
          {title}
        </h2>
        {description && (
          <p className="text-xs leading-4 text-text-secondary">{description}</p>
        )}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

interface PanelBodyProps {
  children: ReactNode;
  className?: string;
}

export function PanelBody({ children, className = '' }: PanelBodyProps) {
  return <div className={`p-4 sm:p-5 ${className}`}>{children}</div>;
}
