// Русские подписи для значений, которые API передаёт кодами (роли, уровни риска, статусы).
// Неизвестное значение возвращается как есть — без догадок.

import type { RoleName } from '../api/types';

export const ROLE_LABEL: Record<RoleName, string> = {
  Admin: 'Администратор',
  Modeler: 'Моделирование инфраструктуры',
  Analyst: 'Аналитик рисков',
  Viewer: 'Наблюдатель',
};

export const BAND_LABEL: Record<string, string> = {
  critical: 'критический',
  high: 'высокий',
  medium: 'средний',
  low: 'низкий',
};

export const RUN_STATUS_LABEL: Record<string, string> = {
  queued: 'в очереди',
  running: 'выполняется',
  cancel_requested: 'отменяется',
  completed: 'завершён',
  failed: 'ошибка',
  cancelled: 'отменён',
};

/** Состояния активов в результате моделирования. */
export const COMPONENT_STATE_LABEL: Record<string, string> = {
  failed: 'отказ',
  recovered: 'восстановлен',
  recovering: 'восстанавливается',
  degraded: 'работает с ограничениями',
};

/** Окружение сервера (VersionResponse.environment). */
export const ENVIRONMENT_LABEL: Record<string, string> = {
  test: 'тестовое',
  local: 'локальное',
  development: 'разработка',
  staging: 'предпромышленное',
  production: 'промышленное',
};

export const MODEL_STATUS_LABEL: Record<string, string> = {
  draft: 'черновик',
  validating: 'на проверке',
  published: 'опубликована',
  archived: 'в архиве',
};

export const RISK_STATUS_LABEL: Record<string, string> = {
  identified: 'выявлен',
  assessed: 'оценён',
  treatment_planned: 'запланировано реагирование',
  accepted: 'принят',
  closed: 'закрыт',
};

/** Категории риска — только значения из OpenAPI (RiskCreate/RiskUpdate.category и фильтр GET /risks). */
export const RISK_CATEGORY_LABEL: Record<string, string> = {
  cyber: 'кибербезопасность',
  availability: 'доступность',
  confidentiality: 'конфиденциальность',
  integrity: 'целостность',
  third_party: 'третьи стороны',
  compliance: 'соответствие требованиям',
  operational: 'операционная деятельность',
};

/** Тип ответа на риск (ActionCreate.action_type). */
export const ACTION_TYPE_LABEL: Record<string, string> = {
  mitigate: 'снизить',
  transfer: 'передать',
  accept: 'принять',
  avoid: 'избежать',
};

/** Статус меры реагирования (ActionUpdate.status). */
export const ACTION_STATUS_LABEL: Record<string, string> = {
  planned: 'запланирована',
  in_progress: 'выполняется',
  completed: 'завершена',
  cancelled: 'отменена',
};

/** Критичность актива (ComponentRead.criticality) — те же уровни, что у риска. */
export const CRITICALITY_LABEL: Record<string, string> = BAND_LABEL;

/** Вид связи между активами (DependencyRead.dependency_type). */
export const DEPENDENCY_TYPE_LABEL: Record<string, string> = {
  hard: 'без него не работает',
  soft: 'работает с ограничениями',
  data: 'получает данные',
  control: 'управление и доступ',
  capacity: 'зависит по мощности',
};

export function label(map: Record<string, string>, value: string | null | undefined): string {
  if (!value) return '—';
  return map[value] ?? value;
}

export function roleLabel(role: RoleName): string {
  return ROLE_LABEL[role] ?? role;
}

/** Подпись с заглавной буквы — для бейджей и заголовков («Высокий», «Выявлен»). */
export function labelCap(map: Record<string, string>, value: string | null | undefined): string {
  const t = label(map, value);
  return t.charAt(0).toLocaleUpperCase('ru-RU') + t.slice(1);
}

/** Возможности ML-сервиса (ml-capabilities): ключ API остаётся в подсказке. */
export const ML_CAPABILITY_LABEL: Record<string, string> = {
  synthetic_only: 'Только синтетические данные',
  local_execution: 'Локальный расчёт',
};

/** Подпись возможности; неизвестный ключ возвращается как есть. */
export const capabilityLabel = (key: string): string => ML_CAPABILITY_LABEL[key] ?? key;
