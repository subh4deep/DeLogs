import { useState, type ReactNode } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  GitBranch,
  Inbox,
  ShieldAlert,
} from 'lucide-react';
import type { RegressionTestStatus } from '../../types/enums';
import type {
  FixVerification,
  Investigation,
  LogEvent,
  RegressionTest,
  TestExecution,
  WorkflowStatusResponse,
} from '../../types/workflow';
import { formatUtcTimestamp, shortId } from '../IncidentBadges';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { ErrorCallout } from '../ui/ErrorCallout';
import { Panel, PanelBody, PanelHeader } from '../ui/Panel';
import {
  ExecutionStatusBadge,
  LogLevelBadge,
  RegressionTestStatusBadge,
  VerificationStatusBadge,
} from './IncidentDetailBadges';

function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1.5 px-4 py-10 text-center">
      <Inbox className="h-5 w-5 text-text-muted" aria-hidden="true" />
      <p className="text-[13px] font-medium text-text-primary">{title}</p>
      <p className="max-w-md text-xs text-text-secondary">{description}</p>
    </div>
  );
}

function TabSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="rounded-lg border border-border-subtle bg-bg-surface p-4">
          <div className="h-3.5 w-1/3 animate-pulse rounded bg-bg-elevated" />
          <div className="mt-2.5 h-3 w-full animate-pulse rounded bg-bg-elevated" />
          <div className="mt-1.5 h-3 w-3/4 animate-pulse rounded bg-bg-elevated" />
        </div>
      ))}
    </div>
  );
}

function PaginationBar({
  total,
  limit,
  offset,
  count,
  loading,
  onChangeOffset,
}: {
  total: number;
  limit: number;
  offset: number;
  count: number;
  loading: boolean;
  onChangeOffset: (nextOffset: number) => void;
}) {
  if (total <= limit && offset === 0) return null;
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + count, total);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle px-4 py-2.5 text-xs">
      <span className="font-mono tabular-nums text-text-secondary">
        Showing {start}–{end} of {total}
      </span>
      <div className="flex items-center gap-1.5">
        <Button
          size="sm"
          variant="secondary"
          disabled={offset === 0 || loading}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
          leftIcon={<ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />}
        >
          Prev
        </Button>
        <Button
          size="sm"
          variant="secondary"
          disabled={offset + limit >= total || loading}
          onClick={() => onChangeOffset(offset + limit)}
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </div>
    </div>
  );
}

function MetaRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 py-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <dt className="shrink-0 text-xs text-text-muted">{label}</dt>
      <dd className="min-w-0 break-all text-xs text-text-primary sm:text-right">{children}</dd>
    </div>
  );
}

/* -------------------------------- Overview ------------------------------- */

