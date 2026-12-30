import type { ApiRequestOptions } from '../types/api';
import type {
  Incident,
  IncidentListParams,
  IncidentListResponse,
} from '../types/incident';
import { apiClient } from './apiClient';

function buildIncidentQuery(params: IncidentListParams = {}): string {
  const query = new URLSearchParams();
  if (params.status) {
    query.set('status', params.status);
  }
  if (params.severity) {
    query.set('severity', params.severity);
  }
  if (params.limit !== undefined) {
    query.set('limit', String(params.limit));
  }
  if (params.offset !== undefined) {
    query.set('offset', String(params.offset));
  }
  const qs = query.toString();
  return qs ? `?${qs}` : '';
}

export function listIncidents(
  projectId: string,
  params: IncidentListParams = {},
  options?: ApiRequestOptions,
): Promise<IncidentListResponse> {
  const basePath = `/api/v1/projects/${encodeURIComponent(projectId)}/incidents`;
  return apiClient.get<IncidentListResponse>(
    `${basePath}${buildIncidentQuery(params)}`,
    options,
  );
}

export function getIncident(
  projectId: string,
  incidentId: string,
  options?: ApiRequestOptions,
): Promise<Incident> {
  const path = `/api/v1/projects/${encodeURIComponent(projectId)}/incidents/${encodeURIComponent(incidentId)}`;
  return apiClient.get<Incident>(path, options);
}
