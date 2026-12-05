// 0.21.0 (issue #93): экспериментальное обучение на внешнем наборе под управлением держателя права experimental_ml.
// Решение Project Lead (2026-11-29): aegisadmin один оформляет mapping, запускает подготовку и обучение.
// Результат — experimental_external: не модель реестра, не используется inference, моделированием и рисками.

import type { ExperimentalReadinessRead, ExperimentalTrainingRunRead, ExperimentalTrainingRunStatus } from '../api/types';
import { lazyRecord, t } from '../i18n/core';

/**
 * Метка из контракта сервера (ExperimentalTrainingRunRead.label.const) — русская константа.
 * В интерфейсе показывайте t('ml.expLabel').
 */
export const EXPERIMENT_LABEL = 'Эксперимент · внешние данные · не проверено';

export const RUN_STATUS_LABEL: Record<ExperimentalTrainingRunStatus, string> = lazyRecord<ExperimentalTrainingRunStatus>({
  queued: () => t('ml.rsQueued'),
  running: () => t('ml.rsRunning'),
  succeeded: () => t('ml.rsSucceeded'),
  failed: () => t('ml.rsFailed'),
  cancelled: () => t('ml.rsCancelled'),
});

export const RUN_FAILURE_LABEL: Record<string, string> = lazyRecord({
  'policy.blocked': () => t('ml.rfPolicyBlocked'),
  'mapping.not_approved': () => t('ml.rfMappingNotApproved'),
  'train.prep_mismatch': () => t('ml.rfPrepMismatch'),
  'train.degenerate': () => t('ml.rfDegenerate'),
  lease_expired: () => t('ml.rfLeaseExpired'),
  'limits.timeout': () => t('ml.rfTimeout'),
  'limits.memory': () => t('ml.rfMemory'),
  internal_error: () => t('ml.rfInternal'),
});

export function failureLabel(code: string | null | undefined): string {
  if (!code) return '';
  return RUN_FAILURE_LABEL[code] ?? (code.startsWith('checksum_drift.') ? t('ml.rfChecksumDrift') : code);
}

const BLOCKER_LABEL: Record<string, string> = lazyRecord({
  'policy.provenance_missing': () => t('ml.xbProvenanceMissing'),
  'policy.purpose_not_permitted': () => t('ml.xbPurposeNotPermitted'),
  'policy.retention_missing': () => t('ml.xbRetentionMissing'),
  'policy.retention_expired': () => t('ml.xbRetentionExpired'),
  'policy.finding_unresolved': () => t('ml.xbFindingUnresolved'),
  'policy.target_not_profiled': () => t('ml.xbTargetNotProfiled'),
  'policy.validation_incomplete': () => t('ml.xbValidationIncomplete'),
  'policy.version_not_reviewable': () => t('ml.xbVersionNotReviewable'),
});

export function blockerLabel(code: string): string {
  return BLOCKER_LABEL[code] ?? code;
}

function fmt(value: unknown, digits = 3): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—';
}

/** Метрики одной части (validation или test): только агрегаты. */
export function metricSummary(part: Record<string, unknown> | undefined | null): string {
  if (!part) return '—';
  if ('auc' in part || 'accuracy' in part) {
    return t('ml.metricClassification', { auc: fmt(part.auc), acc: fmt(part.accuracy), brier: fmt(part.brier), rows: String(part.rows ?? '—') });
  }
  return t('ml.metricRegression', { rmse: fmt(part.rmse), mae: fmt(part.mae), r2: fmt(part.r2), rows: String(part.rows ?? '—') });
}

export function runMetrics(run: Pick<ExperimentalTrainingRunRead, 'metrics'>): { validation: string; test: string } {
  const metrics = (run.metrics ?? {}) as Record<string, Record<string, unknown>>;
  return { validation: metricSummary(metrics.validation), test: metricSummary(metrics.test) };
}

export type ExperimentGate = { allowed: boolean; reasons: string[] };

/** Что держатель права может сделать сейчас; обычный администратор видит только пояснение. */
export function experimentGate(r: ExperimentalReadinessRead | undefined, action: 'mapping' | 'prepare' | 'train'): ExperimentGate {
  if (!r) return { allowed: false, reasons: [t('ml.egLoading')] };
  const reasons: string[] = [];
  if (!r.granted) reasons.push(t('ml.egNotHolder'));
  if (!r.eligible) reasons.push(t('ml.egNotEligible', { list: r.blockers.map((b) => blockerLabel(b.code)).join('; ') }));
  if (action === 'mapping' && r.approved_mapping_id) reasons.push(t('ml.egMappingExists'));
  if (action !== 'mapping' && !r.approved_mapping_id) reasons.push(t('ml.egNeedMapping'));
  if (action === 'train' && r.preparation_status !== 'succeeded') reasons.push(t('ml.egNeedPrep'));
  if (action === 'train' && !r.experimental_training_enabled) reasons.push(t('ml.egTrainOff'));
  const allowed = action === 'mapping' ? r.can_create_mapping : action === 'prepare' ? r.can_prepare : r.can_train;
  return { allowed, reasons: allowed ? [] : reasons };
}

export function shortChecksum(value: string | null | undefined): string {
  return value ? `${value.slice(0, 12)}…` : '—';
}
