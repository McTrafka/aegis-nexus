// Черновик мастера запуска в sessionStorage: переживает перезагрузку страницы, но не вкладку.
// Любой доступ к хранилищу обёрнут в try/catch — мастер работает и без него.

import type { LaunchDraft } from './simulationLaunch';

export const LAUNCH_DRAFT_KEY = 'aegis.launchDraft.v1';

export interface StoredLaunchDraft {
  step: string;
  draft: LaunchDraft;
}

const DRAFT_FIELDS: Array<keyof LaunchDraft> = ['modelId', 'scenarioVersionId', 'parameterSetId', 'kind', 'controlSetId', 'seed', 'iterations'];

export function saveLaunchDraft(value: StoredLaunchDraft, storage: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try {
    storage?.setItem(LAUNCH_DRAFT_KEY, JSON.stringify(value));
  } catch {
    /* хранилище недоступно — черновик не сохраняется */
  }
}

export function loadLaunchDraft(validSteps: readonly string[], storage: Pick<Storage, 'getItem'> | null = safeStorage()): StoredLaunchDraft | null {
  try {
    const raw = storage?.getItem(LAUNCH_DRAFT_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as { step?: unknown; draft?: Record<string, unknown> };
    if (typeof v.step !== 'string' || !validSteps.includes(v.step) || !v.draft || typeof v.draft !== 'object') return null;
    for (const f of DRAFT_FIELDS) if (typeof v.draft[f] !== 'string') return null;
    return { step: v.step, draft: v.draft as unknown as LaunchDraft };
  } catch {
    return null;
  }
}

export function clearLaunchDraft(storage: Pick<Storage, 'removeItem'> | null = safeStorage()): void {
  try {
    storage?.removeItem(LAUNCH_DRAFT_KEY);
  } catch {
    /* ignore */
  }
}

function safeStorage(): Storage | null {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage;
  } catch {
    return null;
  }
}
