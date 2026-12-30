import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useProject } from '../app/projectContext';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Panel, PanelBody, PanelHeader } from '../components/ui/Panel';

interface SectionPlaceholderPageProps {
  title: string;
  description: string;
  endpointHint: string;
  nextStepNote: string;
}

export function SectionPlaceholderPage({
  title,
  description,
  endpointHint,
  nextStepNote,
}: SectionPlaceholderPageProps) {
  const { projectId } = useProject();

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 className="text-xl font-semibold leading-7 tracking-[-0.02em] text-text-primary">
            {title}
          </h1>
          <p className="text-[13px] text-text-secondary">{description}</p>
        </div>
        <Badge variant="accent">Shell ready</Badge>
      </div>

      {!projectId && (
        <Panel surface="inset">
          <PanelBody className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div className="space-y-0.5">
              <p className="text-[13px] font-medium text-text-primary">
                No active project UUID configured
              </p>
              <p className="text-xs text-text-secondary">
                Configure a project UUID in Settings before loading project-scoped backend data.
              </p>
            </div>
            <Link to="/settings">
              <Button
                size="sm"
                variant="primary"
                leftIcon={<ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                Open Settings
              </Button>
            </Link>
          </PanelBody>
        </Panel>
      )}

      <Panel>
        <PanelHeader title="Workspace module pending" description={nextStepNote} />
        <PanelBody className="space-y-2 text-xs text-text-secondary">
          <p>
            The backend contract for this section is implemented and ready to connect:
          </p>
          <code className="inline-block rounded-md border border-border-default bg-bg-inset px-2.5 py-1 text-[11px] text-text-primary">
            {endpointHint}
          </code>
        </PanelBody>
      </Panel>
    </div>
  );
}
