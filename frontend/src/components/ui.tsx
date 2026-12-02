// Базовые UI-компоненты дизайн-системы. Все данные API выводятся только через
// JSX-текст (React экранирует), никакого dangerouslySetInnerHTML.

import { useEffect, useRef, useState, type ReactNode, type Ref } from 'react';
import { copyText } from '../lib/download';
import { formatDateTime, shortChecksum, shortId } from '../lib/format';

export function Spinner({ label = 'Загрузка…', inline = false }: { label?: string; inline?: boolean }) {
  return (
    <span className={inline ? 'spinner spinner--inline' : 'spinner'} role="status" aria-live="polite">
      <span className="spinner__ring" aria-hidden="true" />
      <span className="spinner__label">{label}</span>
    </span>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="page-header__sub">{subtitle}</p>}
      </div>
      {actions && <div className="page-header__actions">{actions}</div>}
    </header>
  );
}

export function Card({ title, actions, children, className = '', titleRef }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; titleRef?: Ref<HTMLHeadingElement> }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card__head">
          {title && <h2 className="card__title" ref={titleRef} tabIndex={titleRef ? -1 : undefined}>{title}</h2>}
          {actions && <div className="card__actions">{actions}</div>}
        </div>
      )}
      <div className="card__body">{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: 'ok' | 'warn' | 'error' | 'accent' }) {
  return (
    <div className={`stat ${tone ? `stat--${tone}` : ''}`}>
      <div className="stat__label">{label}</div>
      <div className="stat__value">{value}</div>
      {hint && <div className="stat__hint">{hint}</div>}
    </div>
  );
}

const STATUS_TONE: Record<string, string> = {
  draft: 'neutral',
  submitted: 'info',
  published: 'ok',
  archived: 'muted',
  queued: 'info',
  running: 'accent',
  cancel_requested: 'warn',
  completed: 'ok',
  succeeded: 'ok',
  failed: 'error',
  cancelled: 'muted',
  trained: 'info',
  training: 'accent',
  low: 'ok',
  medium: 'warn',
  high: 'error',
  critical: 'critical',
  ok: 'ok',
  healthy: 'ok',
  available: 'ok', // /health/ready: database
  degraded: 'warn',
  down: 'error',
  // внешние датасеты (V14)
  quarantined: 'warn',
  validating: 'accent',
  profiled: 'info',
  review_required: 'warn',
  approved: 'ok',
  approvable: 'ok',
  pending: 'info',
  rejected: 'error',
  superseded: 'muted',
  error: 'error',
  open: 'warn',
  accepted: 'ok',
  resolved: 'ok',
  false_positive: 'muted',
  info: 'info',
  warning: 'warn',
  personal: 'warn',
  secret: 'error',
  restricted: 'error',
  not_approved: 'warn',
  synthetic_only: 'info',
  operational: 'ok',
};

/** Русские подписи кодов статуса по умолчанию; код сервера остаётся в подсказке (title). */
const STATUS_TEXT: Record<string, string> = {
  quarantined: 'в карантине',
  validating: 'проверяется',
  profiled: 'профилирован',
  review_required: 'на рассмотрении',
  approved: 'утверждён',
  rejected: 'отклонён',
  revoked: 'отозван',
  expired: 'истёк',
  superseded: 'заменён',
  queued: 'в очереди',
  running: 'выполняется',
  succeeded: 'готово',
  completed: 'завершён',
  failed: 'ошибка',
  cancelled: 'отменён',
  draft: 'черновик',
  submitted: 'отправлен',
  published: 'опубликован',
  archived: 'в архиве',
  open: 'открыта',
  accepted: 'принята',
  resolved: 'устранена',
  false_positive: 'ложное срабатывание',
  cancel_requested: 'отменяется',
  critical: 'критический',
  high: 'высокий',
  medium: 'средний',
  low: 'низкий',
  identified: 'выявлен',
  assessed: 'оценён',
  treatment_planned: 'запланировано реагирование',
  closed: 'закрыт',
  planned: 'запланирована',
  in_progress: 'выполняется',
  finished: 'завершён',
  valid: 'проверено',
  recovered: 'восстановлен',
  recovering: 'восстанавливается',
  degraded: 'работает с ограничениями',
  ready: 'готово',
  live: 'работает',
  alive: 'работает',
  available: 'доступно',
  working: 'работает',
  true: 'да',
  false: 'нет',
  warning: 'предупреждение',
  duplicate: 'дубликат',
  secret: 'секрет',
  personal: 'персональные данные',
  restricted: 'ограничено',
  frozen: 'заморожено',
  preview: 'предпросмотр',
  deterministic: 'пошаговый расчёт',
  monte_carlo: 'метод Монте-Карло',
  local: 'локально',
  backend: 'серверная часть',
  frontend: 'клиентская часть',
  // этапы запуска (RunRead.phase), признаки результата и состояния компонентов
  cascade: 'расчёт каскада',
  recovery: 'восстановление',
  finalizing: 'завершение',
  terminal: 'завершён',
  synthetic_only: 'только синтетические данные',
  not_approved: 'не утверждено',
  operational: 'работает',
};

/** Русская подпись кода статуса; неизвестный код возвращается как есть. */
export const statusText = (code: string): string => STATUS_TEXT[code] ?? code;

export function StatusBadge({ status, label }: { status: string | null | undefined; label?: string }) {
  const s = status ?? 'unknown';
  const text = label ?? STATUS_TEXT[s];
  return <span className={`badge badge--${STATUS_TONE[s] ?? 'neutral'}`} title={!label && text ? s : undefined}>{text ?? s}</span>;
}

