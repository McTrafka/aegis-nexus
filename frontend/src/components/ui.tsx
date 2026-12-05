// Базовые UI-компоненты дизайн-системы. Все данные API выводятся только через
// JSX-текст (React экранирует), никакого dangerouslySetInnerHTML.

import { useEffect, useRef, useState, type ReactNode, type Ref } from 'react';
import { t, lazyRecord } from '../i18n/core';
import { copyText } from '../lib/download';
import { formatDateTime, shortChecksum, shortId } from '../lib/format';

export function Spinner({ label = t('common.uiLoading'), inline = false }: { label?: string; inline?: boolean }) {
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

/** Подписи кодов статуса по умолчанию на языке интерфейса; код сервера остаётся в подсказке (title). */
const STATUS_TEXT: Record<string, string> = lazyRecord<string>({
  quarantined: () => t('common.stQuarantined'),
  validating: () => t('common.stValidating'),
  profiled: () => t('common.stProfiled'),
  review_required: () => t('common.stReviewRequired'),
  approved: () => t('common.stApproved'),
  rejected: () => t('common.stRejected'),
  revoked: () => t('common.stRevoked'),
  expired: () => t('common.stExpired'),
  superseded: () => t('common.stSuperseded'),
  queued: () => t('common.stQueued'),
  running: () => t('common.stRunning'),
  succeeded: () => t('common.stReady'),
  completed: () => t('common.stCompleted'),
  failed: () => t('common.stFailed'),
  cancelled: () => t('common.stCancelled'),
  draft: () => t('common.stDraft'),
  submitted: () => t('common.stSubmitted'),
  published: () => t('common.stPublished'),
  archived: () => t('common.stArchived'),
  open: () => t('common.stOpen'),
  accepted: () => t('common.stAccepted'),
  resolved: () => t('common.stResolved'),
  false_positive: () => t('common.stFalsePositive'),
  cancel_requested: () => t('common.stCancelRequested'),
  critical: () => t('common.stCritical'),
  high: () => t('common.stHigh'),
  medium: () => t('common.stMedium'),
  low: () => t('common.stLow'),
  identified: () => t('common.stIdentified'),
  assessed: () => t('common.stAssessed'),
  treatment_planned: () => t('common.stTreatmentPlanned'),
  closed: () => t('common.stClosed'),
  planned: () => t('common.stPlanned'),
  in_progress: () => t('common.stRunning'),
  finished: () => t('common.stCompleted'),
  valid: () => t('common.stValid'),
  recovered: () => t('common.stRecovered'),
  recovering: () => t('common.stRecovering'),
  degraded: () => t('common.stDegraded'),
  ready: () => t('common.stReady'),
  live: () => t('common.stWorking'),
  alive: () => t('common.stWorking'),
  available: () => t('common.stAvailable'),
  working: () => t('common.stWorking'),
  true: () => t('common.stTrue'),
  false: () => t('common.stFalse'),
  warning: () => t('common.stWarning'),
  duplicate: () => t('common.stDuplicate'),
  secret: () => t('common.stSecret'),
  personal: () => t('common.stPersonal'),
  restricted: () => t('common.stRestricted'),
  frozen: () => t('common.stFrozen'),
  preview: () => t('common.stPreview'),
  deterministic: () => t('common.stDeterministic'),
  monte_carlo: () => t('common.stMonteCarlo'),
  local: () => t('common.stLocal'),
  backend: () => t('common.stBackend'),
  frontend: () => t('common.stFrontend'),
  // этапы запуска (RunRead.phase), признаки результата и состояния компонентов
  cascade: () => t('common.stCascade'),
  recovery: () => t('common.stRecovery'),
  finalizing: () => t('common.stFinalizing'),
  terminal: () => t('common.stCompleted'),
  synthetic_only: () => t('common.stSyntheticOnly'),
  not_approved: () => t('common.stNotApproved'),
  operational: () => t('common.stWorking'),
});

/** Подпись кода статуса на языке интерфейса; неизвестный код возвращается как есть. */
export const statusText = (code: string): string => STATUS_TEXT[code] ?? code;

export function StatusBadge({ status, label }: { status: string | null | undefined; label?: string }) {
  const s = status ?? 'unknown';
  const text = label ?? STATUS_TEXT[s];
  return <span className={`badge badge--${STATUS_TONE[s] ?? 'neutral'}`} title={!label && text ? s : undefined}>{text ?? s}</span>;
}

export function CopyButton({ value, label = t('common.uiCopy') }: { value: string; label?: string }) {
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
      <span className="copy-done small" aria-live="polite" role="status">{done ? t('common.uiCopied') : ''}</span>
      {failed && (
        <span className="copy-fallback" role="status">
          <span className="small">{t('common.uiCopyFailed')}</span>
          <input
            className="mono copy-fallback__input"
            readOnly
            value={value}
            aria-label={t('common.uiCopyFullAria')}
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
      <CopyButton value={value} label={t('common.uiCopyId')} />
    </span>
  );
}

export function Checksum({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return (
    <span className="mono id">
      <span title={value}>{shortChecksum(value)}</span>
      <CopyButton value={value} label={t('common.uiCopyChecksum')} />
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
    <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined} aria-label={label ?? t('common.uiProgress')}>
      <progress className={pct === null ? 'progress__bar progress__bar--indeterminate' : 'progress__bar'} max={100} value={pct ?? undefined} />
      <span className="progress__label">{pct === null ? t('common.uiInProgress') : `${pct.toFixed(0)} %`}</span>
    </div>
  );
}

export function SyntheticBanner({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`synthetic-banner ${compact ? 'synthetic-banner--compact' : ''}`} role="note" aria-label={t('common.uiMlLimits')}>
      <strong>{t('common.uiSynOnly')}</strong>
      <span aria-hidden="true">•</span>
      <strong>{t('common.uiLocalCalc')}</strong>
      <span aria-hidden="true">•</span>
      <strong>{t('common.uiNotForWork')}</strong>
      {!compact && (
        <span className="synthetic-banner__note">
          {t('common.uiSynNote')}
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
  confirmLabel = t('common.uiConfirm'),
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
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>{t('common.uiCancel')}</button>
        <button type="button" className={`btn ${danger ? 'btn--danger' : 'btn--primary'}`} onClick={onConfirm} disabled={busy || confirmDisabled} autoFocus>
          {busy ? <Spinner inline label={t('common.uiBusy')} /> : confirmLabel}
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
        <button type="button" className="icon-btn" aria-label={t('common.uiClose')} onClick={onClose}>✕</button>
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
    <nav className="pager" aria-label={t('common.uiPages')}>
      <button type="button" className="btn btn--sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>{t('common.uiBack')}</button>
      <span className="muted small">{t('common.uiPagerRange', { from, to, total })}</span>
      <button type="button" className="btn btn--sm" disabled={to >= total} onClick={() => onChange(offset + limit)}>{t('common.uiForward')}</button>
    </nav>
  );
}
