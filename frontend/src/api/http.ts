// HTTP-клиент: same-origin cookie-сессия, CSRF double-submit, ETag/If-Match,
// Idempotency-Key и application/problem+json.
//
// Токены нигде не хранятся: ни localStorage, ни sessionStorage.
// Значения cookie и пароли не логируются.

import { config } from '../config';
import { ApiError, toProblem } from './problem';

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface RequestOptions {
  method?: HttpMethod;
  /** JSON-тело. Для FormData используйте `form`. */
  json?: unknown;
  form?: FormData;
  query?: Record<string, string | number | boolean | null | undefined>;
  /** ETag объекта для optimistic concurrency. Кавычки добавляются автоматически. */
  ifMatch?: string | null;
  idempotencyKey?: string;
  headers?: Record<string, string>;
  responseType?: 'json' | 'text' | 'blob';
  signal?: AbortSignal;
}

export interface ApiResponse<T> {
  data: T;
  status: number;
  etag: string | null;
  headers: Headers;
}

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

/** Значение cookie по имени. Источник передаётся явно, чтобы функцию можно было тестировать. */
export function readCookie(name: string, cookieString: string): string | null {
  for (const part of cookieString.split(';')) {
    const idx = part.indexOf('=');
    if (idx < 0) continue;
    if (part.slice(0, idx).trim() === name) {
      const raw = part.slice(idx + 1).trim();
      try {
        return decodeURIComponent(raw);
      } catch {
        return raw;
      }
    }
  }
  return null;
}

/** ETag в форме для If-Match: `"<etag>"`. Слабые ETag (W/"...") передаются как есть. */
export function formatIfMatch(etag: string): string {
  const t = etag.trim();
  if (t.startsWith('W/') || (t.startsWith('"') && t.endsWith('"'))) return t;
  return `"${t}"`;
}

export function buildUrl(path: string, query?: RequestOptions['query'], base: string = config.apiBase): string {
  const p = /^\/api\//.test(path) ? path : `${base}${path.startsWith('/') ? '' : '/'}${path}`;
  if (!query) return p;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '') continue;
    qs.set(k, String(v));
  }
  const s = qs.toString();
  return s ? `${p}?${s}` : p;
}

// --- 401: глобальный обработчик (выход на экран входа) ---
type UnauthorizedHandler = (path: string) => void;
let onUnauthorized: UnauthorizedHandler | null = null;
export function setUnauthorizedHandler(fn: UnauthorizedHandler | null): void {
  onUnauthorized = fn;
}

/** Маршруты, на которых 401 — ожидаемый ответ, а не потеря сессии. */
const AUTH_PATHS = ['/auth/login', '/auth/me'];

function getCookieString(): string {
  return typeof document !== 'undefined' ? document.cookie : '';
}

export async function apiRequest<T = unknown>(path: string, opts: RequestOptions = {}): Promise<ApiResponse<T>> {
  const method = opts.method ?? 'GET';
  const headers = new Headers(opts.headers);
  headers.set('Accept', 'application/json, application/problem+json');

  let body: BodyInit | undefined;
  if (opts.form) {
    body = opts.form; // Content-Type с boundary выставит браузер
  } else if (opts.json !== undefined) {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(opts.json);
  }

  if (!SAFE_METHODS.has(method)) {
    const csrf = readCookie(config.csrfCookieName, getCookieString());
    if (csrf) headers.set(config.csrfHeaderName, csrf);
  }
  if (opts.ifMatch) headers.set('If-Match', formatIfMatch(opts.ifMatch));
  if (opts.idempotencyKey) headers.set('Idempotency-Key', opts.idempotencyKey);

  const url = buildUrl(path, opts.query);
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      headers,
      body,
      credentials: 'same-origin',
      cache: 'no-store',
      signal: opts.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError(0, toProblem(0, { code: 'network.unreachable' }));
  }

  const etag = res.headers.get('ETag');

  if (!res.ok) {
    let parsed: unknown = null;
    const ct = res.headers.get('Content-Type') || '';
    try {
      parsed = ct.includes('json') ? await res.json() : await res.text();
    } catch {
      parsed = null;
    }
    const problem = toProblem(res.status, parsed, res.headers.get('X-Correlation-ID'));
    const ra = Number(res.headers.get('Retry-After'));
    const err = new ApiError(res.status, problem, Number.isFinite(ra) && ra > 0 ? ra : null);
    if (res.status === 401 && !AUTH_PATHS.some((p) => path.endsWith(p)) && onUnauthorized) {
      onUnauthorized(path);
    }
    throw err;
  }

  let data: unknown = null;
  if (res.status !== 204) {
    const type = opts.responseType ?? 'json';
    if (type === 'blob') data = await res.blob();
    else if (type === 'text') data = await res.text();
    else {
      const text = await res.text();
      data = text ? JSON.parse(text) : null;
    }
  }
  return { data: data as T, status: res.status, etag, headers: res.headers };
}

/** Короткие помощники, возвращающие только тело. */
export const http = {
  get: <T>(path: string, query?: RequestOptions['query'], signal?: AbortSignal) =>
    apiRequest<T>(path, { query, signal }).then((r) => r.data),
  post: <T>(path: string, json?: unknown, extra: Omit<RequestOptions, 'method' | 'json'> = {}) =>
    apiRequest<T>(path, { ...extra, method: 'POST', json }).then((r) => r.data),
  put: <T>(path: string, json?: unknown, extra: Omit<RequestOptions, 'method' | 'json'> = {}) =>
    apiRequest<T>(path, { ...extra, method: 'PUT', json }).then((r) => r.data),
  patch: <T>(path: string, json?: unknown, extra: Omit<RequestOptions, 'method' | 'json'> = {}) =>
    apiRequest<T>(path, { ...extra, method: 'PATCH', json }).then((r) => r.data),
};

/** Уникальный ключ идемпотентности для создающих запросов. */
export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
