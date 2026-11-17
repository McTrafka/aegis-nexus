// Клиентский RBAC — зеркало backend RBAC, а не собственная матрица.
//
// Источник: contract/permissions.json, который генерирует scripts/export_frontend_permissions.py
// из backend (ROLE_PERMISSIONS + require_permission каждого маршрута). Backend-тест
// test_frontend_permissions_sync падает, если файл устарел.
//
// UI проверяет право на ту операцию API, которую собирается вызвать, и только скрывает/отключает
// элементы. Окончательная проверка — сервер (HTTP 403).

import permissionsJson from '../../contract/permissions.json';
import type { RoleName, UserSummary } from '../api/types';

interface PermissionsFile {
  roles: Record<RoleName, string[]>;
  operations: Record<string, string[]>;
}

const PERMISSIONS = permissionsJson as unknown as PermissionsFile;

/** Операция API в форме «METHOD /api/v1/path/{param}» — как в OpenAPI. */
export type Operation = keyof typeof permissionsJson.operations;

const ROLE_ORDER: RoleName[] = ['Admin', 'Modeler', 'Analyst', 'Viewer'];

export function userRoles(user: UserSummary | null | undefined): RoleName[] {
  if (!user) return [];
  const set = new Set<string>(user.roles);
  return ROLE_ORDER.filter((r) => set.has(r));
}

/** Права пользователя (объединение прав всех его ролей). */
export function userPermissions(user: UserSummary | null | undefined): Set<string> {
  const out = new Set<string>();
  for (const role of userRoles(user)) for (const p of PERMISSIONS.roles[role] ?? []) out.add(p);
  return out;
}

/**
 * Может ли пользователь вызвать операцию. Пустой список прав у операции означает, что backend
 * требует только аутентификацию или проверяет доступ по объекту (например, draft/published).
 */
export function can(user: UserSummary | null | undefined, op: Operation): boolean {
  if (!user) return false;
  const required = PERMISSIONS.operations[op];
  if (!required) return false;
  const have = userPermissions(user);
  return required.every((p) => have.has(p));
}

/** Роли, которым backend разрешает операцию (для подсказки «кто выполняет этот шаг»). */
export function rolesAllowed(op: Operation): RoleName[] {
  const required = PERMISSIONS.operations[op];
  if (!required) return [];
  return ROLE_ORDER.filter((r) => required.every((p) => (PERMISSIONS.roles[r] ?? []).includes(p)));
}

export function knownOperations(): string[] {
  return Object.keys(PERMISSIONS.operations);
}
