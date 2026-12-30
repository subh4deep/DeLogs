import type {
  LogLevel,
  RegressionTestStatus,
  TestExecutionStatus,
  VerificationStatus,
  WorkflowStage,
} from '../../types/enums';
import { Badge, type BadgeVariant } from '../ui/Badge';

const workflowVariant: Record<WorkflowStage, BadgeVariant> = {
  DETECTED: 'neutral',
  INVESTIGATED: 'low',
  AWAITING_TEST_APPROVAL: 'medium',
  READY_FOR_EXECUTION: 'accent',
  EXECUTED: 'low',
  VERIFIED: 'success',
  NOT_VERIFIED: 'critical',
  INCONCLUSIVE: 'medium',
};

const logLevelVariant: Record<LogLevel, BadgeVariant> = {
  INFO: 'low',
  WARNING: 'medium',
  ERROR: 'critical',
  CRITICAL: 'critical',
};

const testStatusVariant: Record<RegressionTestStatus, BadgeVariant> = {
  GENERATED: 'medium',
  APPROVED: 'success',
  REJECTED: 'neutral',
};

const execStatusVariant: Record<TestExecutionStatus, BadgeVariant> = {
  QUEUED: 'neutral',
  RUNNING: 'low',
  PASSED: 'success',
  FAILED: 'critical',
  TIMED_OUT: 'medium',
  ERROR: 'critical',
};

const verifStatusVariant: Record<VerificationStatus, BadgeVariant> = {
  VERIFIED: 'success',
  NOT_VERIFIED: 'critical',
  INCONCLUSIVE: 'medium',
};

export function WorkflowStageBadge({ stage }: { stage: WorkflowStage }) {
  return (
    <Badge variant={workflowVariant[stage]} dot>
      {stage}
    </Badge>
  );
}

export function LogLevelBadge({ level }: { level: LogLevel }) {
  return <Badge variant={logLevelVariant[level]}>{level}</Badge>;
}

export function RegressionTestStatusBadge({ status }: { status: RegressionTestStatus }) {
  return (
    <Badge variant={testStatusVariant[status]} dot>
      {status}
    </Badge>
  );
}

export function ExecutionStatusBadge({ status }: { status: TestExecutionStatus }) {
  return (
    <Badge variant={execStatusVariant[status]} dot>
      {status}
    </Badge>
  );
}

export function VerificationStatusBadge({ status }: { status: VerificationStatus }) {
  return (
    <Badge variant={verifStatusVariant[status]} dot>
      {status}
    </Badge>
  );
}
