import type { ApiRequestOptions } from '../types/api';
import type { RegressionTestStatus } from '../types/enums';
import type {
  FixVerificationListResponse,
  InvestigationListResponse,
  LogEventListResponse,
  RegressionTestListResponse,
  TestExecutionListResponse,
  WorkflowStatusResponse,
} from '../types/workflow';
import { apiClient } from './apiClient';

function incidentBase(projectId: string, incidentId: string): string {
  return `/api/v1/projects/${encodeURIComponent(projectId)}/incidents/${encodeURIComponent(incidentId)}`;
}

function pageQuery(
  params: { limit?: number; offset?: number; status?: string } = {},
): string {
  const query = new URLSearchParams();
  if (params.status) query.set('status', params.status);
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.offset !== undefined) query.set('offset', String(params.offset));
  const qs = query.toString();
  return qs ? `?${qs}` : '';
}

export function getWorkflowStatus(
  projectId: string,
  incidentId: string,
  options?: ApiRequestOptions,
): Promise<WorkflowStatusResponse> {
  return apiClient.get<WorkflowStatusResponse>(
    `${incidentBase(projectId, incidentId)}/workflow`,
    options,
  );
}

export function listIncidentLogs(
  projectId: string,
  incidentId: string,
  params: { limit?: number; offset?: number } = {},
  options?: ApiRequestOptions,
): Promise<LogEventListResponse> {
  return apiClient.get<LogEventListResponse>(
    `${incidentBase(projectId, incidentId)}/logs${pageQuery(params)}`,
    options,
  );
}

export function listIncidentInvestigations(
  projectId: string,
  incidentId: string,
  params: { limit?: number; offset?: number } = {},
  options?: ApiRequestOptions,
): Promise<InvestigationListResponse> {
  return apiClient.get<InvestigationListResponse>(
    `${incidentBase(projectId, incidentId)}/investigations${pageQuery(params)}`,
    options,
  );
}

export function listIncidentRegressionTests(
  projectId: string,
  incidentId: string,
  params: { status?: RegressionTestStatus; limit?: number; offset?: number } = {},
  options?: ApiRequestOptions,
): Promise<RegressionTestListResponse> {
  return apiClient.get<RegressionTestListResponse>(
    `${incidentBase(projectId, incidentId)}/regression-tests${pageQuery(params)}`,
    options,
  );
}

export function listTestExecutions(
  projectId: string,
  incidentId: string,
  testId: string,
  params: { limit?: number; offset?: number } = {},
  options?: ApiRequestOptions,
): Promise<TestExecutionListResponse> {
  return apiClient.get<TestExecutionListResponse>(
    `${incidentBase(projectId, incidentId)}/regression-tests/${encodeURIComponent(testId)}/executions${pageQuery(params)}`,
    options,
  );
}

export function listIncidentVerifications(
  projectId: string,
  incidentId: string,
  params: { limit?: number; offset?: number } = {},
  options?: ApiRequestOptions,
): Promise<FixVerificationListResponse> {
  return apiClient.get<FixVerificationListResponse>(
    `${incidentBase(projectId, incidentId)}/verifications${pageQuery(params)}`,
    options,
  );
}
