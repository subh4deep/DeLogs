import { useEffect, useState, type FormEvent } from 'react';
import { Check, Database, RefreshCw, Server, ShieldAlert, Trash2 } from 'lucide-react';
import { useHealth } from '../app/healthContext';
import { useProject } from '../app/projectContext';
import { Badge, type BadgeVariant } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { ErrorCallout } from '../components/ui/ErrorCallout';
import { Panel, PanelBody, PanelHeader } from '../components/ui/Panel';
import { API_BASE_URL } from '../services/apiClient';

function getDatabaseBadge(
  connection: string,
  database?: string,
): { label: string; variant: BadgeVariant; detail: string } {
  if (connection === 'checking') {
    return {
      label: 'Checking…',
      variant: 'neutral',
      detail: 'Waiting for live /health response.',
    };
  }
  if (connection === 'error') {
    return {
      label: 'Unknown',
      variant: 'neutral',
      detail: 'Backend API must be reachable to inspect PostgreSQL status.',
    };
  }
  if (database === 'connected') {
    return {
      label: 'Connected',
      variant: 'success',
      detail: 'PostgreSQL responded to the backend connectivity check.',
    };
  }
  if (database === 'unavailable') {
    return {
      label: 'Unavailable',
      variant: 'medium',
      detail: 'DATABASE_URL is configured, but PostgreSQL is unreachable.',
    };
  }
  return {
    label: 'Unconfigured',
    variant: 'medium',
    detail: 'Set DATABASE_URL in server/.env to connect PostgreSQL.',
  };
}

