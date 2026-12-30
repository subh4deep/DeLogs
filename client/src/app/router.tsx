import { Route, Routes } from 'react-router-dom';
import { DashboardPage } from '../pages/DashboardPage';
import { NotFoundPage } from '../pages/NotFoundPage';
import { SectionPlaceholderPage } from '../pages/SectionPlaceholderPage';
import { SettingsPage } from '../pages/SettingsPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route
        path="/incidents"
        element={
          <SectionPlaceholderPage
            title="Incidents"
            description="Review detected incidents, workflow stages, investigations, regression tests, and sandbox verification reports."
            endpointHint="GET /api/v1/projects/{project_id}/incidents"
            nextStepNote="Incident queue and detail views will be implemented in Milestone 11 Steps 3–5."
          />
        }
      />
      <Route
        path="/logs"
        element={
          <SectionPlaceholderPage
            title="Logs"
            description="Explore project log events and ingest single or batched logs."
            endpointHint="GET /api/v1/projects/{project_id}/logs"
            nextStepNote="Logs explorer and ingestion forms will be implemented in Milestone 11 Step 6."
          />
        }
      />
      <Route
        path="/repository"
        element={
          <SectionPlaceholderPage
            title="Repository"
            description="Manage the connected read-only GitHub repository and browse source context files."
            endpointHint="GET /api/v1/projects/{project_id}/github/repository"
            nextStepNote="Repository management and read-only tree/file viewer will be implemented in Milestone 11 Step 6."
          />
        }
      />
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
