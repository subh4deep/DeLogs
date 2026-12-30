import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { fetchHealthStatus } from '../services/healthService';
import type { ConnectionState, HealthResponse } from '../types/health';

interface HealthContextValue {
  connection: ConnectionState;
  health: HealthResponse | null;
  errorMessage: string | null;
  lastCheckedAt: Date | null;
  refresh: () => Promise<void>;
}

const HealthContext = createContext<HealthContextValue | null>(null);

export function HealthProvider({ children }: { children: ReactNode }) {
  const [connection, setConnection] = useState<ConnectionState>('checking');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<Date | null>(null);

  const checkHealth = useCallback(async (signal?: AbortSignal) => {
    setConnection('checking');
    setErrorMessage(null);

    try {
      const data = await fetchHealthStatus(signal);
      setHealth(data);
      setConnection('connected');
      setLastCheckedAt(new Date());
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      setHealth(null);
      setConnection('error');
      setLastCheckedAt(new Date());
      setErrorMessage(
        err instanceof Error ? err.message : 'Unable to reach the DeLogs API server.',
      );
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void checkHealth(controller.signal);
    return () => controller.abort();
  }, [checkHealth]);

  const refresh = useCallback(async () => {
    await checkHealth();
  }, [checkHealth]);

  const value = useMemo<HealthContextValue>(
    () => ({ connection, health, errorMessage, lastCheckedAt, refresh }),
    [connection, health, errorMessage, lastCheckedAt, refresh],
  );

  return <HealthContext.Provider value={value}>{children}</HealthContext.Provider>;
}

export function useHealth(): HealthContextValue {
  const ctx = useContext(HealthContext);
  if (!ctx) {
    throw new Error('useHealth must be used within a HealthProvider.');
  }
  return ctx;
}
