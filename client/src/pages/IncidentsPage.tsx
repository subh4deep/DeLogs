import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Inbox,
  RefreshCw,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import { useProject } from '../app/projectContext';
import {
  formatRelativeTime,
  formatUtcTimestamp,
  IncidentStatusBadge,
  severityBarClass,
  SeverityBadge,
  shortId,
} from '../components/IncidentBadges';
import { Button } from '../components/ui/Button';
import { ErrorCallout } from '../components/ui/ErrorCallout';
import { Panel, PanelBody } from '../components/ui/Panel';
import { ApiError } from '../services/apiClient';
import { listIncidents } from '../services/incidentService';
import type { IncidentSeverity, IncidentStatus } from '../types/enums';
import type { Incident } from '../types/incident';

const STATUS_OPTIONS: IncidentStatus[] = ['OPEN', 'INVESTIGATING', 'RESOLVED'];
const SEVERITY_OPTIONS: IncidentSeverity[] = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const PAGE_SIZE_OPTIONS = [10, 25, 50] as const;

function IncidentSkeletonRows() {
  return (
    <div className="divide-y divide-border-subtle" aria-hidden="true">
      {Array.from({ length: 5 }).map((_, idx) => (
        <div key={idx} className="flex items-center justify-between gap-4 px-4 py-3.5">
          <div className="min-w-0 flex-1 space-y-2">
            <div className="h-3.5 w-2/3 animate-pulse rounded bg-bg-elevated" />
            <div className="h-2.5 w-1/3 animate-pulse rounded bg-bg-elevated" />
          </div>
          <div className="hidden items-center gap-4 md:flex">
            <div className="h-5 w-16 animate-pulse rounded bg-bg-elevated" />
            <div className="h-5 w-20 animate-pulse rounded bg-bg-elevated" />
            <div className="h-3.5 w-10 animate-pulse rounded bg-bg-elevated" />
            <div className="h-3.5 w-16 animate-pulse rounded bg-bg-elevated" />
          </div>
        </div>
      ))}
    </div>
  );
}

function formatError(err: unknown): { title: string; detail: string } {
  if (err instanceof ApiError) {
    if (err.status === 404) {
      return {
        title: 'Project not found',
        detail: err.detail || 'The configured project UUID does not exist in PostgreSQL.',
      };
    }
    if (err.status === 422) {
      return {
        title: 'Invalid query parameters',
        detail: err.detail || 'The backend rejected the project UUID or filter parameters.',
      };
    }
    if (err.status === 0) {
      return {
        title: 'Backend API unreachable',
        detail: err.detail,
      };
    }
    return {
      title: `Failed to load incidents (HTTP ${err.status})`,
      detail: err.detail,
    };
  }
  return {
    title: 'Failed to load incidents',
    detail: err instanceof Error ? err.message : 'An unexpected error occurred.',
  };
}