export function OverviewTab({ workflow }: { workflow: WorkflowStatusResponse }) {
  const { incident, github_repository: repo, regression_test_counts: testCounts } = workflow;

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Panel>
          <PanelHeader title="Incident overview" />
          <PanelBody className="space-y-4">
            <div className="space-y-1">
              <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Description
              </p>
              <p className="whitespace-pre-wrap break-words text-[13px] leading-5 text-text-secondary">
                {incident.description || 'No description recorded for this incident.'}
              </p>
            </div>

            <dl className="divide-y divide-border-subtle border-t border-border-subtle">
              <MetaRow label="Incident ID">
                <code className="text-[11px]">{incident.id}</code>
              </MetaRow>
              <MetaRow label="Project ID">
                <code className="text-[11px]">{incident.project_id}</code>
              </MetaRow>
              <MetaRow label="Fingerprint">
                <code className="text-[11px]">{incident.fingerprint}</code>
              </MetaRow>
              <MetaRow label="First seen">
                <span className="font-mono text-[11px] tabular-nums">
                  {formatUtcTimestamp(incident.first_seen)}
                </span>
              </MetaRow>
              <MetaRow label="Last seen">
                <span className="font-mono text-[11px] tabular-nums">
                  {formatUtcTimestamp(incident.last_seen)}
                </span>
              </MetaRow>
              <MetaRow label="Updated at">
                <span className="font-mono text-[11px] tabular-nums">
                  {formatUtcTimestamp(incident.updated_at)}
                </span>
              </MetaRow>
            </dl>
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader
            title="Permitted next actions"
            description="Reported by GET /workflow (read-only view; actions will be wired in Milestone 11 Step 5)."
          />
          <PanelBody>
            {workflow.allowed_next_actions.length === 0 ? (
              <p className="text-xs text-text-muted">No actions reported.</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {workflow.allowed_next_actions.map((action) => (
                  <Badge key={action} variant="neutral" mono>
                    {action}
                  </Badge>
                ))}
              </div>
            )}
          </PanelBody>
        </Panel>
      </div>

      <div className="space-y-4">
        <Panel>
          <PanelHeader title="Persisted artifact counts" />
          <PanelBody>
            <dl className="divide-y divide-border-subtle">
              <MetaRow label="Linked logs">
                <span className="font-mono tabular-nums">{workflow.linked_log_count}</span>
              </MetaRow>
              <MetaRow label="Investigations">
                <span className="font-mono tabular-nums">{workflow.investigation_count}</span>
              </MetaRow>
              <MetaRow label="Regression tests">
                <span className="font-mono tabular-nums">{testCounts.total}</span>
              </MetaRow>
              <MetaRow label="· GENERATED">
                <span className="font-mono tabular-nums text-medium">{testCounts.generated}</span>
              </MetaRow>
              <MetaRow label="· APPROVED">
                <span className="font-mono tabular-nums text-success">{testCounts.approved}</span>
              </MetaRow>
              <MetaRow label="· REJECTED">
                <span className="font-mono tabular-nums text-text-secondary">
                  {testCounts.rejected}
                </span>
              </MetaRow>
              <MetaRow label="Executions">
                <span className="font-mono tabular-nums">{workflow.execution_count}</span>
              </MetaRow>
              <MetaRow label="Verifications">
                <span className="font-mono tabular-nums">{workflow.verification_count}</span>
              </MetaRow>
            </dl>
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader title="Connected repository" />
          <PanelBody>
            {repo ? (
              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex min-w-0 items-center gap-1.5 font-mono text-text-primary">
                    <GitBranch className="h-3.5 w-3.5 shrink-0 text-text-muted" aria-hidden="true" />
                    <span className="truncate">{repo.full_name}</span>
                  </span>
                  <Badge variant="neutral">{repo.is_private ? 'Private' : 'Public'}</Badge>
                </div>
                <p className="font-mono text-[11px] text-text-muted">
                  branch: {repo.default_branch}
                  {repo.root_path ? ` · root: ${repo.root_path}` : ''}
                </p>
                {repo.last_commit_sha && (
                  <p className="font-mono text-[11px] text-text-muted">
                    commit: {shortId(repo.last_commit_sha, 12)}
                  </p>
                )}
                {/^https?:\/\//i.test(repo.repo_url) && (
                  <a
                    href={repo.repo_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded text-xs text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
                  >
                    Open on GitHub
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                )}
              </div>
            ) : (
              <p className="text-xs text-text-muted">
                No GitHub repository is connected to this project.
              </p>
            )}
          </PanelBody>
        </Panel>
      </div>
    </div>
  );
}

/* ----------------------------- Investigation ----------------------------- */

