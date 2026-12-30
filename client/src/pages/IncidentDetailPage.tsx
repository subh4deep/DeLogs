import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, ArrowRight, RefreshCw } from 'lucide-react';
import { isValidUuid, useProject } from '../app/projectContext';
import {
  formatRelativeTime,
  formatUtcTimestamp,
  IncidentStatusBadge,
  SeverityBadge,
  shortId,
} from '../components/IncidentBadges';
import { WorkflowStageBadge } from '../components/incident-detail/IncidentDetailBadges';
import {
  ExecutionsTab,
  InvestigationTab,
  LogsTab,
  OverviewTab,
  RegressionTestsTab,
  VerificationsTab,
} from '../components/incident-detail/IncidentDetailTabs';
import { Button } from '../components/ui/Button';
import { ErrorCallout } from '../components/ui/ErrorCallout';
import { Panel, PanelBody } from '../components/ui/Panel';
import { ApiError } from '../services/apiClient';
import {
  getWorkflowStatus,
  listIncidentInvestigations,
  listIncidentLogs,
  listIncidentRegressionTests,
  listIncidentVerifications,
  listTestExecutions,
} from '../services/incidentDetailService';
import type { RegressionTestStatus } from '../types/enums';
import type {
  FixVerification,
  Investigation,
  LogEvent,
  RegressionTest,
  TestExecution,
  WorkflowStatusResponse,
} from '../types/workflow';

type DetailTab =
  | 'overview'
  | 'investigation'
  | 'logs'
  | 'tests'
  | 'executions'
  | 'verifications';

interface ErrorState {
  title: string;
  detail: string;
}

interface PageState<T> {
  items: T[];
  total: number;
  offset: number;
  loading: boolean;
  loaded: boolean;
  error: ErrorState | null;
}

const DEFAULT_LIMIT = 20;

function emptyPage<T>(): PageState<T> {
  return { items: [], total: 0, offset: 0, loading: false, loaded: false, error: null };
}

function toErrorState(err: unknown, resourceLabel: string): ErrorState {
  if (err instanceof ApiError) {
    if (err.status === 404) {
      return {
        title: `${resourceLabel} not found`,
        detail: err.detail || 'The requested project or incident does not exist.',
      };
    }
    if (err.status === 422) {
      return {
        title: `Invalid request for ${resourceLabel.toLowerCase()}`,
        detail: err.detail || 'The backend rejected the identifier or query parameters.',
      };
    }
    if (err.status === 0) {
      return { title: 'Backend API unreachable', detail: err.detail };
    }
    return { title: `Failed to load ${resourceLabel.toLowerCase()} (HTTP ${err.status})`, detail: err.detail };
  }
  return {
    title: `Failed to load ${resourceLabel.toLowerCase()}`,
    detail: err instanceof Error ? err.message : 'An unexpected error occurred.',
  };
}