export function IncidentsPage() {
  const { projectId } = useProject();

  const [statusFilter, setStatusFilter] = useState<IncidentStatus | ''>('');
  const [severityFilter, setSeverityFilter] = useState<IncidentSeverity | ''>('');
  const [limit, setLimit] = useState<number>(25);
  const [offset, setOffset] = useState<number>(0);

  const [items, setItems] = useState<Incident[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<{ title: string; detail: string } | null>(null);
  const [refreshTick, setRefreshTick] = useState<number>(0);

  const hasFilters = statusFilter !== '' || severityFilter !== '';

  const fetchQueue = useCallback(
    async (signal?: AbortSignal) => {
      if (!projectId) return;
      setLoading(true);
      setError(null);
      try {
        const res = await listIncidents(
          projectId,
          {
            status: statusFilter || undefined,
            severity: severityFilter || undefined,
            limit,
            offset,
          },
          { signal },
        );
        setItems(res.items);
        setTotal(res.total);
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return;
        }
        setItems([]);
        setTotal(0);
        setError(formatError(err));
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [projectId, statusFilter, severityFilter, limit, offset],
  );

  useEffect(() => {
    if (!projectId) {
      setItems([]);
      setTotal(0);
      setError(null);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    void fetchQueue(controller.signal);
    return () => controller.abort();
  }, [fetchQueue, projectId, refreshTick]);

  const handleStatusChange = (value: string) => {
    setStatusFilter(value as IncidentStatus | '');
    setOffset(0);
  };

  const handleSeverityChange = (value: string) => {
    setSeverityFilter(value as IncidentSeverity | '');
    setOffset(0);
  };

  const handleLimitChange = (value: number) => {
    setLimit(value);
    setOffset(0);
  };

  const handleClearFilters = () => {
    setStatusFilter('');
    setSeverityFilter('');
    setOffset(0);
  };

  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(offset + items.length, total);
  const canPrev = offset > 0 && !loading;
  const canNext = offset + limit < total && !loading;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
            Incidents
          </h1>
          <p className="text-[13px] text-text-secondary">
            Grouped production incidents ordered by most recently active first.
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          disabled={!projectId}
          loading={loading}
          onClick={() => setRefreshTick((tick) => tick + 1)}
          leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
        >
          Refresh
        </Button>
      </div>

      {!projectId ? (
        <Panel>
          <PanelBody className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
            <div className="space-y-1">
              <h2 className="text-[13px] font-semibold text-text-primary">
                No active project configured
              </h2>
              <p className="text-xs text-text-secondary">
                Set a valid project UUID in Settings before loading incidents. No API request has
                been made.
              </p>
            </div>
            <Link to="/settings">
              <Button
                size="sm"
                variant="primary"
                leftIcon={<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                Open Settings
              </Button>
            </Link>
          </PanelBody>
        </Panel>
      ) : (
        <>
          {/* Server-side Filter Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border-subtle bg-bg-surface px-3.5 py-2.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                Filters
              </span>

              <label className="inline-flex items-center gap-1.5 text-xs text-text-secondary">
                <span className="sr-only">Filter by severity</span>
                <select
                  aria-label="Filter by severity"
                  value={severityFilter}
                  onChange={(e) => handleSeverityChange(e.target.value)}
                  className="h-8 rounded-md border border-border-default bg-bg-inset px-2.5 text-xs text-text-primary focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
                >
                  <option value="">All severities</option>
                  {SEVERITY_OPTIONS.map((sev) => (
                    <option key={sev} value={sev}>
                      {sev}
                    </option>
                  ))}
                </select>
              </label>

              <label className="inline-flex items-center gap-1.5 text-xs text-text-secondary">
                <span className="sr-only">Filter by status</span>
                <select
                  aria-label="Filter by status"
                  value={statusFilter}
                  onChange={(e) => handleStatusChange(e.target.value)}
                  className="h-8 rounded-md border border-border-default bg-bg-inset px-2.5 text-xs text-text-primary focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
                >
                  <option value="">All statuses</option>
                  {STATUS_OPTIONS.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
              </label>

              {hasFilters && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={handleClearFilters}
                  leftIcon={<X className="h-3.5 w-3.5" aria-hidden="true" />}
                >
                  Clear
                </Button>
              )}
            </div>

            <div className="flex items-center gap-2 text-xs text-text-muted">
              <span className="font-mono tabular-nums">
                {loading ? 'Loading…' : `${total} total`}
              </span>
            </div>
          </div>

          {error && (
            <ErrorCallout
              title={error.title}
              detail={error.detail}
              onRetry={() => setRefreshTick((tick) => tick + 1)}
              retrying={loading}
            />
          )}

          {/* Incidents Table / Mobile List */}
          <Panel className="overflow-hidden">
            {loading && items.length === 0 ? (
              <IncidentSkeletonRows />
            ) : !error && items.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-2 px-4 py-12 text-center">
                <Inbox className="h-6 w-6 text-text-muted" aria-hidden="true" />
                <p className="text-[13px] font-medium text-text-primary">
                  {hasFilters
                    ? 'No incidents match the selected filters'
                    : 'No incidents detected for this project'}
                </p>
                <p className="max-w-sm text-xs text-text-secondary">
                  {hasFilters
                    ? 'Adjust or clear the severity and status filters to inspect other incidents.'
                    : 'ERROR and CRITICAL logs ingested for this project will automatically group into incidents.'}
                </p>
                {hasFilters && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={handleClearFilters}
                    className="mt-2"
                  >
                    Clear filters
                  </Button>
                )}
              </div>
            ) : (
              items.length > 0 && (
                <>
                  {/* Desktop table */}
                  <div className="hidden overflow-x-auto md:block">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="border-b border-border-subtle bg-bg-inset/60 text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                          <th className="py-2.5 pl-4 pr-3">Incident</th>
                          <th className="px-3 py-2.5">Severity</th>
                          <th className="px-3 py-2.5">Status</th>
                          <th className="px-3 py-2.5 text-right">Events</th>
                          <th className="px-3 py-2.5">First seen</th>
                          <th className="py-2.5 pl-3 pr-4 text-right">Last seen</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border-subtle text-[13px]">
                        {items.map((incident) => (
                          <tr
                            key={incident.id}
                            className="group transition-colors hover:bg-bg-elevated/70"
                          >
                            <td className="relative max-w-[420px] py-3 pl-4 pr-3">
                              <span
                                className={`absolute bottom-0 left-0 top-0 w-[2px] ${severityBarClass[incident.severity]}`}
                                aria-hidden="true"
                              />
                              <Link
                                to={`/incidents/${incident.id}`}
                                className="block space-y-1 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                              >
                                <span className="block truncate font-medium text-text-primary group-hover:text-accent">
                                  {incident.title}
                                </span>
                                <span className="flex items-center gap-2 font-mono text-[11px] text-text-muted">
                                  <span title={`Incident ID: ${incident.id}`}>
                                    {shortId(incident.id)}
                                  </span>
                                  <span aria-hidden="true">·</span>
                                  <span
                                    className="truncate"
                                    title={`Fingerprint: ${incident.fingerprint}`}
                                  >
                                    fp:{shortId(incident.fingerprint, 12)}
                                  </span>
                                </span>
                              </Link>
                            </td>
                            <td className="whitespace-nowrap px-3 py-3">
                              <SeverityBadge severity={incident.severity} />
                            </td>
                            <td className="whitespace-nowrap px-3 py-3">
                              <IncidentStatusBadge status={incident.status} />
                            </td>
                            <td className="whitespace-nowrap px-3 py-3 text-right font-mono text-xs tabular-nums text-text-primary">
                              {incident.occurrence_count}
                            </td>
                            <td
                              className="whitespace-nowrap px-3 py-3 font-mono text-[11px] tabular-nums text-text-secondary"
                              title={formatUtcTimestamp(incident.first_seen)}
                            >
                              {formatRelativeTime(incident.first_seen)}
                            </td>
                            <td
                              className="whitespace-nowrap py-3 pl-3 pr-4 text-right font-mono text-[11px] tabular-nums text-text-secondary"
                              title={formatUtcTimestamp(incident.last_seen)}
                            >
                              {formatRelativeTime(incident.last_seen)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* Mobile stacked cards */}
                  <div className="divide-y divide-border-subtle md:hidden">
                    {items.map((incident) => (
                      <Link
                        key={incident.id}
                        to={`/incidents/${incident.id}`}
                        className="relative block space-y-2.5 px-4 py-3.5 transition-colors hover:bg-bg-elevated/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/70"
                      >
                        <span
                          className={`absolute bottom-0 left-0 top-0 w-[2px] ${severityBarClass[incident.severity]}`}
                          aria-hidden="true"
                        />
                        <div className="flex flex-wrap items-center gap-1.5">
                          <SeverityBadge severity={incident.severity} />
                          <IncidentStatusBadge status={incident.status} />
                          <span className="ml-auto font-mono text-[11px] tabular-nums text-text-secondary">
                            {incident.occurrence_count}×
                          </span>
                        </div>
                        <p className="text-[13px] font-medium leading-5 text-text-primary">
                          {incident.title}
                        </p>
                        <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-text-muted">
                          <span title={incident.id}>{shortId(incident.id)}</span>
                          <span title={formatUtcTimestamp(incident.last_seen)}>
                            Last {formatRelativeTime(incident.last_seen)}
                          </span>
                        </div>
                      </Link>
                    ))}
                  </div>
                </>
              )
            )}

            {/* Server-side Pagination Footer */}
            {!error && total > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border-subtle bg-bg-inset/40 px-4 py-2.5 text-xs">
                <div className="flex items-center gap-3 text-text-secondary">
                  <span className="font-mono tabular-nums">
                    Showing {pageStart}–{pageEnd} of {total}
                  </span>
                  <label className="hidden items-center gap-1.5 sm:inline-flex">
                    <span className="text-text-muted">Rows</span>
                    <select
                      aria-label="Rows per page"
                      value={limit}
                      onChange={(e) => handleLimitChange(Number(e.target.value))}
                      className="h-7 rounded-md border border-border-default bg-bg-inset px-1.5 font-mono text-[11px] text-text-primary focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
                    >
                      {PAGE_SIZE_OPTIONS.map((size) => (
                        <option key={size} value={size}>
                          {size}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!canPrev}
                    onClick={() => setOffset(Math.max(0, offset - limit))}
                    leftIcon={<ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />}
                  >
                    Prev
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!canNext}
                    onClick={() => setOffset(offset + limit)}
                  >
                    Next
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
