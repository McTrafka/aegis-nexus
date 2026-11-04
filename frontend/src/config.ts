// Конфигурация читается из import.meta.env на этапе сборки.
// Безопасные значения по умолчанию — для того же origin, что и API.

const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};

export const config = {
  apiBase: (env.VITE_API_BASE || '/api/v1').replace(/\/+$/, ''),
  runPollIntervalMs: Number(env.VITE_RUN_POLL_INTERVAL_MS) || 2000,
  csrfCookieName: 'aegis_csrf',
  csrfHeaderName: 'X-CSRF-Token',
} as const;
