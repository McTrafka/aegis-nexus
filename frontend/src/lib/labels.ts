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

export const MODEL_STATUS_LABEL: Record<string, string> = {
  draft: 'черновик',
  validating: 'на проверке',
  published: 'опубликована',
  archived: 'в архиве',
};

export const RISK_STATUS_LABEL: Record<string, string> = {
  identified: 'выявлен',
  assessed: 'оценён',
  treatment_planned: 'запланированы меры',
  accepted: 'принят',
  closed: 'закрыт',
};

export function label(map: Record<string, string>, value: string | null | undefined): string {
  if (!value) return '—';
  return map[value] ?? value;
}

export function roleLabel(role: RoleName): string {
  return ROLE_LABEL[role] ?? role;
}
