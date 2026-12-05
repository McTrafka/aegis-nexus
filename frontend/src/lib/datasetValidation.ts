// Первичная проверка внешнего датасета: причина отказа по failure_code задачи проверки.

import { lazyRecord, t, tIn } from '../i18n/core';

/** Подписи кодов отказа первичной проверки файла. */
const VALIDATION_FAILURE_LABEL: Record<string, string> = lazyRecord({
  'schema.column_name_invalid': () => t('ml.vfColumnName'),
  'schema.header_mismatch': () => t('ml.vfHeaderMismatch'),
  'schema.type_mismatch': () => t('ml.vfTypeMismatch'),
  'limits.rows_exceeded': () => t('ml.vfRowsExceeded'),
  'limits.timeout': () => t('ml.vfTimeout'),
  'limits.memory': () => t('ml.vfMemory'),
  internal_error: () => t('ml.vfInternal'),
});

/** Русский эталон текста требований к заголовку; в интерфейсе используйте t('ml.headerRequirements'). */
export const HEADER_REQUIREMENTS = tIn('ru', 'ml.headerRequirements');

export interface InitialValidation {
  /** Первичная проверка запускалась и не завершилась ошибкой воркера. */
  done: boolean;
  /** Первичная проверка отклонила файл — причина по failure_code. */
  rejected: { code: string | null; reason: string } | null;
}

type JobLike = { based_on_version_id: string | null; status: string; outcome: string | null; failure_code: string | null };

export function describeValidationFailure(code: string | null | undefined): string {
  if (!code) return t('ml.validationFailed');
  return VALIDATION_FAILURE_LABEL[code] ?? t('ml.validationFailedCode', { code });
}

/**
 * Состояние первичной проверки. Другая target-колонка возможна только для принятого файла:
 * если проверка отклонила файл, показываем причину и просим загрузить файл заново.
 */
export function initialValidation(jobs: readonly JobLike[] | undefined): InitialValidation {
  const initial = jobs?.filter((j) => !j.based_on_version_id && j.status !== 'error') ?? [];
  if (initial.length === 0) return { done: false, rejected: null };
  const isRejected = (j: JobLike) => j.outcome === 'failed' || (j.status === 'completed' && !!j.failure_code);
  const accepted = initial.some((j) => !isRejected(j) && j.status === 'completed' && j.outcome !== null);
  const failed = initial.find(isRejected);
  if (failed && !accepted) return { done: true, rejected: { code: failed.failure_code, reason: describeValidationFailure(failed.failure_code) } };
  return { done: true, rejected: null };
}
