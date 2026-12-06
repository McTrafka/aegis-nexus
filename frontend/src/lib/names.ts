// Понятные названия вместо идентификаторов: бизнес-сервисы и активы в графиках и таблицах.
// UUID остаётся только в подсказке (title) и в коротком виде рядом с названием.

import { t } from '../i18n/core';
import { shortId } from './format';
import type { NormalizedResult } from './result';
import { localizeData } from '../i18n/demoData';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Русское значение по умолчанию; для показа используется t('common.serviceFallback'). */
export const SERVICE_FALLBACK = 'Бизнес-сервис';

/** Название сервиса: из каталога модели, затем из результата; иначе «Бизнес-сервис» + короткий id. */
export function serviceLabel(
  s: { id: string; name?: string | null },
  names?: ReadonlyMap<string, string>,
): string {
  const known = names?.get(s.id)?.trim();
  if (known) return localizeData(known);
  const own = s.name?.trim();
  if (own && own !== s.id && !UUID_RE.test(own)) return localizeData(own);
  return `${t('common.serviceFallback')} ${shortId(s.id)}`;
}

/** Результат с названиями бизнес-сервисов из каталога модели (UUID в name не остаётся). */
export function withServiceNames(result: NormalizedResult, names?: ReadonlyMap<string, string>): NormalizedResult {
  return { ...result, services: result.services.map((s) => ({ ...s, name: serviceLabel(s, names) })) };
}

/** Короткий идентификатор для подписи рядом с названием; пусто, если id сам является названием. */
export function idHint(id: string, name: string): string | null {
  if (!id || id === name) return null;
  const short = shortId(id);
  return name.includes(short) ? null : short;
}

/** Подписи для графика: повторяющиеся или недоступные названия дополняются коротким id. */
export function chartLabels<T extends { id: string; name: string }>(items: readonly T[], unavailable: string): T[] {
  const count = new Map<string, number>();
  for (const i of items) count.set(i.name, (count.get(i.name) ?? 0) + 1);
  return items.map((i) => ((count.get(i.name) ?? 0) > 1 || i.name === unavailable ? { ...i, name: `${i.name} ${shortId(i.id)}` } : i));
}

/** Сокращает длинную подпись оси с многоточием. */
export function truncateLabel(text: string, max = 16): string {
  return text.length <= max ? text : `${text.slice(0, Math.max(1, max - 1)).trimEnd()}…`;
}