export function IncidentDetailPage() {
  const { incidentId } = useParams<{ incidentId: string }>();
  const { projectId } = useProject();

  const [activeTab, setActiveTab] = useState<DetailTab>('overview');
  const [workflow, setWorkflow] = useState<WorkflowStatusResponse | null>(null);
  const [workflowLoading, setWorkflowLoading] = useState(false);
  const [workflowError, setWorkflowError] = useState<ErrorState | null>(null);

  const [investigations, setInvestigations] = useState<PageState<Investigation>>(emptyPage);
  const [logs, setLogs] = useState<PageState<LogEvent>>(emptyPage);
  const [tests, setTests] = useState<PageState<RegressionTest>>(emptyPage);
  const [testStatusFilter, setTestStatusFilter] = useState<RegressionTestStatus | ''>('');
  const [allTestsForExec, setAllTestsForExec] = useState<RegressionTest[]>([]);
  const [allTestsLoading, setAllTestsLoading] = useState(false);
  const [allTestsLoaded, setAllTestsLoaded] = useState(false);
  const [selectedExecTestId, setSelectedExecTestId] = useState('');
  const [executions, setExecutions] = useState<PageState<TestExecution>>(emptyPage);
  const [verifications, setVerifications] = useState<PageState<FixVerification>>(emptyPage);
  const [refreshTick, setRefreshTick] = useState(0);

  // Track which tabs have been requested in the current incident/refresh cycle so
  // updating `loading` state never triggers effect cleanup and self-aborts fetches.
  const requestedTabsRef = useRef<Set<DetailTab>>(new Set());
  const loadedTabsRef = useRef<Set<DetailTab>>(new Set());
  const workflowAbortRef = useRef<AbortController | null>(null);
  const tabAbortRef = useRef<AbortController | null>(null);
  const execAbortRef = useRef<AbortController | null>(null);

  const validIncidentId = Boolean(incidentId && isValidUuid(incidentId));

  const fetchWorkflow = useCallback(
    async (signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId) return;
      setWorkflowLoading(true);
      setWorkflowError(null);
      try {
        const data = await getWorkflowStatus(projectId, incidentId, { signal });
        setWorkflow(data);
        setSelectedExecTestId((prev) => prev || data.latest_execution?.regression_test_id || '');
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setWorkflow(null);
        setWorkflowError(toErrorState(err, 'Incident'));
      } finally {
        if (!signal?.aborted) setWorkflowLoading(false);
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  // Reset tab caches when switching incident/project.
  useEffect(() => {
    workflowAbortRef.current?.abort();
    tabAbortRef.current?.abort();
    execAbortRef.current?.abort();
    requestedTabsRef.current.clear();
    loadedTabsRef.current.clear();
    setWorkflow(null);
    setWorkflowError(null);
    setInvestigations(emptyPage());
    setLogs(emptyPage());
    setTests(emptyPage());
    setTestStatusFilter('');
    setAllTestsForExec([]);
    setAllTestsLoaded(false);
    setAllTestsLoading(false);
    setSelectedExecTestId('');
    setExecutions(emptyPage());
    setVerifications(emptyPage());
  }, [projectId, incidentId]);

  useEffect(() => {
    if (!projectId || !incidentId || !validIncidentId) return;
    const controller = new AbortController();
    workflowAbortRef.current?.abort();
    workflowAbortRef.current = controller;
    void fetchWorkflow(controller.signal);
    return () => controller.abort();
  }, [fetchWorkflow, projectId, incidentId, validIncidentId, refreshTick]);

  // Lazy loaders per tab.
  const loadInvestigations = useCallback(
    async (offset: number, signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId) return;
      setInvestigations((p) => ({ ...p, loading: true, error: null, offset }));
      try {
        const res = await listIncidentInvestigations(
          projectId,
          incidentId,
          { limit: DEFAULT_LIMIT, offset },
          { signal },
        );
        loadedTabsRef.current.add('investigation');
        setInvestigations({
          items: res.items,
          total: res.total,
          offset,
          loading: false,
          loaded: true,
          error: null,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setInvestigations((p) => ({
          ...p,
          loading: false,
          loaded: true,
          error: toErrorState(err, 'Investigations'),
        }));
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  const loadLogs = useCallback(
    async (offset: number, signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId) return;
      setLogs((p) => ({ ...p, loading: true, error: null, offset }));
      try {
        const res = await listIncidentLogs(
          projectId,
          incidentId,
          { limit: DEFAULT_LIMIT, offset },
          { signal },
        );
        loadedTabsRef.current.add('logs');
        setLogs({
          items: res.items,
          total: res.total,
          offset,
          loading: false,
          loaded: true,
          error: null,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setLogs((p) => ({
          ...p,
          loading: false,
          loaded: true,
          error: toErrorState(err, 'Linked logs'),
        }));
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  const loadTests = useCallback(
    async (offset: number, status: RegressionTestStatus | '', signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId) return;
      setTests((p) => ({ ...p, loading: true, error: null, offset }));
      try {
        const res = await listIncidentRegressionTests(
          projectId,
          incidentId,
          { status: status || undefined, limit: DEFAULT_LIMIT, offset },
          { signal },
        );
        loadedTabsRef.current.add('tests');
        setTests({
          items: res.items,
          total: res.total,
          offset,
          loading: false,
          loaded: true,
          error: null,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setTests((p) => ({
          ...p,
          loading: false,
          loaded: true,
          error: toErrorState(err, 'Regression tests'),
        }));
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  const loadExecutions = useCallback(
    async (testId: string, offset: number, signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId || !testId) return;
      setExecutions((p) => ({ ...p, loading: true, error: null, offset }));
      try {
        const res = await listTestExecutions(
          projectId,
          incidentId,
          testId,
          { limit: DEFAULT_LIMIT, offset },
          { signal },
        );
        setExecutions({
          items: res.items,
          total: res.total,
          offset,
          loading: false,
          loaded: true,
          error: null,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setExecutions((p) => ({
          ...p,
          loading: false,
          loaded: true,
          error: toErrorState(err, 'Executions'),
        }));
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  const loadVerifications = useCallback(
    async (offset: number, signal?: AbortSignal) => {
      if (!projectId || !incidentId || !validIncidentId) return;
      setVerifications((p) => ({ ...p, loading: true, error: null, offset }));
      try {
        const res = await listIncidentVerifications(
          projectId,
          incidentId,
          { limit: DEFAULT_LIMIT, offset },
          { signal },
        );
        loadedTabsRef.current.add('verifications');
        setVerifications({
          items: res.items,
          total: res.total,
          offset,
          loading: false,
          loaded: true,
          error: null,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setVerifications((p) => ({
          ...p,
          loading: false,
          loaded: true,
          error: toErrorState(err, 'Verifications'),
        }));
      }
    },
    [projectId, incidentId, validIncidentId],
  );

  useEffect(() => {
    if (!workflow) return;
    if (activeTab === 'overview') return;
    if (requestedTabsRef.current.has(activeTab)) return;

    const controller = new AbortController();
    tabAbortRef.current?.abort();
    tabAbortRef.current = controller;
    requestedTabsRef.current.add(activeTab);

    if (activeTab === 'investigation') {
      void loadInvestigations(0, controller.signal);
    } else if (activeTab === 'logs') {
      void loadLogs(0, controller.signal);
    } else if (activeTab === 'tests') {
      void loadTests(0, testStatusFilter, controller.signal);
    } else if (activeTab === 'verifications') {
      void loadVerifications(0, controller.signal);
    } else if (activeTab === 'executions' && projectId && incidentId) {
      setAllTestsLoading(true);
      listIncidentRegressionTests(projectId, incidentId, { limit: 100 }, { signal: controller.signal })
        .then((res) => {
          loadedTabsRef.current.add('executions');
          setAllTestsForExec(res.items);
          setAllTestsLoaded(true);
          const preferred =
            selectedExecTestId ||
            workflow.latest_execution?.regression_test_id ||
            res.items[0]?.id ||
            '';
          if (preferred) {
            setSelectedExecTestId(preferred);
          }
        })
        .catch((err) => {
          if (err instanceof DOMException && err.name === 'AbortError') return;
          setAllTestsLoaded(true);
          setExecutions((p) => ({
            ...p,
            loading: false,
            loaded: true,
            error: toErrorState(err, 'Regression tests'),
          }));
        })
        .finally(() => {
          if (!controller.signal.aborted) setAllTestsLoading(false);
        });
    }

    return () => {
      controller.abort();
      // Only allow re-fetch if the tab never finished loading (e.g. StrictMode or tab switch mid-flight).
      if (!loadedTabsRef.current.has(activeTab)) {
        requestedTabsRef.current.delete(activeTab);
      }
    };
    // Intentionally excludes per-tab loading/loaded flags to prevent self-aborting in-flight requests.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, workflow, refreshTick, projectId, incidentId]);

  useEffect(() => {
    if (activeTab !== 'executions' || !selectedExecTestId || !workflow || !allTestsLoaded) return;
    const controller = new AbortController();
    execAbortRef.current?.abort();
    execAbortRef.current = controller;
    void loadExecutions(selectedExecTestId, 0, controller.signal);
    return () => controller.abort();
  }, [activeTab, selectedExecTestId, workflow, allTestsLoaded, loadExecutions]);

  const handleRefreshAll = () => {
    tabAbortRef.current?.abort();
    execAbortRef.current?.abort();
    requestedTabsRef.current.clear();
    loadedTabsRef.current.clear();
    setInvestigations(emptyPage());
    setLogs(emptyPage());
    setTests(emptyPage());
    setAllTestsForExec([]);
    setAllTestsLoaded(false);
    setAllTestsLoading(false);
    setExecutions(emptyPage());
    setVerifications(emptyPage());
    setRefreshTick((t) => t + 1);
  };

  if (!projectId) {
    return (
      <div className="space-y-5">
        <Link
          to="/incidents"
          className="inline-flex items-center gap-1.5 text-xs text-text-secondary hover:text-text-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Incidents
        </Link>
        <Panel>
          <PanelBody className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
            <div className="space-y-1">
              <h1 className="text-[13px] font-semibold text-text-primary">
                No active project configured
              </h1>
              <p className="text-xs text-text-secondary">
                Configure a valid project UUID in Settings before viewing incident details.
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
      </div>
    );
  }

  if (!validIncidentId) {
    return (
      <div className="space-y-5">
        <Link
          to="/incidents"
          className="inline-flex items-center gap-1.5 text-xs text-text-secondary hover:text-text-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to Incidents
        </Link>
        <ErrorCallout
          title="Invalid incident ID"
          detail={`"${incidentId ?? ''}" is not a valid UUID. No API request was sent.`}
        />
      </div>
    );
  }

  const tabs: { id: DetailTab; label: string; count?: number }[] = [
    { id: 'overview', label: 'Overview' },
    { id: 'investigation', label: 'Investigation', count: workflow?.investigation_count },
    { id: 'logs', label: 'Logs', count: workflow?.linked_log_count },
    { id: 'tests', label: 'Regression Tests', count: workflow?.regression_test_counts.total },
    { id: 'executions', label: 'Executions', count: workflow?.execution_count },
    { id: 'verifications', label: 'Verifications', count: workflow?.verification_count },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-2">
          <Link
            to="/incidents"
            className="inline-flex items-center gap-1.5 rounded text-xs text-text-secondary transition-colors hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Incidents
          </Link>

          {workflowLoading && !workflow ? (
            <div className="space-y-2" aria-hidden="true">
              <div className="h-7 w-72 max-w-full animate-pulse rounded bg-bg-elevated" />
              <div className="h-4 w-48 animate-pulse rounded bg-bg-elevated" />
            </div>
          ) : workflow ? (
            <>
              <h1 className="break-words text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
                {workflow.incident.title}
              </h1>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
                <SeverityBadge severity={workflow.incident.severity} />
                <IncidentStatusBadge status={workflow.incident_status} />
                <span className="text-border-strong" aria-hidden="true">
                  |
                </span>
                <span className="text-[11px] text-text-muted">Stage:</span>
                <WorkflowStageBadge stage={workflow.workflow_stage} />
                <span className="font-mono" title={workflow.incident.id}>
                  id:{shortId(workflow.incident.id)}
                </span>
                <span className="font-mono" title={workflow.incident.fingerprint}>
                  fp:{shortId(workflow.incident.fingerprint, 12)}
                </span>
                <span className="font-mono tabular-nums">
                  {workflow.incident.occurrence_count} events
                </span>
                <span
                  className="font-mono tabular-nums"
                  title={`First seen: ${formatUtcTimestamp(workflow.incident.first_seen)} · Last seen: ${formatUtcTimestamp(workflow.incident.last_seen)}`}
                >
                  last {formatRelativeTime(workflow.incident.last_seen)}
                </span>
              </div>
            </>
          ) : (
            <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
              Incident Detail
            </h1>
          )}
        </div>

        <Button
          size="sm"
          variant="secondary"
          loading={workflowLoading}
          onClick={handleRefreshAll}
          leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
        >
          Refresh
        </Button>
      </div>

      {workflowError && (
        <ErrorCallout
          title={workflowError.title}
          detail={workflowError.detail}
          onRetry={handleRefreshAll}
          retrying={workflowLoading}
        />
      )}

      {workflow && (
        <>
          {/* Tab Bar */}
          <div
            role="tablist"
            aria-label="Incident detail sections"
            className="flex gap-1 overflow-x-auto border-b border-border-subtle pb-px"
          >
            {tabs.map((tab) => {
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setActiveTab(tab.id)}
                  className={`relative inline-flex shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap px-3 py-2 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded-t-md ${
                    selected
                      ? 'text-text-primary'
                      : 'text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {tab.label}
                  {tab.count !== undefined && (
                    <span className="rounded bg-bg-elevated px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-text-muted">
                      {tab.count}
                    </span>
                  )}
                  {selected && (
                    <span
                      className="absolute bottom-0 left-0 right-0 h-[2px] bg-accent"
                      aria-hidden="true"
                    />
                  )}
                </button>
              );
            })}
          </div>

          {/* Active Tab Panel */}
          <div role="tabpanel">
            {activeTab === 'overview' && <OverviewTab workflow={workflow} />}

            {activeTab === 'investigation' && (
              <InvestigationTab
                items={investigations.items}
                total={investigations.total}
                limit={DEFAULT_LIMIT}
                offset={investigations.offset}
                loading={investigations.loading}
                error={investigations.error}
                onRetry={() => void loadInvestigations(investigations.offset)}
                onChangeOffset={(next) => void loadInvestigations(next)}
              />
            )}

            {activeTab === 'logs' && (
              <LogsTab
                items={logs.items}
                total={logs.total}
                limit={DEFAULT_LIMIT}
                offset={logs.offset}
                loading={logs.loading}
                error={logs.error}
                onRetry={() => void loadLogs(logs.offset)}
                onChangeOffset={(next) => void loadLogs(next)}
              />
            )}

            {activeTab === 'tests' && (
              <RegressionTestsTab
                items={tests.items}
                total={tests.total}
                limit={DEFAULT_LIMIT}
                offset={tests.offset}
                statusFilter={testStatusFilter}
                loading={tests.loading}
                error={tests.error}
                onChangeStatus={(next) => {
                  setTestStatusFilter(next);
                  requestedTabsRef.current.add('tests');
                  void loadTests(0, next);
                }}
                onRetry={() => void loadTests(tests.offset, testStatusFilter)}
                onChangeOffset={(next) => void loadTests(next, testStatusFilter)}
              />
            )}

            {activeTab === 'executions' && (
              <ExecutionsTab
                tests={allTestsForExec}
                selectedTestId={selectedExecTestId}
                onSelectTest={(id) => {
                  setSelectedExecTestId(id);
                }}
                items={executions.items}
                total={executions.total}
                limit={DEFAULT_LIMIT}
                offset={executions.offset}
                loading={executions.loading}
                testsLoading={allTestsLoading}
                error={executions.error}
                onRetry={() => {
                  if (selectedExecTestId) {
                    void loadExecutions(selectedExecTestId, executions.offset);
                  } else {
                    handleRefreshAll();
                  }
                }}
                onChangeOffset={(next) => {
                  if (selectedExecTestId) {
                    void loadExecutions(selectedExecTestId, next);
                  }
                }}
              />
            )}

            {activeTab === 'verifications' && (
              <VerificationsTab
                items={verifications.items}
                total={verifications.total}
                limit={DEFAULT_LIMIT}
                offset={verifications.offset}
                loading={verifications.loading}
                error={verifications.error}
                onRetry={() => void loadVerifications(verifications.offset)}
                onChangeOffset={(next) => void loadVerifications(next)}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
