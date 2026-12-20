export type DatabaseStatus = 'connected' | 'unavailable' | 'unconfigured';

export interface HealthResponse {
  status: 'ok';
  service: string;
  version: string;
  environment: string;
  database: DatabaseStatus;
}

export type ConnectionState = 'checking' | 'connected' | 'error';
