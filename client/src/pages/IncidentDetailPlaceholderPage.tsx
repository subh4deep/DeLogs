import { Link, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Panel, PanelBody, PanelHeader } from '../components/ui/Panel';

export function IncidentDetailPlaceholderPage() {
  const { incidentId } = useParams<{ incidentId: string }>();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Link
            to="/incidents"
            className="inline-flex items-center gap-1.5 text-xs text-text-secondary transition-colors hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70 rounded"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Incidents
          </Link>
          <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
            Incident Detail
          </h1>
          {incidentId && (
            <p className="font-mono text-xs text-text-muted">{incidentId}</p>
          )}
        </div>
        <Badge variant="neutral">Pending Step 4</Badge>
      </div>

      <Panel>
        <PanelHeader
          title="Incident detail workspace not yet implemented"
          description="Planned for Milestone 11 Steps 4–5."
        />
        <PanelBody className="space-y-3 text-xs leading-5 text-text-secondary">
          <p>
            Linked logs, AI investigation results, workflow stage stepper, human regression test
            approval, isolated sandbox execution, and deterministic fix verification reports will
            be rendered here in the next milestone steps.
          </p>
          <Link to="/incidents">
            <Button
              size="sm"
              variant="secondary"
              leftIcon={<ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />}
            >
              Return to Incidents Queue
            </Button>
          </Link>
        </PanelBody>
      </Panel>
    </div>
  );
}
