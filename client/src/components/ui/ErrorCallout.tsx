import type { ReactNode } from 'react';
import { AlertCircle, AlertTriangle, RefreshCw } from 'lucide-react';
import { Button } from './Button';

type CalloutTone = 'error' | 'warning';

interface ErrorCalloutProps {
  title: string;
  detail?: string;
  tone?: CalloutTone;
  onRetry?: () => void;
  retryLabel?: string;
  retrying?: boolean;
  actions?: ReactNode;
  className?: string;
}

const toneClasses: Record<CalloutTone, { box: string; icon: string; title: string }> = {
  error: {
    box: 'border-critical/30 bg-critical-wash',
    icon: 'text-critical',
    title: 'text-text-primary',
  },
  warning: {
    box: 'border-medium/30 bg-medium-wash',
    icon: 'text-medium',
    title: 'text-text-primary',
  },
};

export function ErrorCallout({
  title,
  detail,
  tone = 'error',
  onRetry,
  retryLabel = 'Retry',
  retrying = false,
  actions,
  className = '',
}: ErrorCalloutProps) {
  const styles = toneClasses[tone];
  const Icon = tone === 'warning' ? AlertTriangle : AlertCircle;

  return (
    <div
      role="alert"
      className={`flex flex-col gap-3 rounded-lg border p-3.5 sm:flex-row sm:items-start sm:justify-between ${styles.box} ${className}`}
    >
      <div className="flex min-w-0 items-start gap-2.5">
        <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${styles.icon}`} aria-hidden="true" />
        <div className="min-w-0 space-y-0.5">
          <p className={`text-[13px] font-medium leading-5 ${styles.title}`}>{title}</p>
          {detail && (
            <p className="break-words text-xs leading-4 text-text-secondary">{detail}</p>
          )}
        </div>
      </div>

      {(onRetry || actions) && (
        <div className="flex shrink-0 items-center gap-2 pl-6 sm:pl-0">
          {actions}
          {onRetry && (
            <Button
              size="sm"
              variant="secondary"
              onClick={onRetry}
              loading={retrying}
              leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
            >
              {retryLabel}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
