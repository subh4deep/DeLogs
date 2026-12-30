import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

const STORAGE_KEY = 'delogs.active_project_id';
const UUID_REGEX =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type ProjectIdSource = 'localStorage' | 'env' | 'none';

export function isValidUuid(value: string): boolean {
  return UUID_REGEX.test(value.trim());
}

function readInitialProject(): { projectId: string | null; source: ProjectIdSource } {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)?.trim();
    if (stored && isValidUuid(stored)) {
      return { projectId: stored.toLowerCase(), source: 'localStorage' };
    }
  } catch {
    // Ignore storage access failures in restricted browser contexts.
  }

  const envValue = (import.meta.env.VITE_DEFAULT_PROJECT_ID as string | undefined)?.trim();
  if (envValue && isValidUuid(envValue)) {
    return { projectId: envValue.toLowerCase(), source: 'env' };
  }

  return { projectId: null, source: 'none' };
}

export type SetProjectResult =
  | { ok: true; value: string }
  | { ok: false; error: string };

interface ProjectContextValue {
  projectId: string | null;
  source: ProjectIdSource;
  setProjectId: (rawValue: string) => SetProjectResult;
  clearProjectId: () => void;
}

const ProjectContext = createContext<ProjectContextValue | null>(null);

export function ProjectProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(readInitialProject);

  const setProjectId = useCallback((rawValue: string): SetProjectResult => {
    const trimmed = rawValue.trim();
    if (!trimmed) {
      return { ok: false, error: 'Enter a valid UUID before saving.' };
    }
    if (!isValidUuid(trimmed)) {
      return {
        ok: false,
        error: 'Invalid UUID format. Expected 8-4-4-4-12 hexadecimal characters.',
      };
    }

    const normalized = trimmed.toLowerCase();
    try {
      window.localStorage.setItem(STORAGE_KEY, normalized);
    } catch {
      // Still update in-memory state if storage is unavailable.
    }
    setState({ projectId: normalized, source: 'localStorage' });
    return { ok: true, value: normalized };
  }, []);

  const clearProjectId = useCallback(() => {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage access failures.
    }
    setState({ projectId: null, source: 'none' });
  }, []);

  const value = useMemo<ProjectContextValue>(
    () => ({
      projectId: state.projectId,
      source: state.source,
      setProjectId,
      clearProjectId,
    }),
    [state.projectId, state.source, setProjectId, clearProjectId],
  );

  return <ProjectContext.Provider value={value}>{children}</ProjectContext.Provider>;
}

export function useProject(): ProjectContextValue {
  const ctx = useContext(ProjectContext);
  if (!ctx) {
    throw new Error('useProject must be used within a ProjectProvider.');
  }
  return ctx;
}
