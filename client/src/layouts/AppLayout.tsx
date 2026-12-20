import type { ReactNode } from 'react';
import { BrandMark } from '../components/BrandMark';

interface AppLayoutProps {
  children: ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <BrandMark />
          <span className="rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-xs font-medium text-slate-400">
            Foundation · v0.1.0
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-10">{children}</main>

      <footer className="border-t border-slate-900">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-6 text-xs text-slate-500">
          <span>DeLogs — AI Production Incident Investigator</span>
          <span>No data sources connected</span>
        </div>
      </footer>
    </div>
  );
}
