// Уточнение заголовка вкладки для страницы с динамическим содержимым (например, «Запуск 796a1d4f»).
// Каркас (Shell) собирает заголовок по маршруту; страница сообщает только уточнение, поэтому порядок
// эффектов родителя и потомка не важен.

import { useEffect, useSyncExternalStore } from 'react';
import { t } from '../i18n/core';

let detail: string | null = null;
const listeners = new Set<() => void>();

function set(next: string | null) {
  if (next === detail) return;
  detail = next;
  listeners.forEach((l) => l());
}

export function useTitleDetailValue(): string | null {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => {
        listeners.delete(cb);
      };
    },
    () => detail,
    () => null,
  );
}

/** Задаёт уточнение заголовка вкладки на время жизни страницы. */
export function useTitleDetail(value: string | null) {
  useEffect(() => {
    set(value);
    return () => set(null);
  }, [value]);
}

/** Уточнение для карточки запуска: «Запуск <короткий id>». */
export const runTitleDetail = (runId: string): string | null => (runId ? t('common.runTitle', { id: runId.slice(0, 8) }) : null);
