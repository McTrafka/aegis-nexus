// V14.6b: задачи подготовки данных внешнего датасета (prepare). Это НЕ обучение модели:
// worker делает детерминированное разбиение по группам и рассчитывает параметры предобработки
// только на train. Результат — агрегаты и checksum; значения датасета не возвращаются.

import type { PrepJobRead, PrepJobStatus, PrepResult } from '../api/types';

export const PREP_STATUS_LABEL: Record<PrepJobStatus, string> = {
  queued: 'В очереди',
  running: 'Выполняется',
  succeeded: 'Готово',
  failed: 'Ошибка',
  cancelled: 'Отменена',
};

export const PREP_FAILURE_LABEL: Record<NonNullable<PrepJobRead['failure_code']>, string> = {
  'checksum_drift.mapping': 'Mapping изменился после постановки задачи',
  'checksum_drift.profile': 'Профиль датасета изменился',
  'checksum_drift.policy_snapshot': 'Состояние governance датасета изменилось',
  'checksum_drift.asset': 'Файл датасета в карантине изменился',
  'checksum_drift.config': 'Конфигурация подготовки изменилась',
  'policy.blocked': 'Версия больше не допущена к внешнему обучению',
  'mapping.not_approved': 'Mapping больше не утверждён',
  'mapping.unsupported': 'Mapping не поддерживается подготовкой V14.6b',
  'accounting.row_count_mismatch': 'Число строк не совпало с профилем версии',
  'accounting.sum_mismatch': 'Строки частей не сходятся с прочитанными',
  'schema.header_mismatch': 'Заголовок файла не совпадает с профилем',
  'schema.type_mismatch': 'Значение не соответствует типу колонки',
  'split.group_overlap': 'Группа попала в несколько частей',
  'split.min_rows': 'Недостаточно строк в части разбиения',
  'limits.rows_exceeded': 'Превышен лимит строк',
  'limits.timeout': 'Превышено время выполнения',
  'limits.memory': 'Не хватило памяти',
  lease_expired: 'Worker перестал отвечать (истекла аренда)',
  internal_error: 'Внутренняя ошибка worker',
};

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
  if (!canRun) reasons.push('Ставить задачи подготовки может только администратор');
  if (!workerEnabled) reasons.push('Worker подготовки отключён на сервере (AEGIS_ML_WORKER_ENABLED=false)');
  if (!approvedMappingId) reasons.push('Нужен утверждённый feature mapping этой версии');
  if (approvedMappingId && jobs?.some((j) => j.mapping_id === approvedMappingId && isActivePrep(j))) {
    reasons.push('Для этого mapping уже есть активная задача');
  }
  return { allowed: reasons.length === 0, reasons };
}

/** Короткая сводка результата: только агрегаты. */
export function splitSummary(result: PrepResult | null | undefined): string {
  if (!result) return '—';
  const { train, validation, test } = result.rows;
  const excluded = Object.values(result.excluded ?? {}).reduce((a, b) => a + b, 0);
  return `train ${train} · validation ${validation} · test ${test}${excluded ? ` · исключено ${excluded}` : ''}`;
}

/** Строгий учёт строк: части + исключённые = прочитанные, пересечение групп = 0. */
export function accountingHolds(result: PrepResult | null | undefined): boolean {
  if (!result) return false;
  const parts = result.rows.train + result.rows.validation + result.rows.test;
  const excluded = Object.values(result.excluded ?? {}).reduce((a, b) => a + b, 0);
  return parts + excluded === result.rows_read && result.group_overlap === 0;
}