export function SettingsPage() {
  const { projectId, source, setProjectId, clearProjectId } = useProject();
  const { connection, health, errorMessage, lastCheckedAt, refresh } = useHealth();

  const [inputValue, setInputValue] = useState(projectId ?? '');
  const [formError, setFormError] = useState<string | null>(null);
  const [savedFeedback, setSavedFeedback] = useState(false);

  useEffect(() => {
    setInputValue(projectId ?? '');
  }, [projectId]);

  const handleSave = (event: FormEvent) => {
    event.preventDefault();
    setSavedFeedback(false);
    const result = setProjectId(inputValue);
    if (!result.ok) {
      setFormError(result.error);
      return;
    }
    setFormError(null);
    setSavedFeedback(true);
  };

  const handleClear = () => {
    clearProjectId();
    setInputValue('');
    setFormError(null);
    setSavedFeedback(false);
  };

  const apiBadge: { label: string; variant: BadgeVariant; detail: string } =
    connection === 'checking'
      ? {
          label: 'Checking…',
          variant: 'neutral',
          detail: `Requesting ${API_BASE_URL}/health`,
        }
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

  const dbBadge = getDatabaseBadge(connection, health?.database);

  return (
    <div className="space-y-5">
      <div className="space-y-1">
        <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
          Settings
        </h1>
        <p className="text-[13px] text-text-secondary">
          Configure the active workspace project UUID and inspect live backend connectivity.
        </p>
      </div>

      {/* Active Project UUID */}
      <Panel>
        <PanelHeader
          title="Active Project"
          description="Select the project UUID used to scope incident, log, workflow, and repository API calls."
          actions={
            projectId ? (
              <Badge variant="accent" dot>
                {source === 'env' ? 'From env' : 'Saved locally'}
              </Badge>
            ) : (
              <Badge variant="neutral" dot>
                Unconfigured
              </Badge>
            )
          }
        />
        <PanelBody className="space-y-4">
          <form onSubmit={handleSave} className="space-y-3" noValidate>
            <div className="space-y-1.5">
              <label
                htmlFor="active-project-uuid"
                className="block text-xs font-medium text-text-secondary"
              >
                Project UUID
              </label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  id="active-project-uuid"
                  type="text"
                  value={inputValue}
                  onChange={(e) => {
                    setInputValue(e.target.value);
                    setFormError(null);
                    setSavedFeedback(false);
                  }}
                  placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                  spellCheck={false}
                  autoComplete="off"
                  className="h-9 w-full flex-1 rounded-md border border-border-default bg-bg-inset px-3 font-mono text-xs text-text-primary placeholder:text-text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
                />
                <div className="flex shrink-0 items-center gap-2">
                  <Button type="submit" variant="primary" size="md">
                    {projectId ? 'Update project' : 'Save project'}
                  </Button>
                  {projectId && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="md"
                      onClick={handleClear}
                      leftIcon={<Trash2 className="h-3.5 w-3.5" aria-hidden="true" />}
                    >
                      Clear
                    </Button>
                  )}
                </div>
              </div>
            </div>

            {formError && (
              <ErrorCallout title="Invalid Project UUID" detail={formError} tone="warning" />
            )}

            {savedFeedback && projectId && (
              <p className="inline-flex items-center gap-1.5 text-xs text-success" role="status">
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  Saved locally as{' '}
                  <span className="font-mono text-text-primary">{projectId}</span>.
                </span>
              </p>
            )}
          </form>

          <p className="text-xs leading-5 text-text-muted">
            Validation checks UUID format only and persists your selection in browser{' '}
            <code className="text-text-secondary">localStorage</code>. DeLogs does not yet expose a
            project listing API, so saving a UUID does not verify that the project exists in
            PostgreSQL. Optionally set{' '}
            <code className="text-text-secondary">VITE_DEFAULT_PROJECT_ID</code> in{' '}
            <code className="text-text-secondary">client/.env</code>.
          </p>
        </PanelBody>
      </Panel>

      {/* Live Backend & Database Health */}
      <Panel>
        <PanelHeader
          title="Backend Connectivity"
          description="Live status fetched directly from the FastAPI /health endpoint."
          actions={
            <Button
              size="sm"
              variant="secondary"
              loading={connection === 'checking'}
              onClick={() => void refresh()}
              leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
            >
              Refresh
            </Button>
          }
        />
        <PanelBody className="space-y-4">
          {connection === 'error' && (
            <ErrorCallout
              title="Backend API unreachable"
              detail={errorMessage ?? `Could not connect to ${API_BASE_URL}/health.`}
              onRetry={() => void refresh()}
              retrying={false}
            />
          )}

          <div className="grid gap-3 md:grid-cols-2">
            <div className="flex flex-col gap-2.5 rounded-md border border-border-subtle bg-bg-inset p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                  <Server className="h-3.5 w-3.5" aria-hidden="true" />
                  API Service
                </span>
                <Badge variant={apiBadge.variant} dot>
                  {apiBadge.label}
                </Badge>
              </div>
              <p className="text-xs text-text-secondary">{apiBadge.detail}</p>
            </div>

            <div className="flex flex-col gap-2.5 rounded-md border border-border-subtle bg-bg-inset p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                  <Database className="h-3.5 w-3.5" aria-hidden="true" />
                  PostgreSQL
                </span>
                <Badge variant={dbBadge.variant} dot>
                  {dbBadge.label}
                </Badge>
              </div>
              <p className="text-xs text-text-secondary">{dbBadge.detail}</p>
            </div>
          </div>

          <div className="flex flex-col gap-2 border-t border-border-subtle pt-3 text-xs sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-center gap-2">
              <span className="shrink-0 text-text-muted">API Base URL</span>
              <code className="truncate rounded border border-border-default bg-bg-inset px-1.5 py-0.5 text-[11px] text-text-primary">
                {API_BASE_URL}
              </code>
            </div>
            <span className="shrink-0 font-mono text-[11px] tabular-nums text-text-muted">
              {lastCheckedAt
                ? `Checked ${lastCheckedAt.toLocaleTimeString()}`
                : 'Not yet checked'}
            </span>
          </div>
        </PanelBody>
      </Panel>

      {/* Honest Auth Notice */}
      <Panel surface="inset">
        <PanelBody className="flex items-start gap-3">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-medium" aria-hidden="true" />
          <div className="space-y-1">
            <h2 className="text-[13px] font-semibold text-text-primary">
              Authentication not yet implemented
            </h2>
            <p className="text-xs leading-5 text-text-secondary">
              This workspace currently operates without user login or token-based authorization.
              Do not expose this instance directly to untrusted networks. GitHub tokens and LLM
              API keys remain strictly server-side in <code className="text-text-primary">server/.env</code>.
            </p>
          </div>
        </PanelBody>
      </Panel>
    </div>
  );
}
