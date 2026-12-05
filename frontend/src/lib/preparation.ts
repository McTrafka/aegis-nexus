// V14.6b: задачи подготовки данных внешнего датасета (prepare). Это НЕ обучение модели:
// worker делает детерминированное разбиение по группам и рассчитывает параметры предобработки
// только на train. Результат — агрегаты и checksum; значения датасета не возвращаются.

import type { PrepJobRead, PrepJobStatus, PrepResult } from '../api/types';
import { lazyRecord, t } from '../i18n/core';

export const PREP_STATUS_LABEL: Record<PrepJobStatus, string> = lazyRecord<PrepJobStatus>({
  queued: () => t('ml.psQueued'),
  running: () => t('ml.psRunning'),
  succeeded: () => t('ml.psSucceeded'),
  failed: () => t('ml.psFailed'),
  cancelled: () => t('ml.psCancelled'),
});

type FailureCode = NonNullable<PrepJobRead['failure_code']>;

export const PREP_FAILURE_LABEL: Record<FailureCode, string> = lazyRecord<FailureCode>({
  'checksum_drift.mapping': () => t('ml.pfDriftMapping'),
  'checksum_drift.profile': () => t('ml.pfDriftProfile'),
  'checksum_drift.policy_snapshot': () => t('ml.pfDriftPolicy'),
  'checksum_drift.asset': () => t('ml.pfDriftAsset'),
  'checksum_drift.config': () => t('ml.pfDriftConfig'),
  'policy.blocked': () => t('ml.pfPolicyBlocked'),
  'mapping.not_approved': () => t('ml.pfMappingNotApproved'),
  'mapping.unsupported': () => t('ml.pfMappingUnsupported'),
  'accounting.row_count_mismatch': () => t('ml.pfRowCountMismatch'),
  'accounting.sum_mismatch': () => t('ml.pfSumMismatch'),
  'schema.header_mismatch': () => t('ml.pfHeaderMismatch'),
  'schema.type_mismatch': () => t('ml.pfTypeMismatch'),
  'split.group_overlap': () => t('ml.pfGroupOverlap'),
  'split.min_rows': () => t('ml.pfMinRows'),
  'limits.rows_exceeded': () => t('ml.pfRowsExceeded'),
  'limits.timeout': () => t('ml.pfTimeout'),
  'limits.memory': () => t('ml.pfMemory'),
  lease_expired: () => t('ml.pfLeaseExpired'),
  internal_error: () => t('ml.pfInternal'),
});

export const ACTIVE_PREP_STATUSES: ReadonlySet<PrepJobStatus> = new Set(['queued', 'running']);

export function isActivePrep(job: Pick<PrepJobRead, 'status'>): boolean {
  return ACTIVE_PREP_STATUSES.has(job.status);
}

export interface PrepareGateInput {
  canRun: boolean;
  workerEnabled: boolean;
  approvedMappingId: string | null | undefined;
  jobs: ReadonlyArray<Pick<PrepJobRead, 'status' | 'mapping_id'>> | undefined;
}

/** Можно ли поставить задачу подготовки и почему нет (подсказки для Admin). */
export function prepareGate({ canRun, workerEnabled, approvedMappingId, jobs }: PrepareGateInput): { allowed: boolean; reasons: string[] } {
  const reasons: string[] = [];
  if (!canRun) reasons.push(t('ml.pgAdminOnly'));
  if (!workerEnabled) reasons.push(t('ml.pgWorkerOff'));
  if (!approvedMappingId) reasons.push(t('ml.pgNeedMapping'));
  if (approvedMappingId && jobs?.some((j) => j.mapping_id === approvedMappingId && isActivePrep(j))) {
    reasons.push(t('ml.pgActiveJob'));
  }
  return { allowed: reasons.length === 0, reasons };
}

/** Короткая сводка результата: только агрегаты. */
export function splitSummary(result: PrepResult | null | undefined): string {
  if (!result) return '—';
  const { train, validation, test } = result.rows;
  const excluded = Object.values(result.excluded ?? {}).reduce((a, b) => a + b, 0);
  return t('ml.splitSummary', { train, validation, test, excluded });
}

/** Строгий учёт строк: части + исключённые = прочитанные, пересечение групп = 0. */
export function accountingHolds(result: PrepResult | null | undefined): boolean {
  if (!result) return false;
  const parts = result.rows.train + result.rows.validation + result.rows.test;
  const excluded = Object.values(result.excluded ?? {}).reduce((a, b) => a + b, 0);
  return parts + excluded === result.rows_read && result.group_overlap === 0;
}
