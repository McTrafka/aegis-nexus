// Клиентский RBAC. Используется только для скрытия/отключения элементов UI —
// окончательная проверка всегда на сервере.

import type { RoleName, UserSummary } from '../api/types';

export type Permission =
  | 'model.create'
  | 'model.edit'
  | 'model.validate'
  | 'model.submit'
  | 'model.publish'
  | 'model.archive'
  | 'model.version'
  | 'model.import'
  | 'scenario.manage'
  | 'parameters.manage'
  | 'control.manage'
  | 'run.create'
  | 'run.cancel'
  | 'result.export'
  | 'ml.dataset.create'
  | 'ml.train'
  | 'ml.publish'
  | 'ml.predict'
  | 'result.approve';

// Матрица выведена из ролей ТЗ (п. 4). В OpenAPI 0.12.0-working права по операциям не описаны —
// UserSummary содержит только roles. Сервер остаётся окончательной точкой проверки (403).
const MATRIX: Record<RoleName, Permission[] | '*'> = {
  Admin: '*',
  Modeler: [
    'model.create', 'model.edit', 'model.validate', 'model.submit', 'model.version', 'model.import',
    'scenario.manage', 'parameters.manage', 'control.manage',
    'run.create', 'run.cancel', 'result.export',
    'ml.dataset.create', 'ml.train', 'ml.predict',
  ],
  Analyst: ['run.create', 'run.cancel', 'result.export', 'ml.dataset.create', 'ml.train', 'ml.predict'],
  Viewer: ['result.export'],
};

const ROLE_ORDER: RoleName[] = ['Admin', 'Modeler', 'Analyst', 'Viewer'];

export function userRoles(user: UserSummary | null | undefined): RoleName[] {
  if (!user) return [];
  const set = new Set<string>(user.roles);
  return ROLE_ORDER.filter((r) => set.has(r));
}

export function can(user: UserSummary | null | undefined, perm: Permission): boolean {
  if (!user) return false;
  return userRoles(user).some((role) => {
    const p = MATRIX[role];
    return p === '*' || p.includes(perm);
  });
}
