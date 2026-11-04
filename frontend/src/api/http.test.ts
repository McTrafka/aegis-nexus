import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiRequest, buildUrl, formatIfMatch, readCookie, setUnauthorizedHandler } from './http';
import { ApiError } from './problem';

type FetchArgs = [string, RequestInit];

function mockFetch(status: number, body: unknown, headers: Record<string, string> = {}) {
  const calls: FetchArgs[] = [];
  const fn = vi.fn(async (url: string, init: RequestInit) => {
    calls.push([url, init]);
    const text = body === undefined ? '' : typeof body === 'string' ? body : JSON.stringify(body);
    return new Response(status === 204 ? null : text, { status, headers });
  });
  (globalThis as { fetch: unknown }).fetch = fn;
  return calls;
}

function setCookie(value: string) {
  (globalThis as { document?: unknown }).document = { cookie: value };
}

describe('readCookie', () => {
  it('находит cookie среди нескольких и декодирует', () => {
    expect(readCookie('aegis_csrf', 'a=1; aegis_csrf=abc%3D%3D; b=2')).toBe('abc==');
  });
  it('не путает имена с общим префиксом', () => {
    expect(readCookie('aegis_csrf', 'aegis_csrf_old=x')).toBeNull();
  });
  it('возвращает null при отсутствии', () => {
    expect(readCookie('aegis_csrf', '')).toBeNull();
  });
});

describe('formatIfMatch', () => {
  it('добавляет кавычки', () => expect(formatIfMatch('abc')).toBe('"abc"'));
  it('не дублирует кавычки', () => expect(formatIfMatch('"abc"')).toBe('"abc"'));
  it('оставляет weak etag', () => expect(formatIfMatch('W/"abc"')).toBe('W/"abc"'));
});

describe('buildUrl', () => {
  it('добавляет базовый префикс и пропускает пустые параметры', () => {
    expect(buildUrl('/infrastructure-models', { status: 'draft', q: '' }, '/api/v1')).toBe(
      '/api/v1/infrastructure-models?status=draft',
    );
  });
  it('не дублирует /api', () => {
    expect(buildUrl('/api/openapi.json', undefined, '/api/v1')).toBe('/api/openapi.json');
  });
});

describe('apiRequest', () => {
  beforeEach(() => setCookie('aegis_session=secret; aegis_csrf=tok123'));
  afterEach(() => setUnauthorizedHandler(null));

  it('GET: credentials same-origin и без CSRF-заголовка', async () => {
    const calls = mockFetch(200, { ok: true }, { 'Content-Type': 'application/json', ETag: '"v7"' });
    const res = await apiRequest('/x');
    const [, init] = calls[0];
    expect(init.credentials).toBe('same-origin');
    expect(new Headers(init.headers).get('X-CSRF-Token')).toBeNull();
    expect(res.etag).toBe('"v7"');
    expect(res.data).toEqual({ ok: true });
  });

  it('POST: передаёт X-CSRF-Token, If-Match и Idempotency-Key', async () => {
    const calls = mockFetch(201, { id: '1' }, { 'Content-Type': 'application/json' });
    await apiRequest('/x', { method: 'POST', json: { a: 1 }, ifMatch: 'e1', idempotencyKey: 'k-1' });
    const h = new Headers(calls[0][1].headers);
    expect(h.get('X-CSRF-Token')).toBe('tok123');
    expect(h.get('If-Match')).toBe('"e1"');
    expect(h.get('Idempotency-Key')).toBe('k-1');
    expect(h.get('Content-Type')).toBe('application/json');
    expect(calls[0][1].body).toBe('{"a":1}');
  });

  it('204 возвращает null', async () => {
    mockFetch(204, undefined);
    const res = await apiRequest('/x', { method: 'POST' });
    expect(res.data).toBeNull();
  });

  it('problem+json превращается в ApiError с correlation_id', async () => {
    mockFetch(
      409,
      { type: 'urn:aegis-nexus:problem:conflict', title: 'Conflict', status: 409, code: 'model.etag_mismatch', detail: 'Changed', correlation_id: 'c-1' },
      { 'Content-Type': 'application/problem+json' },
    );
    let err: unknown;
    try {
      await apiRequest('/x', { method: 'PATCH', json: {} });
    } catch (e) {
      err = e;
    }
    expect(err instanceof ApiError).toBe(true);
    const ae = err as ApiError;
    expect(ae.status).toBe(409);
    expect(ae.code).toBe('model.etag_mismatch');
    expect(ae.correlationId).toBe('c-1');
    expect(ae.message).toBe('Changed');
  });

  it('401 вызывает глобальный обработчик, кроме /auth/me и /auth/login', async () => {
    const seen: string[] = [];
    setUnauthorizedHandler((p) => seen.push(p));
    mockFetch(401, { status: 401 }, { 'Content-Type': 'application/problem+json' });
    await apiRequest('/simulation-runs').catch(() => undefined);
    await apiRequest('/auth/me').catch(() => undefined);
    await apiRequest('/auth/login', { method: 'POST' }).catch(() => undefined);
    expect(seen).toEqual(['/simulation-runs']);
  });

  it('429 сохраняет Retry-After', async () => {
    mockFetch(429, { status: 429 }, { 'Content-Type': 'application/problem+json', 'Retry-After': '12' });
    const err = (await apiRequest('/x').catch((e) => e)) as ApiError;
    expect(err.retryAfter).toBe(12);
  });

  it('сетевая ошибка → ApiError со статусом 0', async () => {
    (globalThis as { fetch: unknown }).fetch = vi.fn(async () => {
      throw new TypeError('Failed to fetch');
    });
    const err = (await apiRequest('/x').catch((e) => e)) as ApiError;
    expect(err.status).toBe(0);
  });
});
