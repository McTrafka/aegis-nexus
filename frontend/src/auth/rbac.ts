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

// --- Объектные правила чтения модели инфраструктуры ---
//
// GET /models/{id} и GET /models/{id}/components в permissions.json не требуют фиксированного
// права: backend проверяет его по статусу модели (routers/infrastructure.py,
// _require_model_read и _require_content_read). Здесь — зеркало этих правил, чтобы не
// выполнять заведомо запрещённый запрос. Окончательная проверка — сервер (HTTP 403).

const MODEL_READ_BY_STATUS: Record<string, string> = {
  draft: 'draft_model:read',
  validating: 'draft_model:read',
  published: 'published_model:read',
  archived: 'model:publish',
};

const MODEL_CONTENT_READ_BY_STATUS: Record<string, string> = {
  draft: 'infrastructure_draft:manage',
  validating: 'infrastructure_draft:manage',
  published: 'infrastructure_published:read',
  archived: 'model:publish',
};

/** Может ли роль прочитать модель хотя бы в одном статусе (иначе GET /models/{id} не выполняется). */
export function canReadAnyModel(user: UserSummary | null | undefined): boolean {
  const have = userPermissions(user);
  return Object.values(MODEL_READ_BY_STATUS).some((p) => have.has(p));
}

/** Может ли роль прочитать модель в этом статусе. */
export function canReadModel(user: UserSummary | null | undefined, status: string): boolean {
  const p = MODEL_READ_BY_STATUS[status];
  return !!p && userPermissions(user).has(p);
}

/** Может ли роль прочитать состав (компоненты) модели в этом статусе. */
export function canReadModelContent(user: UserSummary | null | undefined, status: string): boolean {
  const p = MODEL_CONTENT_READ_BY_STATUS[status];
  return !!p && userPermissions(user).has(p);
}
