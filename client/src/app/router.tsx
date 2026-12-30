import { Route, Routes } from 'react-router-dom';
import { DashboardPage } from '../pages/DashboardPage';
import { IncidentDetailPlaceholderPage } from '../pages/IncidentDetailPlaceholderPage';
import { IncidentsPage } from '../pages/IncidentsPage';
import { NotFoundPage } from '../pages/NotFoundPage';
import { SectionPlaceholderPage } from '../pages/SectionPlaceholderPage';
import { SettingsPage } from '../pages/SettingsPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route path="/incidents" element={<IncidentsPage />} />
      <Route
        path="/incidents/:incidentId"
        element={<IncidentDetailPlaceholderPage />}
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
