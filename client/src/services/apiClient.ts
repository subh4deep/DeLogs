import type { ApiRequestOptions } from '../types/api';

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL as string | undefined;
export const API_BASE_URL = (rawBaseUrl?.trim() || 'http://localhost:8000').replace(
  /\/+$/,
  '',
);

export class ApiError extends Error {
  readonly status: number;
  readonly data: unknown;
  readonly detail: string;

  constructor(status: number, detail: string, data: unknown = null) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.data = data;
  }
}

function extractDetail(data: unknown, fallback: string): string {
  if (typeof data === 'object' && data !== null) {
    const record = data as Record<string, unknown>;
    if (typeof record.detail === 'string' && record.detail.trim()) {
      return record.detail.trim();
    }
    if (Array.isArray(record.detail) && record.detail.length > 0) {
      const first = record.detail[0] as Record<string, unknown> | undefined;
      if (first && typeof first.msg === 'string') {
        return first.msg;
      }
    }
  }
  return fallback;
}

function buildUrl(path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE_URL}${normalizedPath}`;
}

async function parseResponseBody(response: Response): Promise<{
  data: unknown;
  malformedJson: boolean;
}> {
  if (response.status === 204) {
    return { data: undefined, malformedJson: false };
  }

  const contentType = response.headers.get('content-type') ?? '';
  const text = await response.text();
  if (!text.trim()) {
    return { data: undefined, malformedJson: false };
  }

  if (contentType.includes('application/json') || text.startsWith('{') || text.startsWith('[')) {
    try {
      return { data: JSON.parse(text) as unknown, malformedJson: false };
    } catch {
      return { data: null, malformedJson: true };
    }
  }

  return { data: null, malformedJson: false };
}

async function request<T>(
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE',
  path: string,
  body?: unknown,
  options: ApiRequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...options.headers,
  };

  let serializedBody: string | undefined;
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    serializedBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path), {
      method,
      headers,
      body: serializedBody,
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    throw new ApiError(0, 'Unable to reach the DeLogs API server.', null);
  }

  const { data, malformedJson } = await parseResponseBody(response);

  if (!response.ok) {
    const fallback = `Request failed with status ${response.status}.`;
    throw new ApiError(response.status, extractDetail(data, fallback), data);
  }

  if (malformedJson) {
    throw new ApiError(
      response.status,
      'Received malformed JSON response from the API server.',
      null,
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  if (data === null) {
    throw new ApiError(
      response.status,
      'Received unexpected non-JSON response from the API server.',
      null,
    );
  }

  return data as T;
}

export const apiClient = {
  get<T>(path: string, options?: ApiRequestOptions): Promise<T> {
    return request<T>('GET', path, undefined, options);
  },
  post<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
    return request<T>('POST', path, body, options);
  },
  patch<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
    return request<T>('PATCH', path, body, options);
  },
  delete<T = void>(path: string, options?: ApiRequestOptions): Promise<T> {
    return request<T>('DELETE', path, undefined, options);
  },
};
