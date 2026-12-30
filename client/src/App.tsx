import { BrowserRouter } from 'react-router-dom';
import { HealthProvider } from './app/healthContext';
import { ProjectProvider } from './app/projectContext';
import { AppRoutes } from './app/router';
import { AppShell } from './layouts/AppShell';

export function App() {
  return (
    <BrowserRouter>
      <ProjectProvider>
        <HealthProvider>
          <AppShell>
            <AppRoutes />
          </AppShell>
        </HealthProvider>
      </ProjectProvider>
    </BrowserRouter>
  );
}

export default App;
