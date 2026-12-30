import type { ReactNode } from 'react';

export type BadgeVariant =
  | 'neutral'
  | 'accent'
  | 'critical'
  | 'high'
  | 'medium'
  | 'low'
  | 'success';

interface BadgeProps {
  children: ReactNode;
  variant?: BadgeVariant;
  dot?: boolean;
  mono?: boolean;
  className?: string;
}

const variantClasses: Record<BadgeVariant, string> = {
  neutral: 'border-border-default bg-bg-elevated text-text-secondary',
  accent: 'border-accent/30 bg-accent-wash text-accent',
  critical: 'border-critical/30 bg-critical-wash text-critical',
  high: 'border-high/30 bg-high-wash text-high',
  medium: 'border-medium/30 bg-medium-wash text-medium',
  low: 'border-low/30 bg-low-wash text-low',
  success: 'border-success/30 bg-success-wash text-success',
};

const dotClasses: Record<BadgeVariant, string> = {
  neutral: 'bg-text-muted',
  accent: 'bg-accent',
  critical: 'bg-critical',
  high: 'bg-high',
  medium: 'bg-medium',
  low: 'bg-low',
  success: 'bg-success',
};

export function Badge({
  children,
  variant = 'neutral',
  dot = false,
  mono = false,
  className = '',
}: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4 tracking-[0.02em] ${variantClasses[variant]} ${mono ? 'font-mono' : ''} ${className}`}
    >
      {dot && (
        <span
          className={`h-1.5 w-1.5 shrink-0 rounded-full ${dotClasses[variant]}`}
          aria-hidden="true"
        />
      )}
      {children}
    </span>
  );
}
