import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  CheckCircle2,
  Database,
  Flame,
  Inbox,
  RefreshCw,
  Server,
} from 'lucide-react';
import { useHealth } from '../app/healthContext';
import { useProject } from '../app/projectContext';
import {
  formatRelativeTime,
  formatUtcTimestamp,
  IncidentStatusBadge,
  severityBarClass,
  SeverityBadge,
  shortId,
} from '../components/IncidentBadges';
import { Badge, type BadgeVariant } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { ErrorCallout } from '../components/ui/ErrorCallout';
import { Panel, PanelBody, PanelHeader } from '../components/ui/Panel';
import { API_BASE_URL, ApiError } from '../services/apiClient';
import { listIncidents } from '../services/incidentService';
import type { Incident } from '../types/incident';

interface OverviewMetrics {
  total: number;
  open: number;
  investigating: number;
  resolved: number;
  critical: number;
  recent: Incident[];
}

function formatIncidentError(err: unknown): { title: string; detail: string } {
  if (err instanceof ApiError) {
    if (err.status === 404) {
      return {
        title: 'Project not found',
        detail: err.detail || 'The configured project UUID does not exist in PostgreSQL.',
      };
    }
    if (err.status === 0) {
      return { title: 'Backend API unreachable', detail: err.detail };
    }
    return {
      title: `Unable to load incident summary (HTTP ${err.status})`,
      detail: err.detail,
    };
  }
  return {
    title: 'Unable to load incident summary',
    detail: err instanceof Error ? err.message : 'An unexpected error occurred.',
  };
}

