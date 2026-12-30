export type LogLevel = 'INFO' | 'WARNING' | 'ERROR' | 'CRITICAL';

export type IncidentStatus = 'OPEN' | 'INVESTIGATING' | 'RESOLVED';

export type IncidentSeverity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';

export type RegressionTestType =
  | 'regression'
  | 'edge_case'
  | 'error_handling'
  | 'boundary';

export type RegressionTestStatus = 'GENERATED' | 'APPROVED' | 'REJECTED';

export type TestExecutionStatus =
  | 'QUEUED'
  | 'RUNNING'
  | 'PASSED'
  | 'FAILED'
  | 'TIMED_OUT'
  | 'ERROR';

export type VerificationStatus = 'VERIFIED' | 'NOT_VERIFIED' | 'INCONCLUSIVE';

export type WorkflowStage =
  | 'DETECTED'
  | 'INVESTIGATED'
  | 'AWAITING_TEST_APPROVAL'
  | 'READY_FOR_EXECUTION'
  | 'EXECUTED'
  | 'VERIFIED'
  | 'NOT_VERIFIED'
  | 'INCONCLUSIVE';

export type WorkflowTestGenerationStatus =
  | 'NOT_REQUESTED'
  | 'GENERATED'
  | 'SKIPPED_NO_SOURCE_CONTEXT'
  | 'FAILED';
