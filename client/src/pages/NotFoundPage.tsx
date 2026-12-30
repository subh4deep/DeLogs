import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Button } from '../components/ui/Button';
import { Panel, PanelBody } from '../components/ui/Panel';

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-lg py-10">
      <Panel>
        <PanelBody className="space-y-4 text-center">
          <p className="font-mono text-xs font-medium text-accent">404</p>
          <div className="space-y-1">
            <h1 className="text-lg font-semibold text-text-primary">Page not found</h1>
            <p className="text-[13px] text-text-secondary">
              The route you requested does not exist in this DeLogs workspace.
            </p>
          </div>
          <div className="flex justify-center">
            <Link to="/">
              <Button
                variant="secondary"
                size="sm"
                leftIcon={<ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />}
              >
                Back to Overview
              </Button>
            </Link>
          </div>
        </PanelBody>
      </Panel>
    </div>
  );
}