export function CopyButton({ value, label = 'Копировать' }: { value: string; label?: string }) {
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <>
      <button
        type="button"
        className="icon-btn"
        aria-label={`${label}: ${value}`}
        title={label}
        onClick={async () => {
          if (await copyText(value)) {
            setFailed(false);
            setDone(true);
            setTimeout(() => setDone(false), 2000);
          } else {
            setFailed(true);
          }
        }}
      >
        {done ? '✓' : '⧉'}
      </button>
      <span className="copy-done small" aria-live="polite" role="status">{done ? 'Скопировано' : ''}</span>
      {failed && (
        <span className="copy-fallback" role="status">
          <span className="small">Не удалось скопировать автоматически — выделите и скопируйте вручную:</span>
          <input
            className="mono copy-fallback__input"
            readOnly
            value={value}
            aria-label="Полное значение для ручного копирования"
            ref={(el) => el?.select()}
            onFocus={(e) => e.currentTarget.select()}
          />
        </span>
      )}
    </>
  );
}

/** UUID сокращённо + копирование полного значения. */
export function Id({ value, head }: { value: string | null | undefined; head?: number }) {
  if (!value) return <span className="muted">—</span>;
  return (
    <span className="mono id">
      <span title={value}>{shortId(value, head)}</span>
      <CopyButton value={value} label="Копировать ID" />
    </span>
  );
}

export function Checksum({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return (
    <span className="mono id">
      <span title={value}>{shortChecksum(value)}</span>
      <CopyButton value={value} label="Копировать контрольную сумму" />
    </span>
  );
}

export function DateTime({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return <time dateTime={value}>{formatDateTime(value)}</time>;
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function KeyValue({ items }: { items: Array<[ReactNode, ReactNode]> }) {
  return (
    <dl className="kv">
      {items.map(([k, v], i) => (
        <div className="kv__row" key={i}>
          <dt>{k}</dt>
          <dd>{v ?? <span className="muted">—</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ProgressBar({ value, label }: { value: number | null; label?: string }) {
  const pct = value === null ? null : Math.max(0, Math.min(100, value));
  return (
    <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} aria-label={label ?? 'Прогресс'}>
      <progress className={pct === null ? 'progress__bar progress__bar--indeterminate' : 'progress__bar'} max={100} value={pct ?? undefined} />
      <span className="progress__label">{pct === null ? 'выполняется…' : `${pct.toFixed(0)} %`}</span>
    </div>
  );
}

export function SyntheticBanner({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`synthetic-banner ${compact ? 'synthetic-banner--compact' : ''}`} role="note" aria-label="Ограничения ML">
      <strong>ТОЛЬКО СИНТЕТИЧЕСКИЕ ДАННЫЕ</strong>
      <span aria-hidden="true">•</span>
      <strong>ЛОКАЛЬНЫЙ РАСЧЁТ</strong>
      <span aria-hidden="true">•</span>
      <strong>НЕ ДЛЯ РАБОЧИХ РЕШЕНИЙ</strong>
      {!compact && (
        <span className="synthetic-banner__note">
          Модели обучаются только на синтетических данных, полученных моделированием в AEGIS NEXUS. Реальные банковские данные не используются.
        </span>
      )}
    </div>
  );
}

/** Модальное подтверждение на нативном <dialog>: фокус-ловушка и Esc из коробки. */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel = 'Подтвердить',
  danger = false,
  busy = false,
  confirmDisabled = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  children?: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  busy?: boolean;
  /** Например, пока не заполнено обязательное обоснование. */
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="dialog" onCancel={(e) => { e.preventDefault(); if (!busy) onCancel(); }} aria-labelledby="dlg-title">
      <h2 id="dlg-title" className="dialog__title">{title}</h2>
      <div className="dialog__body">{children}</div>
      <div className="dialog__actions">
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>Отмена</button>
        <button type="button" className={`btn ${danger ? 'btn--danger' : 'btn--primary'}`} onClick={onConfirm} disabled={busy || confirmDisabled} autoFocus>
          {busy ? <Spinner inline label="Выполняется…" /> : confirmLabel}
        </button>
      </div>
    </dialog>
  );
}

/** Модальная форма (создание сущностей). */
export function Modal({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="dialog dialog--wide" onCancel={(e) => { e.preventDefault(); onClose(); }} aria-labelledby="modal-title">
      <div className="dialog__head">
        <h2 id="modal-title" className="dialog__title">{title}</h2>
        <button type="button" className="icon-btn" aria-label="Закрыть" onClick={onClose}>✕</button>
      </div>
      {open && children}
    </dialog>
  );
}

export function Field({ label, error, hint, children, htmlFor }: { label: string; error?: string; hint?: string; children: ReactNode; htmlFor: string }) {
  return (
    <div className={`field ${error ? 'field--error' : ''}`}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {hint && !error && <div className="field__hint">{hint}</div>}
      {error && <div className="field__error" id={`${htmlFor}-error`} role="alert">{error}</div>}
    </div>
  );
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warn' | 'error' | 'ok'; children: ReactNode }) {
  return <div className={`notice notice--${tone}`} role={tone === 'error' ? 'alert' : 'status'}>{children}</div>;
}

/** Пагинация limit/offset (контракт: limit ≤ 200). */
export function Pager({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (total <= limit && offset === 0) return null;
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + limit, total);
  return (
    <nav className="pager" aria-label="Страницы">
      <button type="button" className="btn btn--sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>← Назад</button>
      <span className="muted small">{from}–{to} из {total}</span>
      <button type="button" className="btn btn--sm" disabled={to >= total} onClick={() => onChange(offset + limit)}>Вперёд →</button>
    </nav>
  );
}