export function InvestigationTab({
  items,
  total,
  limit,
  offset,
  loading,
  error,
  onRetry,
  onChangeOffset,
}: {
  items: Investigation[];
  total: number;
  limit: number;
  offset: number;
  loading: boolean;
  error: { title: string; detail: string } | null;
  onRetry: () => void;
  onChangeOffset: (nextOffset: number) => void;
}) {
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (loading && items.length === 0) return <TabSkeleton rows={3} />;
  if (error) {
    return (
      <ErrorCallout title={error.title} detail={error.detail} onRetry={onRetry} retrying={loading} />
    );
  }
  if (items.length === 0) {
    return (
      <Panel>
        <EmptyState
          title="No investigation recorded"
          description="No AI investigation has been persisted for this incident yet."
        />
      </Panel>
    );
  }

  const active = items.find((item) => item.id === selectedId) ?? items[0];

  return (
    <div className="space-y-4">
      {(total > 1 || items.length > 1) && (
        <Panel>
          <PanelBody className="flex flex-wrap items-center gap-2 py-3">
            <span className="text-xs text-text-muted">History:</span>
            {items.map((item, idx) => (
              <Button
                key={item.id}
                size="sm"
                variant={item.id === active.id ? 'primary' : 'secondary'}
                onClick={() => setSelectedId(item.id)}
              >
                <span className="font-mono text-[11px]">
                  {idx === 0 && offset === 0 ? 'Latest' : shortId(item.id)}
                </span>
              </Button>
            ))}
          </PanelBody>
          <PaginationBar
            total={total}
            limit={limit}
            offset={offset}
            count={items.length}
            loading={loading}
            onChangeOffset={onChangeOffset}
          />
        </Panel>
      )}

      <Panel>
        <PanelHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              <span>Investigation</span>
              <code className="text-[11px] font-normal text-text-muted">{shortId(active.id)}</code>
            </span>
          }
          description={
            <span className="font-mono text-[11px]">
              {formatUtcTimestamp(active.created_at)}
              {active.provider ? ` · ${active.provider}` : ''}
              {active.model_name ? ` / ${active.model_name}` : ''}
            </span>
          }
          actions={
            active.confidence_score !== null ? (
              <Badge variant="accent" mono>
                confidence {Math.round(active.confidence_score * 100)}%
              </Badge>
            ) : undefined
          }
        />
        <PanelBody className="space-y-5">
          {active.summary && (
            <section className="space-y-1">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Summary
              </h3>
              <p className="whitespace-pre-wrap break-words text-[13px] leading-5 text-text-primary">
                {active.summary}
              </p>
            </section>
          )}

          {active.root_cause && (
            <section className="space-y-1">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Probable root cause
              </h3>
              <p className="whitespace-pre-wrap break-words text-[13px] leading-5 text-text-secondary">
                {active.root_cause}
              </p>
            </section>
          )}

          {active.suggested_fix && (
            <section className="space-y-1.5 rounded-md border border-border-default bg-bg-inset p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                  Suggested fix
                </h3>
                <Badge variant="medium">Advisory only</Badge>
              </div>
              <p className="whitespace-pre-wrap break-words text-[13px] leading-5 text-text-secondary">
                {active.suggested_fix}
              </p>
            </section>
          )}

          {/* Log evidence */}
          <section className="space-y-2">
            <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
              Log evidence ({active.evidence.length})
            </h3>
            {active.evidence.length === 0 ? (
              <p className="text-xs text-text-muted">No log evidence items recorded.</p>
            ) : (
              <div className="space-y-2">
                {active.evidence.map((ev, i) => (
                  <div
                    key={`${ev.log_event_id}-${i}`}
                    className="space-y-1.5 rounded-md border border-border-subtle bg-bg-inset p-3"
                  >
                    <p className="font-mono text-[11px] text-accent">
                      log_event_id: {ev.log_event_id}
                    </p>
                    <p className="text-xs leading-5 text-text-secondary">{ev.explanation}</p>
                    <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded border border-border-subtle bg-bg-canvas p-2 font-mono text-[11px] text-text-primary">
                      {ev.relevant_excerpt}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Source evidence */}
          <section className="space-y-2">
            <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
              Source-code evidence ({active.source_evidence.length})
            </h3>
            {active.source_evidence.length === 0 ? (
              <p className="text-xs text-text-muted">
                No GitHub source-code evidence attached to this investigation.
              </p>
            ) : (
              <div className="space-y-2">
                {active.source_evidence.map((src, i) => (
                  <div
                    key={`${src.file_path}-${i}`}
                    className="space-y-1.5 rounded-md border border-border-subtle bg-bg-inset p-3"
                  >
                    <p className="font-mono text-[11px] text-accent">
                      {src.file_path}
                      {src.start_line !== null
                        ? `:${src.start_line}${src.end_line !== null ? `–${src.end_line}` : ''}`
                        : ''}
                    </p>
                    <p className="text-xs leading-5 text-text-secondary">{src.explanation}</p>
                    <pre className="overflow-x-auto rounded border border-border-subtle bg-bg-canvas p-2 font-mono text-[11px] text-text-primary">
                      {src.relevant_excerpt}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </section>

          {active.alternative_causes.length > 0 && (
            <section className="space-y-1.5">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Alternative causes
              </h3>
              <ul className="list-disc space-y-1 pl-4 text-xs leading-5 text-text-secondary">
                {active.alternative_causes.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </section>
          )}

          {active.limitations.length > 0 && (
            <section className="space-y-1.5">
              <h3 className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Limitations
              </h3>
              <ul className="list-disc space-y-1 pl-4 text-xs leading-5 text-text-muted">
                {active.limitations.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </section>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}

/* ---------------------------------- Logs --------------------------------- */

export function LogsTab({
  items,
  total,
  limit,
  offset,
  loading,
  error,
  onRetry,
  onChangeOffset,
}: {
  items: LogEvent[];
  total: number;
  limit: number;
  offset: number;
  loading: boolean;
  error: { title: string; detail: string } | null;
  onRetry: () => void;
  onChangeOffset: (nextOffset: number) => void;
}) {
  if (loading && items.length === 0) return <TabSkeleton rows={4} />;
  if (error) {
    return (
      <ErrorCallout title={error.title} detail={error.detail} onRetry={onRetry} retrying={loading} />
    );
  }
  if (items.length === 0) {
    return (
      <Panel>
        <EmptyState
          title="No linked logs"
          description="No log events are associated with this incident."
        />
      </Panel>
    );
  }

  return (
    <Panel className="overflow-hidden">
      <div className="divide-y divide-border-subtle">
        {items.map((log) => {
          const hasMeta =
            log.metadata !== null &&
            typeof log.metadata === 'object' &&
            Object.keys(log.metadata).length > 0;
          return (
            <div key={log.id} className="space-y-2 p-4">
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <LogLevelBadge level={log.level} />
                <span className="font-mono tabular-nums text-text-secondary">
                  {formatUtcTimestamp(log.timestamp)}
                </span>
                {log.source && (
                  <span className="rounded border border-border-default bg-bg-inset px-1.5 py-0.5 font-mono text-text-secondary">
                    {log.source}
                  </span>
                )}
                <span className="ml-auto font-mono text-text-muted" title={log.id}>
                  {shortId(log.id)}
                </span>
              </div>
              <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-md border border-border-subtle bg-bg-inset p-2.5 font-mono text-[12px] leading-5 text-text-primary">
                {log.message}
              </pre>
              {hasMeta && (
                <details className="text-xs">
                  <summary className="cursor-pointer select-none text-text-muted hover:text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded">
                    Metadata
                  </summary>
                  <pre className="mt-1.5 overflow-x-auto rounded-md border border-border-subtle bg-bg-canvas p-2.5 font-mono text-[11px] text-text-secondary">
                    {JSON.stringify(log.metadata, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          );
        })}
      </div>
      <PaginationBar
        total={total}
        limit={limit}
        offset={offset}
        count={items.length}
        loading={loading}
        onChangeOffset={onChangeOffset}
      />
    </Panel>
  );
}

/* ---------------------------- Regression Tests --------------------------- */

const TEST_STATUS_OPTIONS: RegressionTestStatus[] = ['GENERATED', 'APPROVED', 'REJECTED'];

export function RegressionTestsTab({
  items,
  total,
  limit,
  offset,
  statusFilter,
  loading,
  error,
  onChangeStatus,
  onRetry,
  onChangeOffset,
}: {
  items: RegressionTest[];
  total: number;
  limit: number;
  offset: number;
  statusFilter: RegressionTestStatus | '';
  loading: boolean;
  error: { title: string; detail: string } | null;
  onChangeStatus: (next: RegressionTestStatus | '') => void;
  onRetry: () => void;
  onChangeOffset: (nextOffset: number) => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle bg-bg-surface px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
            Status
          </span>
          <select
            aria-label="Filter regression tests by status"
            value={statusFilter}
            onChange={(e) => onChangeStatus(e.target.value as RegressionTestStatus | '')}
            className="h-8 rounded-md border border-border-default bg-bg-inset px-2.5 text-xs text-text-primary focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
          >
            <option value="">All statuses</option>
            {TEST_STATUS_OPTIONS.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
        </div>
        <span className="font-mono text-xs tabular-nums text-text-muted">
          {loading ? 'Loading…' : `${total} total`} · read-only
        </span>
      </div>

      {loading && items.length === 0 ? (
        <TabSkeleton rows={2} />
      ) : error ? (
        <ErrorCallout title={error.title} detail={error.detail} onRetry={onRetry} retrying={loading} />
      ) : items.length === 0 ? (
        <Panel>
          <EmptyState
            title={
              statusFilter
                ? `No ${statusFilter} regression tests`
                : 'No regression tests generated'
            }
            description="Generated regression tests will appear here once produced from an investigation."
          />
        </Panel>
      ) : (
        <div className="space-y-3">
          {items.map((test) => (
            <Panel key={test.id}>
              <PanelHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>{test.title}</span>
                    <RegressionTestStatusBadge status={test.status} />
                  </span>
                }
                description={
                  <span className="font-mono text-[11px]">
                    {test.language}/{test.framework} · {test.test_type} · {test.target_file}
                    {test.target_function ? `::${test.target_function}` : ''}
                  </span>
                }
              />
              <PanelBody className="space-y-3">
                <p className="text-xs leading-5 text-text-secondary">{test.description}</p>
                <div className="grid gap-3 text-xs md:grid-cols-2">
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                      Expected behavior
                    </p>
                    <p className="text-text-secondary">{test.expected_behavior}</p>
                  </div>
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                      Rationale
                    </p>
                    <p className="text-text-secondary">{test.rationale}</p>
                  </div>
                </div>
                <pre className="overflow-x-auto rounded-md border border-border-subtle bg-bg-inset p-3 font-mono text-[12px] leading-5 text-text-primary">
                  {test.test_code}
                </pre>
                <p className="font-mono text-[11px] text-text-muted">
                  id:{shortId(test.id)} · updated {formatUtcTimestamp(test.updated_at)}
                </p>
              </PanelBody>
            </Panel>
          ))}
          <Panel>
            <PaginationBar
              total={total}
              limit={limit}
              offset={offset}
              count={items.length}
              loading={loading}
              onChangeOffset={onChangeOffset}
            />
          </Panel>
        </div>
      )}
    </div>
  );
}

/* ------------------------------- Executions ------------------------------ */

export function ExecutionsTab({
  tests,
  selectedTestId,
  onSelectTest,
  items,
  total,
  limit,
  offset,
  loading,
  testsLoading,
  error,
  onRetry,
  onChangeOffset,
}: {
  tests: RegressionTest[];
  selectedTestId: string;
  onSelectTest: (testId: string) => void;
  items: TestExecution[];
  total: number;
  limit: number;
  offset: number;
  loading: boolean;
  testsLoading: boolean;
  error: { title: string; detail: string } | null;
  onRetry: () => void;
  onChangeOffset: (nextOffset: number) => void;
}) {
  if (testsLoading && tests.length === 0) return <TabSkeleton rows={2} />;
  if (tests.length === 0 && !error) {
    return (
      <Panel>
        <EmptyState
          title="No executions available"
          description="Execution records are scoped per regression test, and this incident has no regression tests yet."
        />
      </Panel>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border-subtle bg-bg-surface px-3.5 py-2.5 text-xs">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
            Regression test
          </span>
          <select
            aria-label="Select regression test to view executions"
            value={selectedTestId}
            onChange={(e) => onSelectTest(e.target.value)}
            className="h-8 max-w-full rounded-md border border-border-default bg-bg-inset px-2.5 text-xs text-text-primary focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
          >
            {tests.map((test) => (
              <option key={test.id} value={test.id}>
                {test.title} ({test.status})
              </option>
            ))}
          </select>
        </div>
        <span className="text-[11px] text-text-muted">
          API is scoped per test (no incident-wide execution list endpoint)
        </span>
      </div>

      {loading && items.length === 0 ? (
        <TabSkeleton rows={2} />
      ) : error ? (
        <ErrorCallout title={error.title} detail={error.detail} onRetry={onRetry} retrying={loading} />
      ) : items.length === 0 ? (
        <Panel>
          <EmptyState
            title="No executions for selected test"
            description="No isolated sandbox execution records exist for this regression test."
          />
        </Panel>
      ) : (
        <div className="space-y-3">
          {items.map((exec) => (
            <Panel key={exec.id}>
              <PanelHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <ExecutionStatusBadge status={exec.status} />
                    <code className="text-[11px] font-normal text-text-muted">
                      {shortId(exec.id)}
                    </code>
                  </span>
                }
                description={
                  <span className="font-mono text-[11px] tabular-nums">
                    exit_code: {exec.exit_code ?? '—'} · duration:{' '}
                    {exec.duration_ms !== null ? `${exec.duration_ms}ms` : '—'} · created{' '}
                    {formatUtcTimestamp(exec.created_at)}
                  </span>
                }
              />
              <PanelBody className="space-y-3">
                {exec.error_message && (
                  <p className="rounded-md border border-critical/30 bg-critical-wash px-3 py-2 text-xs text-text-primary">
                    {exec.error_message}
                  </p>
                )}
                {exec.stdout && (
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                      stdout (sanitized)
                    </p>
                    <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border-subtle bg-bg-inset p-2.5 font-mono text-[11px] text-text-primary">
                      {exec.stdout}
                    </pre>
                  </div>
                )}
                {exec.stderr && (
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                      stderr (sanitized)
                    </p>
                    <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border-subtle bg-bg-inset p-2.5 font-mono text-[11px] text-critical">
                      {exec.stderr}
                    </pre>
                  </div>
                )}
                {!exec.error_message && !exec.stdout && !exec.stderr && (
                  <p className="text-xs text-text-muted">No output captured.</p>
                )}
              </PanelBody>
            </Panel>
          ))}
          <Panel>
            <PaginationBar
              total={total}
              limit={limit}
              offset={offset}
              count={items.length}
              loading={loading}
              onChangeOffset={onChangeOffset}
            />
          </Panel>
        </div>
      )}
    </div>
  );
}

/* ----------------------------- Verifications ----------------------------- */

export function VerificationsTab({
  items,
  total,
  limit,
  offset,
  loading,
  error,
  onRetry,
  onChangeOffset,
}: {
  items: FixVerification[];
  total: number;
  limit: number;
  offset: number;
  loading: boolean;
  error: { title: string; detail: string } | null;
  onRetry: () => void;
  onChangeOffset: (nextOffset: number) => void;
}) {
  if (loading && items.length === 0) return <TabSkeleton rows={2} />;
  if (error) {
    return (
      <ErrorCallout title={error.title} detail={error.detail} onRetry={onRetry} retrying={loading} />
    );
  }
  if (items.length === 0) {
    return (
      <Panel>
        <EmptyState
          title="No verification reports"
          description="No deterministic fix verification reports have been persisted for this incident."
        />
      </Panel>
    );
  }

  return (
    <div className="space-y-3">
      {items.map((verif) => (
        <Panel key={verif.id}>
          <PanelHeader
            title={
              <span className="flex flex-wrap items-center gap-2">
                <VerificationStatusBadge status={verif.status} />
                <Badge variant="medium">Sandbox only · Production not verified</Badge>
              </span>
            }
            description={
              <span className="font-mono text-[11px]">
                {formatUtcTimestamp(verif.created_at)} · exec:{shortId(verif.test_execution_id)} ·
                test:{shortId(verif.regression_test_id)}
              </span>
            }
          />
          <PanelBody className="space-y-3">
            <p className="text-[13px] leading-5 text-text-primary">{verif.summary}</p>
            <div className="flex items-start gap-2 rounded-md border border-medium/30 bg-medium-wash p-3 text-xs text-text-secondary">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-medium" aria-hidden="true" />
              <p>{verif.verification_details.scope_statement}</p>
            </div>
            <div className="grid gap-2 font-mono text-[11px] text-text-secondary sm:grid-cols-2 lg:grid-cols-4">
              <span>execution: {verif.verification_details.evidence.execution_status}</span>
              <span>exit_code: {verif.verification_details.evidence.exit_code ?? '—'}</span>
              <span>
                log_evidence: {verif.verification_details.evidence.related_log_evidence_count}
              </span>
              <span>
                source_files: {verif.verification_details.evidence.related_source_file_count}
              </span>
            </div>
            {verif.verification_details.limitations.length > 0 && (
              <ul className="list-disc space-y-1 pl-4 text-xs text-text-muted">
                {verif.verification_details.limitations.map((lim, idx) => (
                  <li key={idx}>{lim}</li>
                ))}
              </ul>
            )}
          </PanelBody>
        </Panel>
      ))}
      <Panel>
        <PaginationBar
          total={total}
          limit={limit}
          offset={offset}
          count={items.length}
          loading={loading}
          onChangeOffset={onChangeOffset}
        />
      </Panel>
    </div>
  );
}
