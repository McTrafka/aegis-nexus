// 0.21.0 (issue #93): экспериментальное обучение на внешнем наборе под управлением держателя права experimental_ml.
// Решение Project Lead (2026-11-29): aegisadmin один оформляет mapping, запускает подготовку и обучение.
// Результат — experimental_external: не модель реестра, не используется inference, моделированием и рисками.

import type { ExperimentalReadinessRead, ExperimentalTrainingRunRead, ExperimentalTrainingRunStatus } from '../api/types';

export const EXPERIMENT_LABEL = 'Эксперимент · внешние данные · не проверено';

export const RUN_STATUS_LABEL: Record<ExperimentalTrainingRunStatus, string> = {
  queued: 'В очереди',
  running: 'Обучается',
  succeeded: 'Готово',
  failed: 'Ошибка',
  cancelled: 'Отменено',
};

export const RUN_FAILURE_LABEL: Record<string, string> = {
  'policy.blocked': 'Отозвано право, выключен переключатель или есть блокер данных',
  'mapping.not_approved': 'Mapping больше не утверждён',
  'train.prep_mismatch': 'Разбиение или предобработка не совпали с подготовкой',
  'train.degenerate': 'Недостаточно данных для обучения',
  lease_expired: 'Worker потерял аренду задачи',
  'limits.timeout': 'Превышено время обучения',
  'limits.memory': 'Превышен лимит памяти',
  internal_error: 'Внутренняя ошибка worker',
};

export function failureLabel(code: string | null | undefined): string {
  if (!code) return '';
  return RUN_FAILURE_LABEL[code] ?? (code.startsWith('checksum_drift.') ? 'Контрольная сумма изменилась после подготовки' : code);
}

const BLOCKER_LABEL: Record<string, string> = {
  'policy.provenance_missing': 'нет provenance',
  'policy.purpose_not_permitted': 'provenance не разрешает model_training',
  'policy.retention_missing': 'нет срока хранения',
  'policy.retention_expired': 'срок хранения истёк',
  'policy.finding_unresolved': 'есть открытые находки',
  'policy.target_not_profiled': 'целевая колонка не профилирована',
  'policy.validation_incomplete': 'проверка не завершена',
  'policy.version_not_reviewable': 'версия отклонена или отозвана',
};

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
    return `AUC ${fmt(part.auc)} · точность ${fmt(part.accuracy)} · Brier ${fmt(part.brier)} · строк ${part.rows ?? '—'}`;
  }
  return `RMSE ${fmt(part.rmse)} · MAE ${fmt(part.mae)} · R² ${fmt(part.r2)} · строк ${part.rows ?? '—'}`;
}

export function runMetrics(run: Pick<ExperimentalTrainingRunRead, 'metrics'>): { validation: string; test: string } {
  const metrics = (run.metrics ?? {}) as Record<string, Record<string, unknown>>;
  return { validation: metricSummary(metrics.validation), test: metricSummary(metrics.test) };
}

export type ExperimentGate = { allowed: boolean; reasons: string[] };

/** Что держатель права может сделать сейчас; обычный администратор видит только пояснение. */
export function experimentGate(r: ExperimentalReadinessRead | undefined, action: 'mapping' | 'prepare' | 'train'): ExperimentGate {
  if (!r) return { allowed: false, reasons: ['Проверки ещё загружаются'] };
  const reasons: string[] = [];
  if (!r.granted) reasons.push('Действие выполняет только учётная запись с отдельным правом experimental_ml');
  if (!r.eligible) reasons.push(`Набор не прошёл проверки: ${r.blockers.map((b) => blockerLabel(b.code)).join('; ')}`);
  if (action === 'mapping' && r.approved_mapping_id) reasons.push('Mapping держателя уже утверждён');
  if (action !== 'mapping' && !r.approved_mapping_id) reasons.push('Сначала нужен mapping держателя');
  if (action === 'train' && r.preparation_status !== 'succeeded') reasons.push('Сначала нужна успешная подготовка данных');
  if (action === 'train' && !r.experimental_training_enabled) reasons.push('Экспериментальное обучение выключено на сервере или в базе данных');
  const allowed = action === 'mapping' ? r.can_create_mapping : action === 'prepare' ? r.can_prepare : r.can_train;
  return { allowed, reasons: allowed ? [] : reasons };
}

export function shortChecksum(value: string | null | undefined): string {
  return value ? `${value.slice(0, 12)}…` : '—';
}
