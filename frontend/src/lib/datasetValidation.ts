// Первичная проверка внешнего датасета: причина отказа по failure_code задачи проверки.

/** Подписи кодов отказа первичной проверки файла. */
const VALIDATION_FAILURE_LABEL: Record<string, string> = {
  'schema.column_name_invalid': 'В заголовке файла есть недопустимое имя колонки',
  'schema.header_mismatch': 'Заголовок файла не совпадает с ожидаемым',
  'schema.type_mismatch': 'Значение не соответствует типу колонки',
  'limits.rows_exceeded': 'Превышен лимит строк',
  'limits.timeout': 'Превышено время проверки',
  'limits.memory': 'Не хватило памяти при проверке',
  internal_error: 'Внутренняя ошибка проверки',
};

export const HEADER_REQUIREMENTS =
  'Первая строка файла — заголовок. Имена колонок должны быть непустыми, уникальными и без управляющих символов; безопаснее использовать латиницу, цифры и «_».';

export interface InitialValidation {
  /** Первичная проверка запускалась и не завершилась ошибкой воркера. */
  done: boolean;
  /** Первичная проверка отклонила файл — причина по failure_code. */
  rejected: { code: string | null; reason: string } | null;
}

type JobLike = { based_on_version_id: string | null; status: string; outcome: string | null; failure_code: string | null };

export function describeValidationFailure(code: string | null | undefined): string {
  if (!code) return 'Файл не прошёл проверку';
  return VALIDATION_FAILURE_LABEL[code] ?? `Файл не прошёл проверку (${code})`;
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
