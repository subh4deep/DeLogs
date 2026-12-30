import type { PaginatedResponse } from './api';
import type { IncidentSeverity, IncidentStatus } from './enums';

/** Exact mirror of server/app/schemas/incident.py:IncidentResponse */
export interface Incident {
  id: string;
  project_id: string;
  fingerprint: string;
  title: string;
  description: string | null;
  status: IncidentStatus;
  severity: IncidentSeverity;
  first_seen: string;
  last_seen: string;
  occurrence_count: number;
  created_at: string;
  updated_at: string;
}

/** Exact mirror of server/app/schemas/incident.py:IncidentListResponse */
export type IncidentListResponse = PaginatedResponse<Incident>;

/** Supported query parameters for GET /api/v1/projects/{project_id}/incidents */
export interface IncidentListParams {
  status?: IncidentStatus;
  severity?: IncidentSeverity;
  limit?: number;
  offset?: number;
}
