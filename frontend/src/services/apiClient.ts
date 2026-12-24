/**
 * Centralized API Client for Genesis Shadow
 * 
 * Strict Security Boundaries:
 * - Injects in-memory Bearer token into HTTP Authorization header.
 * - Auto-clears token on 401 Unauthorized.
 * - Does not leak token or secrets in console errors or network messages.
 * - Routes via local Vite proxy (/api) to loopback FastAPI backend (127.0.0.1:8000).
 */

type TokenGetter = () => string | null;
type UnauthorizedHandler = () => void;

let inMemoryToken: string | null = null;
let getToken: TokenGetter = () => inMemoryToken;
let onUnauthorized: UnauthorizedHandler = () => {};

export function setAuthToken(token: string | null) {
  inMemoryToken = token ? token.trim() : null;
}

export function getAuthToken(): string | null {
  return inMemoryToken;
}

export function setAuthTokenProvider(tokenGetter: TokenGetter, unauthorizedHandler: UnauthorizedHandler) {
  getToken = tokenGetter;
  onUnauthorized = unauthorizedHandler;
}

export class ApiError extends Error {
  public status: number;
  public detail: any;

  constructor(status: number, message: string, detail?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: any;
  params?: Record<string, string | number | boolean | undefined>;
  skipAuth?: boolean;
}

const BASE_URL = '/api';

export async function request<T = any>(endpoint: string, options: RequestOptions = {}): Promise<T> {
  const { params, body, skipAuth, headers = {}, ...customConfig } = options;

  let url = `${BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  if (params) {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, val]) => {
      if (val !== undefined && val !== null) {
        query.append(key, String(val));
      }
    });
    const queryString = query.toString();
    if (queryString) {
      url += (url.includes('?') ? '&' : '?') + queryString;
    }
  }

  const reqHeaders: Record<string, string> = {
    'Accept': 'application/json',
    ...(headers as Record<string, string>),
  };

  if (!skipAuth) {
    const currentToken = inMemoryToken || (getToken ? getToken() : null);
    if (currentToken) {
      reqHeaders['Authorization'] = `Bearer ${currentToken}`;
    }
  }

  if (body !== undefined && !(body instanceof FormData)) {
    reqHeaders['Content-Type'] = 'application/json';
  }

  const response = await fetch(url, {
    ...customConfig,
    headers: reqHeaders,
    body: body !== undefined && !(body instanceof FormData) ? JSON.stringify(body) : body,
  });

  if (response.status === 401) {
    if (reqHeaders['Authorization'] && onUnauthorized) {
      onUnauthorized();
    }
    throw new ApiError(401, 'Authentication required or token expired. The interface is now locked.');
  }

  if (!response.ok) {
    let errorDetail: any = null;
    let errorMessage = `API request failed with status ${response.status} (${response.statusText})`;
    try {
      const data = await response.json();
      errorDetail = data;
      if (typeof data.detail === 'string') {
        errorMessage = data.detail;
      } else if (Array.isArray(data.detail)) {
        errorMessage = data.detail.map((d: any) => d.msg || JSON.stringify(d)).join('; ');
      } else if (data.message) {
        errorMessage = data.message;
      }
    } catch {
      // Non-JSON error body (e.g. plain text 500 or 502)
    }

    throw new ApiError(response.status, errorMessage, errorDetail);
  }

  // Handle 204 No Content
  if (response.status === 204) {
    return {} as T;
  }

  return await response.json();
}

export const api = {
  get: <T>(url: string, options?: RequestOptions) => request<T>(url, { ...options, method: 'GET' }),
  post: <T>(url: string, body?: any, options?: RequestOptions) => request<T>(url, { ...options, method: 'POST', body }),
  put: <T>(url: string, body?: any, options?: RequestOptions) => request<T>(url, { ...options, method: 'PUT', body }),
  patch: <T>(url: string, body?: any, options?: RequestOptions) => request<T>(url, { ...options, method: 'PATCH', body }),
  delete: <T>(url: string, options?: RequestOptions) => request<T>(url, { ...options, method: 'DELETE' }),
};
