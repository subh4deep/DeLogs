import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import {
  Activity,
  ChevronRight,
  FolderGit2,
  LayoutDashboard,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ScrollText,
  Settings,
  X,
} from 'lucide-react';
import { useHealth } from '../app/healthContext';
import { useProject } from '../app/projectContext';
import { BrandMark } from '../components/BrandMark';

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/incidents', label: 'Incidents', icon: Activity },
  { to: '/logs', label: 'Logs', icon: ScrollText },
  { to: '/repository', label: 'Repository', icon: FolderGit2 },
  { to: '/settings', label: 'Settings', icon: Settings },
];

const ROUTE_TITLES: Record<string, string> = {
  '/': 'Overview',
  '/incidents': 'Incidents',
  '/logs': 'Logs',
  '/repository': 'Repository',
  '/settings': 'Settings',
};

const SIDEBAR_STORAGE_KEY = 'delogs.sidebar_collapsed';

function readInitialCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

function truncateUuid(id: string): string {
  return `${id.slice(0, 8)}…${id.slice(-4)}`;
}

interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const location = useLocation();
  const { projectId } = useProject();
  const { connection, health } = useHealth();
  const [collapsed, setCollapsed] = useState(readInitialCollapsed);
  const [mobileOpen, setMobileOpen] = useState(false);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage write failures.
      }
      return next;
    });
  };

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mobileOpen]);

  const currentLabel =
    ROUTE_TITLES[location.pathname] ??
    (location.pathname.startsWith('/incidents/') ? 'Incident Detail' : 'Not Found');

  const healthMeta =
    connection === 'checking'
      ? { dot: 'bg-text-muted animate-pulse', label: 'Checking API' }
      : connection === 'connected' && health?.database === 'connected'
        ? { dot: 'bg-success', label: 'API · DB Connected' }
        : connection === 'connected'
          ? { dot: 'bg-medium', label: `API · DB ${health?.database ?? 'unknown'}` }
          : { dot: 'bg-critical', label: 'API Unreachable' };

  const renderNavLinks = (isCompact: boolean) => (
    <nav aria-label="Primary navigation" className="flex flex-1 flex-col gap-0.5 p-2">
      {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          title={isCompact ? label : undefined}
          className={({ isActive }) =>
            `group relative flex h-9 items-center rounded-md text-[13px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
              isCompact ? 'justify-center px-0' : 'gap-2.5 px-2.5'
            } ${
              isActive
                ? 'bg-accent-wash text-text-primary'
                : 'text-text-secondary hover:bg-bg-elevated hover:text-text-primary'
            }`
          }
        >
          {({ isActive }) => (
            <>
              {isActive && (
                <span
                  className="absolute left-0 top-1.5 bottom-1.5 w-[2px] rounded-full bg-accent"
                  aria-hidden="true"
                />
              )}
              <Icon
                className={`h-4 w-4 shrink-0 ${
                  isActive
                    ? 'text-accent'
                    : 'text-text-muted group-hover:text-text-secondary'
                }`}
                aria-hidden="true"
              />
              {!isCompact && <span className="truncate">{label}</span>}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-screen w-full overflow-x-hidden bg-bg-canvas text-text-primary">
      {/* Desktop collapsible sidebar */}
      <aside
        className={`hidden shrink-0 flex-col border-r border-border-subtle bg-bg-surface transition-[width] duration-150 lg:flex ${
          collapsed ? 'w-14' : 'w-56'
        }`}
      >
        <div
          className={`flex h-12 shrink-0 items-center border-b border-border-subtle ${
            collapsed ? 'justify-center px-2' : 'justify-between px-3'
          }`}
        >
          <Link
            to="/"
            className="min-w-0 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
            aria-label="DeLogs Overview"
          >
            <BrandMark compact={collapsed} />
          </Link>
        </div>

        {renderNavLinks(collapsed)}

        <div className="border-t border-border-subtle p-2">
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
            className={`flex h-8 w-full cursor-pointer items-center rounded-md text-xs text-text-muted transition-colors hover:bg-bg-elevated hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 ${
              collapsed ? 'justify-center px-0' : 'gap-2 px-2.5'
            }`}
          >
            {collapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <>
                <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
                <span>Collapse</span>
              </>
            )}
          </button>
        </div>
      </aside>

      {/* Mobile slide-over navigation */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div
            className="fixed inset-0 bg-black/70"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex h-full w-64 max-w-[82vw] flex-col border-r border-border-default bg-bg-surface">
            <div className="flex h-12 items-center justify-between border-b border-border-subtle px-3">
              <Link
                to="/"
                onClick={() => setMobileOpen(false)}
                className="min-w-0 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
              >
                <BrandMark />
              </Link>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation menu"
                className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-md text-text-secondary hover:bg-bg-elevated hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            {renderNavLinks(false)}
          </aside>
        </div>
      )}

      {/* Main workspace column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border-subtle bg-bg-elevated px-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-md text-text-secondary hover:bg-bg-surface hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 lg:hidden"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>

            <div className="flex min-w-0 items-center gap-1.5 text-[13px]">
              <span className="hidden text-text-muted sm:inline">DeLogs</span>
              <ChevronRight className="hidden h-3.5 w-3.5 text-text-muted sm:inline" aria-hidden="true" />
              <span className="truncate font-medium text-text-primary">{currentLabel}</span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Link
              to="/settings"
              title={
                projectId
                  ? `Active project UUID: ${projectId} (click to change)`
                  : 'No project configured (click to configure)'
              }
              className="hidden h-7 items-center gap-1.5 rounded-md border border-border-default bg-bg-inset px-2 font-mono text-[11px] text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 sm:inline-flex"
            >
              <span className="text-text-muted">proj</span>
              <span>{projectId ? truncateUuid(projectId) : 'unconfigured'}</span>
            </Link>

            <Link
              to="/settings"
              title={healthMeta.label}
              aria-label={`Backend status: ${healthMeta.label}`}
              className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border-default bg-bg-inset px-2 text-[11px] font-medium text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70"
            >
              <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${healthMeta.dot}`} aria-hidden="true" />
              <span className="hidden whitespace-nowrap md:inline">{healthMeta.label}</span>
            </Link>
          </div>
        </header>

        <main className="w-full flex-1">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-5 sm:px-6 sm:py-6">
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