export function DashboardPage() {
  const { connection, health, errorMessage, refresh: refreshHealth } = useHealth();
  const { projectId } = useProject();

  const [metrics, setMetrics] = useState<OverviewMetrics | null>(null);
  const [loadingMetrics, setLoadingMetrics] = useState<boolean>(false);
  const [metricsError, setMetricsError] = useState<{ title: string; detail: string } | null>(
    null,
  );

  const loadMetrics = useCallback(
    async (signal?: AbortSignal) => {
      if (!projectId) return;
      setLoadingMetrics(true);
      setMetricsError(null);

      try {
        // Every count uses the server-side SQL COUNT returned in response.total
        // rather than counting items from a single page.
        const [allRes, openRes, investigatingRes, resolvedRes, criticalRes] =
          await Promise.all([
            listIncidents(projectId, { limit: 6, offset: 0 }, { signal }),
            listIncidents(projectId, { status: 'OPEN', limit: 1, offset: 0 }, { signal }),
            listIncidents(
              projectId,
              { status: 'INVESTIGATING', limit: 1, offset: 0 },
              { signal },
            ),
            listIncidents(
              projectId,
              { status: 'RESOLVED', limit: 1, offset: 0 },
              { signal },
            ),
            listIncidents(
              projectId,
              { severity: 'CRITICAL', limit: 1, offset: 0 },
              { signal },
            ),
          ]);

        setMetrics({
          total: allRes.total,
          open: openRes.total,
          investigating: investigatingRes.total,
          resolved: resolvedRes.total,
          critical: criticalRes.total,
          recent: allRes.items,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return;
        }
        setMetrics(null);
        setMetricsError(formatIncidentError(err));
      } finally {
        if (!signal?.aborted) {
          setLoadingMetrics(false);
        }
      }
    },
    [projectId],
  );

  useEffect(() => {
    if (!projectId) {
      setMetrics(null);
      setMetricsError(null);
      setLoadingMetrics(false);
      return;
    }
    const controller = new AbortController();
    void loadMetrics(controller.signal);
    return () => controller.abort();
  }, [loadMetrics, projectId]);

  const handleRefreshAll = async () => {
    await Promise.all([refreshHealth(), projectId ? loadMetrics() : Promise.resolve()]);
  };

  const apiBadge: { label: string; variant: BadgeVariant; detail: string } =
    connection === 'checking'
      ? { label: 'Checking…', variant: 'neutral', detail: `Requesting ${API_BASE_URL}/health` }
      : connection === 'connected' && health
        ? {
            label: 'Reachable',
            variant: 'success',
            detail: `${health.service} · v${health.version} (${health.environment})`,
          }
        : {
            label: 'Unreachable',
            variant: 'critical',
            detail: errorMessage ?? `Could not reach ${API_BASE_URL}/health`,
          };

  const dbBadge: { label: string; variant: BadgeVariant; detail: string } =
    connection === 'checking'
      ? { label: 'Checking…', variant: 'neutral', detail: 'Waiting for backend response.' }
      : connection === 'error'
        ? { label: 'Unknown', variant: 'neutral', detail: 'Reachable backend API required.' }
        : health?.database === 'connected'
          ? { label: 'Connected', variant: 'success', detail: 'PostgreSQL active.' }
          : health?.database === 'unavailable'
            ? {
                label: 'Unavailable',
                variant: 'medium',
                detail: 'DATABASE_URL set, but PostgreSQL is unreachable.',
              }
            : {
                label: 'Unconfigured',
                variant: 'medium',
                detail: 'Configure DATABASE_URL in server/.env.',
              };

  const totalForBar = metrics?.total ?? 0;
  const pct = (value: number) => (totalForBar > 0 ? (value / totalForBar) * 100 : 0);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
            Overview
          </h1>
          <p className="text-[13px] text-text-secondary">
            From incident to insight. Live incident summary and backend connectivity.
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          loading={connection === 'checking' || loadingMetrics}
          onClick={() => void handleRefreshAll()}
          leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
        >
          Refresh
        </Button>
      </div>

      {/* Live System Connectivity Strip */}
      <div className="grid gap-3 md:grid-cols-2">
        <Panel>
          <PanelBody className="flex items-center justify-between gap-3 py-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <Server className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
              <div className="min-w-0">
                <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                  Backend API
                </p>
                <p className="truncate text-xs text-text-secondary">{apiBadge.detail}</p>
              </div>
            </div>
            <Badge variant={apiBadge.variant} dot>
              {apiBadge.label}
            </Badge>
          </PanelBody>
        </Panel>

        <Panel>
          <PanelBody className="flex items-center justify-between gap-3 py-3">
            <div className="flex min-w-0 items-center gap-2.5">
              <Database className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
              <div className="min-w-0">
                <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                  PostgreSQL
                </p>
                <p className="truncate text-xs text-text-secondary">{dbBadge.detail}</p>
              </div>
            </div>
            <Badge variant={dbBadge.variant} dot>
              {dbBadge.label}
            </Badge>
          </PanelBody>
        </Panel>
      </div>

      {connection === 'error' && (
        <ErrorCallout
          title="Unable to reach backend API"
          detail={errorMessage ?? `Could not reach ${API_BASE_URL}/health.`}
          onRetry={() => void handleRefreshAll()}
        />
      )}

      {!projectId ? (
        <Panel>
          <PanelBody className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
            <div className="space-y-1">
              <h2 className="text-[13px] font-semibold text-text-primary">
                No active project configured
              </h2>
              <p className="text-xs text-text-secondary">
                Configure a valid project UUID in Settings to view real incident totals and recent
                activity. No incident API requests have been sent.
              </p>
            </div>
            <Link to="/settings">
              <Button
                size="sm"
                variant="primary"
                leftIcon={<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                Configure project
              </Button>
            </Link>
          </PanelBody>
        </Panel>
      ) : (
        <>
          {metricsError && (
            <ErrorCallout
              title={metricsError.title}
              detail={metricsError.detail}
              onRetry={() => void loadMetrics()}
              retrying={loadingMetrics}
            />
          )}

          {/* Exact Server-Side KPI Strip */}
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Panel>
              <PanelBody className="space-y-2 p-4">
                <div className="flex items-center justify-between gap-2 text-text-muted">
                  <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                    Total incidents
                  </span>
                  <Activity className="h-3.5 w-3.5" aria-hidden="true" />
                </div>
                {loadingMetrics && !metrics ? (
                  <div className="h-7 w-12 animate-pulse rounded bg-bg-elevated" />
                ) : (
                  <p className="font-mono text-2xl font-semibold leading-8 tabular-nums text-text-primary">
                    {metrics ? metrics.total : '—'}
                  </p>
                )}
              </PanelBody>
            </Panel>

            <Panel>
              <PanelBody className="space-y-2 p-4">
                <div className="flex items-center justify-between gap-2 text-text-muted">
                  <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                    Open
                  </span>
                  <AlertOctagon className="h-3.5 w-3.5 text-critical" aria-hidden="true" />
                </div>
                {loadingMetrics && !metrics ? (
                  <div className="h-7 w-12 animate-pulse rounded bg-bg-elevated" />
                ) : (
                  <p className="font-mono text-2xl font-semibold leading-8 tabular-nums text-text-primary">
                    {metrics ? metrics.open : '—'}
                  </p>
                )}
              </PanelBody>
            </Panel>

            <Panel>
              <PanelBody className="space-y-2 p-4">
                <div className="flex items-center justify-between gap-2 text-text-muted">
                  <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                    Critical
                  </span>
                  <Flame className="h-3.5 w-3.5 text-critical" aria-hidden="true" />
                </div>
                {loadingMetrics && !metrics ? (
                  <div className="h-7 w-12 animate-pulse rounded bg-bg-elevated" />
                ) : (
                  <p className="font-mono text-2xl font-semibold leading-8 tabular-nums text-critical">
                    {metrics ? metrics.critical : '—'}
                  </p>
                )}
              </PanelBody>
            </Panel>

            <Panel>
              <PanelBody className="space-y-2 p-4">
                <div className="flex items-center justify-between gap-2 text-text-muted">
                  <span className="text-[11px] font-medium uppercase tracking-[0.04em]">
                    Resolved
                  </span>
                  <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                </div>
                {loadingMetrics && !metrics ? (
                  <div className="h-7 w-12 animate-pulse rounded bg-bg-elevated" />
                ) : (
                  <p className="font-mono text-2xl font-semibold leading-8 tabular-nums text-text-primary">
                    {metrics ? metrics.resolved : '—'}
                  </p>
                )}
              </PanelBody>
            </Panel>
          </div>

          {/* Compact Status Breakdown Bar */}
          {metrics && metrics.total > 0 && (
            <Panel>
              <PanelBody className="space-y-2.5 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-text-secondary">
                    Incident status distribution
                  </span>
                  <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] tabular-nums text-text-muted">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-critical" aria-hidden="true" />
                      OPEN {metrics.open}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-low" aria-hidden="true" />
                      INVESTIGATING {metrics.investigating}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full bg-text-muted" aria-hidden="true" />
                      RESOLVED {metrics.resolved}
                    </span>
                  </div>
                </div>
                <div
                  className="flex h-2 w-full overflow-hidden rounded bg-bg-inset"
                  role="img"
                  aria-label={`Open ${metrics.open}, Investigating ${metrics.investigating}, Resolved ${metrics.resolved}`}
                >
                  {metrics.open > 0 && (
                    <div
                      className="h-full bg-critical transition-[width] duration-300"
                      style={{ width: `${pct(metrics.open)}%` }}
                    />
                  )}
                  {metrics.investigating > 0 && (
                    <div
                      className="h-full bg-low transition-[width] duration-300"
                      style={{ width: `${pct(metrics.investigating)}%` }}
                    />
                  )}
                  {metrics.resolved > 0 && (
                    <div
                      className="h-full bg-text-muted transition-[width] duration-300"
                      style={{ width: `${pct(metrics.resolved)}%` }}
                    />
                  )}
                </div>
              </PanelBody>
            </Panel>
          )}

          {/* Recent Incidents */}
          <Panel className="overflow-hidden">
            <PanelHeader
              title="Recent incidents"
              description="Most recently active incidents in this project."
              actions={
                <Link to="/incidents">
                  <Button size="sm" variant="ghost">
                    View queue
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </Link>
              }
            />

            {loadingMetrics && !metrics ? (
              <div className="divide-y divide-border-subtle" aria-hidden="true">
                {Array.from({ length: 3 }).map((_, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-4 px-4 py-3">
                    <div className="h-3.5 w-1/2 animate-pulse rounded bg-bg-elevated" />
                    <div className="h-5 w-20 animate-pulse rounded bg-bg-elevated" />
                  </div>
                ))}
              </div>
            ) : !metricsError && metrics && metrics.recent.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-2 px-4 py-10 text-center">
                <Inbox className="h-5 w-5 text-text-muted" aria-hidden="true" />
                <p className="text-[13px] font-medium text-text-primary">No incidents yet</p>
                <p className="text-xs text-text-secondary">
                  Ingest ERROR or CRITICAL logs to trigger deterministic incident detection.
                </p>
              </div>
            ) : (
              metrics &&
              metrics.recent.length > 0 && (
                <div className="divide-y divide-border-subtle">
                  {metrics.recent.map((incident) => (
                    <Link
                      key={incident.id}
                      to={`/incidents/${incident.id}`}
                      className="group relative flex flex-col gap-2 px-4 py-3 transition-colors hover:bg-bg-elevated/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/70 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <span
                        className={`absolute bottom-0 left-0 top-0 w-[2px] ${severityBarClass[incident.severity]}`}
                        aria-hidden="true"
                      />
                      <div className="min-w-0 space-y-0.5">
                        <p className="truncate text-[13px] font-medium text-text-primary group-hover:text-accent">
                          {incident.title}
                        </p>
                        <p className="font-mono text-[11px] text-text-muted">
                          {shortId(incident.id)} · {incident.occurrence_count}{' '}
                          {incident.occurrence_count === 1 ? 'event' : 'events'}
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-2">
                        <SeverityBadge severity={incident.severity} />
                        <IncidentStatusBadge status={incident.status} />
                        <span
                          className="font-mono text-[11px] tabular-nums text-text-muted"
                          title={formatUtcTimestamp(incident.last_seen)}
                        >
                          {formatRelativeTime(incident.last_seen)}
                        </span>
                      </div>
                    </Link>
                  ))}
                </div>
              )
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
