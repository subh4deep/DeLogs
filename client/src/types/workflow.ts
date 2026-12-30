import type { PaginatedResponse } from './api';
import type {
  IncidentStatus,
  LogLevel,
  RegressionTestStatus,
  RegressionTestType,
  TestExecutionStatus,
  VerificationStatus,
  WorkflowStage,
} from './enums';
import type { Incident } from './incident';

/** Exact mirror of server/app/schemas/github.py:GitHubRepositoryResponse */
export interface GitHubRepository {
  id: string;
  project_id: string;
  owner: string;
  name: string;
  full_name: string;
  default_branch: string;
  is_private: boolean;
  root_path: string | null;
  repo_url: string;
  last_commit_sha: string | null;
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
}

/** Exact mirror of server/app/schemas/log_event.py:LogEventResponse */
export interface LogEvent {
  id: string;
  project_id: string;
  incident_id: string | null;
  level: LogLevel;
  message: string;
  source: string | null;
  timestamp: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export type LogEventListResponse = PaginatedResponse<LogEvent>;

/** Exact mirror of server/app/schemas/investigation.py */
export interface InvestigationEvidenceItem {
  log_event_id: string;
  explanation: string;
  relevant_excerpt: string;
}

export interface InvestigationSourceEvidenceItem {
  file_path: string;
  start_line: number | null;
  end_line: number | null;
  explanation: string;
  relevant_excerpt: string;
}

export interface Investigation {
  id: string;
  incident_id: string;
  summary: string | null;
  root_cause: string | null;
  suggested_fix: string | null;
  confidence_score: number | null;
  evidence: InvestigationEvidenceItem[];
  source_evidence: InvestigationSourceEvidenceItem[];
  alternative_causes: string[];
  limitations: string[];
  provider: string | null;
  model_name: string | null;
  created_at: string;
}

export type InvestigationListResponse = PaginatedResponse<Investigation>;

/** Exact mirror of server/app/schemas/regression_test.py:RegressionTestResponse */
export interface RegressionTest {
  id: string;
  project_id: string;
  incident_id: string;
  investigation_id: string;
  title: string;
  description: string;
  language: string;
  framework: string;
  test_code: string;
  target_file: string;
  target_function: string | null;
  test_type: RegressionTestType;
  expected_behavior: string;
  rationale: string;
  related_log_evidence_ids: string[];
  related_source_file_paths: string[];
  status: RegressionTestStatus;
  created_at: string;
  updated_at: string;
}

export type RegressionTestListResponse = PaginatedResponse<RegressionTest>;

/** Exact mirror of server/app/schemas/test_execution.py:TestExecutionResponse */
export interface TestExecution {
  id: string;
  regression_test_id: string;
  project_id: string;
  status: TestExecutionStatus;
  exit_code: number | null;
  stdout: string;
  stderr: string;
  duration_ms: number | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export type TestExecutionListResponse = PaginatedResponse<TestExecution>;

/** Exact mirror of server/app/schemas/verification.py */
export interface VerificationEvidence {
  execution_status: TestExecutionStatus;
  exit_code: number | null;
  duration_ms: number | null;
  stdout_excerpt: string;
  stderr_excerpt: string;
  error_message: string | null;
  language: string;
  framework: string;
  target_file: string;
  target_function: string | null;
  related_log_evidence_count: number;
  related_source_file_count: number;
  investigation_confidence_score: number | null;
}

export interface VerificationDetails {
  scope_statement: string;
  production_verified: false;
  execution_status: TestExecutionStatus;
  evidence: VerificationEvidence;
  limitations: string[];
}

export interface FixVerification {
  id: string;
  project_id: string;
  incident_id: string;
  investigation_id: string;
  regression_test_id: string;
  test_execution_id: string;
  status: VerificationStatus;
  summary: string;
  verification_details: VerificationDetails;
  created_at: string;
}

export type FixVerificationListResponse = PaginatedResponse<FixVerification>;

/** Exact mirror of server/app/schemas/workflow.py:WorkflowStatusResponse */
export interface WorkflowRegressionTestCounts {
  total: number;
  generated: number;
  approved: number;
  rejected: number;
}

export interface WorkflowStatusResponse {
  incident: Incident;
  incident_status: IncidentStatus;
  workflow_stage: WorkflowStage;
  github_repository: GitHubRepository | null;
  linked_log_count: number;
  investigation_count: number;
  latest_investigation: Investigation | null;
  regression_test_counts: WorkflowRegressionTestCounts;
  execution_count: number;
  latest_execution: TestExecution | null;
  verification_count: number;
  latest_verification: FixVerification | null;
  allowed_next_actions: string[];
}
