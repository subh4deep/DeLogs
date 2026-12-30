import { Link } from 'react-router-dom';
import { ArrowRight, Database, RefreshCw, Server } from 'lucide-react';
import { useHealth } from '../app/healthContext';
import { useProject } from '../app/projectContext';
import { Badge, type BadgeVariant } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { ErrorCallout } from '../components/ui/ErrorCallout';
import { Panel, PanelBody, PanelHeader } from '../components/ui/Panel';
import { API_BASE_URL } from '../services/apiClient';

export function DashboardPage() {
  const { connection, health, errorMessage, refresh } = useHealth();
  const { projectId } = useProject();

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
        ? {
            label: 'Unknown',
            variant: 'neutral',
            detail: 'Reachable backend API required.',
          }
        : health?.database === 'connected'
          ? {
              label: 'Connected',
              variant: 'success',
              detail: 'PostgreSQL responded to SELECT 1 check.',
            }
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

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
            Overview
          </h1>
          <p className="text-[13px] text-text-secondary">
            From incident to insight. Workspace shell connected to the live DeLogs backend health
            endpoint.
          </p>
        </div>

        <Button
          size="sm"
          variant="secondary"
          loading={connection === 'checking'}
          onClick={() => void refresh()}
          leftIcon={<RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
        >
          Refresh status
        </Button>
      </div>

      {connection === 'error' && (
        <ErrorCallout
          title="Unable to reach backend API"
          detail={errorMessage ?? `Could not reach ${API_BASE_URL}/health.`}
          onRetry={() => void refresh()}
        />
      )}

      <div className="grid gap-3 md:grid-cols-3">
        <Panel>
          <PanelBody className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                <Server className="h-3.5 w-3.5" aria-hidden="true" />
                Backend API
              </span>
              <Badge variant={apiBadge.variant} dot>
                {apiBadge.label}
              </Badge>
            </div>
            <p className="text-xs text-text-secondary">{apiBadge.detail}</p>
          </PanelBody>
        </Panel>

        <Panel>
          <PanelBody className="space-y-2.5">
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
          </PanelBody>
        </Panel>

        <Panel>
          <PanelBody className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium uppercase tracking-[0.04em] text-text-muted">
                Active Project
              </span>
              <Badge variant={projectId ? 'accent' : 'neutral'} dot>
                {projectId ? 'Set' : 'Unconfigured'}
              </Badge>
            </div>
            <p className="truncate font-mono text-xs text-text-secondary">
              {projectId ?? 'No project UUID selected'}
            </p>
          </PanelBody>
        </Panel>
      </div>

      <Panel>
        <PanelHeader
          title="Next in Milestone 11"
          description="Incident queues, log streams, workflow execution, and repository views will wire into the existing FastAPI endpoints."
          actions={
            <Link to="/settings">
              <Button
                size="sm"
                variant="primary"
                leftIcon={<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                Configure project
              </Button>
            </Link>
          }
        />
        <PanelBody className="text-xs leading-5 text-text-secondary">
          Log ingestion, incident grouping, AI investigation, GitHub source context, regression test
          generation, isolated Docker execution, and deterministic fix verification APIs are live on
          the backend. Use <strong className="font-medium text-text-primary">Settings</strong> to
          configure your active project UUID ahead of the incident queue step.
        </PanelBody>
      </Panel>
    </div>
  );
}
