import type { IncidentSeverity, IncidentStatus } from '../types/enums';
import { Badge, type BadgeVariant } from './ui/Badge';

const severityVariantMap: Record<IncidentSeverity, BadgeVariant> = {
  CRITICAL: 'critical',
  HIGH: 'high',
  MEDIUM: 'medium',
  LOW: 'low',
};

const statusVariantMap: Record<IncidentStatus, BadgeVariant> = {
  OPEN: 'critical',
  INVESTIGATING: 'low',
  RESOLVED: 'neutral',
};

export const severityBarClass: Record<IncidentSeverity, string> = {
  CRITICAL: 'bg-critical',
  HIGH: 'bg-high',
  MEDIUM: 'bg-medium',
  LOW: 'bg-low',
};

export function SeverityBadge({ severity }: { severity: IncidentSeverity }) {
  return (
    <Badge variant={severityVariantMap[severity]} dot>
      {severity}
    </Badge>
  );
}

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <Badge variant={statusVariantMap[status]}>
      {status}
    </Badge>
  );
}

export function shortId(value: string, lead = 8): string {
  return value.length <= lead ? value : value.slice(0, lead);
}

export function formatUtcTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toISOString().replace('T', ' ').slice(0, 19) + 'Z';
}

export function formatRelativeTime(iso: string): string {
  const timestamp = new Date(iso).getTime();
  if (Number.isNaN(timestamp)) return iso;
  const diffSeconds = Math.round((Date.now() - timestamp) / 1000);
  if (diffSeconds < 0) return 'just now';
  if (diffSeconds < 60) return `${diffSeconds}s ago`;
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 30) return `${diffDays}d ago`;
  return new Date(timestamp).toISOString().slice(0, 10);
}
