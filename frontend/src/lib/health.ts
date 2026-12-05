import { t } from '../i18n/core';
import { isApiError } from '../api/problem';

/**
 * Официальный успешный ответ GET /api/v1/health/ready (backend routers/operations.py):
 * `{ "status": "ready", "database": "available" }`. Если БД недоступна, backend отвечает 503
 * (problem+json `service.not_ready`), поэтому другие значения в 200-ответе не ожидаются и
 * считаются неизвестным состоянием (warn), а не успехом.
 */
export const READY_STATUS = 'ready';
export const READY_DATABASE = 'available';

export type ReadyTone = 'ok' | 'warn' | 'error' | 'muted';

/** Статус API — только по /api/v1/health/ready. Ошибки разделов на статус не влияют. */
export function readyState(q: { isLoading: boolean; error: unknown; data?: { status: string; database: string } }): { tone: ReadyTone; text: string } {
  if (q.isLoading) return { tone: 'muted', text: t('common.healthChecking') };
  if (q.error) {
    // 401 — API отвечает, но сессии нет: это не падение сервера.
    if (isApiError(q.error) && q.error.status === 401) return { tone: 'warn', text: t('common.healthNoSession') };
    // 503 (БД недоступна), прочие 5xx и сетевые ошибки.
    return { tone: 'error', text: t('common.healthDown') };
  }
  const status = q.data?.status ?? '';
  const database = q.data?.database ?? '';
  if (status === READY_STATUS && database === READY_DATABASE) return { tone: 'ok', text: t('common.healthReady') };
  return { tone: 'warn', text: `${status || '?'}${database ? ` · db ${database}` : ''}` };
}
