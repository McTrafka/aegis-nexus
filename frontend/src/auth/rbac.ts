// Клиентский RBAC. Используется только для скрытия/отключения элементов UI —
// окончательная проверка всегда на сервере.

import type { CurrentUser, RoleName } from '../api/types';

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
  | 'ml.predict';

// ASSUMED: матрица выведена из ролей в ТЗ. Если /auth/me возвращает `permissions`
// с теми же именами, они дополняют матрицу.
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

export function userRoles(user: CurrentUser | null | undefined): RoleName[] {
  if (!user) return [];
  const raw = [...(Array.isArray(user.roles) ? user.roles : []), ...(typeof user.role === 'string' ? [user.role] : [])];
  const out = new Set<RoleName>();
  for (const r of raw) {
    const name = String(r).replace(/^role[_:]/i, '').toLowerCase();
    const match = ROLE_ORDER.find((x) => x.toLowerCase() === name);
    if (match) out.add(match);
  }
  return ROLE_ORDER.filter((r) => out.has(r));
}

export function can(user: CurrentUser | null | undefined, perm: Permission): boolean {
  if (!user) return false;
  // Явные разрешения от сервера (если он их отдаёт) расширяют матрицу ролей.
  if (Array.isArray(user.permissions) && (user.permissions.includes(perm) || user.permissions.includes('*'))) {
    return true;
  }
  return userRoles(user).some((role) => {
    const p = MATRIX[role];
    return p === '*' || p.includes(perm);
  });
}
