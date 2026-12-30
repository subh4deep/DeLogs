import type { HealthResponse } from '../types/health';
import { API_BASE_URL, apiClient } from './apiClient';

export { API_BASE_URL };

export async function fetchHealthStatus(signal?: AbortSignal): Promise<HealthResponse> {
  return apiClient.get<HealthResponse>('/health', { signal });
}
