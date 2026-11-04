import { isApiError } from '../api/problem';

/** Статус API — только по /api/v1/health/ready. Ошибки разделов на статус не влияют. */
export function readyState(q: { isLoading: boolean; error: unknown; data?: { status: string; database: string } }): { tone: 'ok' | 'warn' | 'error' | 'muted'; text: string } {
  if (q.isLoading) return { tone: 'muted', text: 'проверка…' };
  if (q.error) {
    if (isApiError(q.error) && q.error.status === 401) return { tone: 'warn', text: 'нет сессии' };
    return { tone: 'error', text: 'down' };
  }
  const st = (q.data?.status ?? '').toLowerCase();
  const db = (q.data?.database ?? '').toLowerCase();
  const okWords = ['ready', 'ok', 'up', 'healthy'];
  if (okWords.includes(st) && (!db || okWords.includes(db) || db === 'connected')) return { tone: 'ok', text: q.data!.status };
  return { tone: 'warn', text: `${q.data?.status ?? '?'}${q.data?.database ? ` · db ${q.data.database}` : ''}` };
}
