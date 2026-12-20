import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Database,
  FileSearch,
  RefreshCw,
  Server,
  Sparkles,
} from 'lucide-react';
import { StatusCard } from '../components/StatusCard';
import { API_BASE_URL, fetchHealthStatus } from '../services/healthService';
import type { ConnectionState, DatabaseStatus, HealthResponse } from '../types/health';

function getDatabaseDisplay(
  connection: ConnectionState,
  database?: DatabaseStatus,
): { value: string; detail: string; tone: 'ok' | 'warning' | 'error' | 'neutral' } {
  if (connection === 'checking') {
    return {
      value: 'Checking…',
      detail: 'Waiting for backend health response.',
      tone: 'neutral',
    };
  }

  if (connection === 'error') {
    return {
      value: 'Unknown',
      detail: 'Backend API must be reachable to inspect database connectivity.',
      tone: 'neutral',
    };
  }

  if (database === 'connected') {
    return {
      value: 'Connected',
      detail: 'PostgreSQL responded to connectivity check.',
      tone: 'ok',
    };
  }

  if (database === 'unavailable') {
    return {
      value: 'Unavailable',
      detail: 'DATABASE_URL is set, but PostgreSQL is not reachable.',
      tone: 'warning',
    };
  }

  return {
    value: 'Not configured',
    detail: 'Set DATABASE_URL in server/.env to connect PostgreSQL.',
    tone: 'warning',
  };
}

export function DashboardPage() {
  const [connection, setConnection] = useState<ConnectionState>('checking');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const checkHealth = useCallback(async (signal?: AbortSignal) => {
    setConnection('checking');
    setErrorMessage(null);

    try {
      const data = await fetchHealthStatus(signal);
      setHealth(data);
      setConnection('connected');
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      setHealth(null);
      setConnection('error');
      setErrorMessage(
        err instanceof Error ? err.message : 'Unable to reach backend API.',
      );
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void checkHealth(controller.signal);
    return () => controller.abort();
  }, [checkHealth]);

  const apiDisplay =
    connection === 'checking'
      ? {
          value: 'Checking…',
          detail: `Requesting ${API_BASE_URL}/health`,
          tone: 'neutral' as const,
        }
      : connection === 'connected' && health
        ? {
            value: 'Reachable',
            detail: `${health.service} (${health.environment}) · v${health.version}`,
            tone: 'ok' as const,
          }
        : {
            value: 'Unreachable',
            detail: errorMessage ?? `Could not reach ${API_BASE_URL}/health`,
            tone: 'error' as const,
          };

  const dbDisplay = getDatabaseDisplay(connection, health?.database);

  return (
    <div className="space-y-10">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/40 p-8">
        <div className="flex flex-col justify-between gap-6 md:flex-row md:items-start">
          <div className="max-w-2xl space-y-3">
            <p className="text-xs font-medium uppercase tracking-widest text-sky-400">
              Project Foundation
            </p>
            <h1 className="text-3xl font-semibold tracking-tight text-slate-50">
              Production incident investigation workspace
            </h1>
            <p className="text-sm leading-relaxed text-slate-400">
              DeLogs is initialized with a React + TypeScript frontend and a FastAPI +
              SQLAlchemy backend. Log ingestion, incident storage, and AI investigation
              workflows have not been implemented yet.
            </p>
          </div>

          <button
            type="button"
            onClick={() => void checkHealth()}
            disabled={connection === 'checking'}
            className="inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-4 py-2 text-sm font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${connection === 'checking' ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            Refresh status
          </button>
        </div>
      </section>

      <section className="space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">Environment status</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <StatusCard
            icon={<Server className="h-4 w-4" />}
            label="Backend API"
            value={apiDisplay.value}
            detail={apiDisplay.detail}
            tone={apiDisplay.tone}
          />
          <StatusCard
            icon={<Database className="h-4 w-4" />}
            label="PostgreSQL"
            value={dbDisplay.value}
            detail={dbDisplay.detail}
            tone={dbDisplay.tone}
          />
          <StatusCard
            icon={<Activity className="h-4 w-4" />}
            label="Incidents"
            value="No data"
            detail="Incident ingestion and tracking are not configured in this phase."
            tone="neutral"
          />
        </div>
      </section>

      <section className="space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">Planned modules</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/20 p-5">
            <div className="mb-2 flex items-center gap-2 text-slate-300">
              <FileSearch className="h-4 w-4 text-slate-500" aria-hidden="true" />
              <span className="text-sm font-medium">Log ingestion & connectors</span>
            </div>
            <p className="text-sm text-slate-500">
              Not yet implemented. Will be added after the foundation is verified.
            </p>
          </div>

          <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/20 p-5">
            <div className="mb-2 flex items-center gap-2 text-slate-300">
              <Sparkles className="h-4 w-4 text-slate-500" aria-hidden="true" />
              <span className="text-sm font-medium">AI root-cause analysis</span>
            </div>
            <p className="text-sm text-slate-500">
              Not yet implemented. No AI providers or credentials are configured.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
