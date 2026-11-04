import { Link } from 'react-router';
import { fieldErrors, normalizeError, statusHint } from '../api/problem';
import { CopyButton } from './ui';

/**
 * Единое отображение ошибок API: title + detail + подсказка по статусу,
 * ошибки полей (422) и блок технических сведений с code / correlation_id.
 */
export function ErrorPanel({ error, onRetry, compact = false }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  if (!error) return null;
  const e = normalizeError(error);
  const p = e.problem;
  const hint = statusHint(e.status);
  const fields = e.status === 422 || e.status === 400 ? fieldErrors(p) : [];
  const tone = e.status === 403 || e.status === 409 || e.status === 428 || e.status === 429 ? 'warn' : 'error';
  const techText = [`status: ${e.status}`, `code: ${e.code}`, p.type ? `type: ${p.type}` : '', e.correlationId ? `correlation_id: ${e.correlationId}` : '']
    .filter(Boolean)
    .join('\n');

  return (
    <div className={`error-panel error-panel--${tone} ${compact ? 'error-panel--compact' : ''}`} role="alert">
      <div className="error-panel__title">{p.title}</div>
      {p.detail && <div className="error-panel__detail">{p.detail}</div>}
      {e.status >= 500 && e.correlationId && (
        <div className="error-panel__hint">
          Correlation ID: <code>{e.correlationId}</code> <CopyButton value={e.correlationId} label="Копировать correlation ID" />
        </div>
      )}
      {hint && <div className="error-panel__hint">{hint}</div>}
      {e.retryAfter && <div className="error-panel__hint">Повторить можно через {e.retryAfter} с.</div>}
      {fields.length > 0 && (
        <ul className="error-panel__fields">
          {fields.map((f, i) => (
            <li key={i}>
              <code>{f.field}</code>: {f.message}
            </li>
          ))}
        </ul>
      )}
      <div className="error-panel__actions">
        {onRetry && e.status !== 403 && (
          <button type="button" className="btn btn--sm" onClick={onRetry}>
            {e.status === 409 || e.status === 412 || e.status === 428 ? 'Обновить данные' : 'Повторить'}
          </button>
        )}
        {e.status === 401 && <Link className="btn btn--sm" to="/login">Войти</Link>}
      </div>
      <details className="error-panel__tech">
        <summary>Технические сведения</summary>
        <pre className="mono">{techText}</pre>
        <div className="error-panel__copy">
          <span>Код ошибки</span> <CopyButton value={e.code} label="Копировать код ошибки" />
          {e.correlationId && (
            <>
              <span>Correlation ID</span> <CopyButton value={e.correlationId} label="Копировать correlation ID" />
            </>
          )}
        </div>
      </details>
    </div>
  );
}
