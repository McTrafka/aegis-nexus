// Ядро мультиязычности: текущий язык, перевод по ключу, форматные локали.
//
// Язык хранится в localStorage (aegis.lang), по умолчанию — русский. При смене языка
// дерево страниц перемонтируется (см. Root в App.tsx), поэтому t() можно вызывать в любом
// коде, который выполняется при рендере, в том числе в lib/*.ts. Нельзя только вызывать t()
// на верхнем уровне модуля: значение вычислится один раз и не сменится — используйте
// функции или lazyRecord().

import { useSyncExternalStore } from 'react';
import type { Lang, Msg, Params } from './define';
import { MESSAGES } from './messages';

export type { Lang, Msg, Params } from './define';
export { defineMessages, pluralEn, pluralRu } from './define';

export const LANGS: readonly Lang[] = ['ru', 'en', 'kk'];
export const DEFAULT_LANG: Lang = 'ru';
export const LANG_STORAGE_KEY = 'aegis.lang';

/** Локаль для Intl (числа, даты, сортировка). */
export const LANG_LOCALE: Record<Lang, string> = { ru: 'ru-RU', en: 'en-US', kk: 'kk-KZ' };

/** Подпись языка на самом языке — так её узнает носитель. */
export const LANG_NAME: Record<Lang, string> = { ru: 'Русский', en: 'English', kk: 'Қазақша' };
export const LANG_SHORT: Record<Lang, string> = { ru: 'RU', en: 'EN', kk: 'KK' };

export function isLang(v: unknown): v is Lang {
  return typeof v === 'string' && (LANGS as readonly string[]).includes(v);
}

function readStored(): Lang {
  try {
    const v = typeof localStorage !== 'undefined' ? localStorage.getItem(LANG_STORAGE_KEY) : null;
    return isLang(v) ? v : DEFAULT_LANG;
  } catch {
    return DEFAULT_LANG;
  }
}

let current: Lang = readStored();
const listeners = new Set<() => void>();

function syncDocument() {
  if (typeof document !== 'undefined') document.documentElement.lang = current;
}
syncDocument();

export function getLang(): Lang {
  return current;
}

export function setLang(lang: Lang): void {
  if (!isLang(lang) || lang === current) return;
  current = lang;
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch {
    // приватный режим браузера: язык действует до перезагрузки
  }
  syncDocument();
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** Текущий язык в React; компонент перерисуется при смене. */
export function useLang(): Lang {
  return useSyncExternalStore(subscribe, getLang, getLang);
}

export function locale(): string {
  return LANG_LOCALE[current];
}

/** Сравнение строк по правилам текущего языка — для сортировки названий. */
export function compareText(a: string, b: string): number {
  return a.localeCompare(b, locale());
}

// --- ключи ---

type Dict = typeof MESSAGES;
type SectionKeys<S extends keyof Dict> = `${S & string}.${keyof Dict[S]['ru'] & string}`;
/** Все ключи словаря вида «раздел.ключ»; опечатка — ошибка компиляции. */
export type MsgKey = { [S in keyof Dict]: SectionKeys<S> }[keyof Dict];

function interpolate(s: string, p: Params): string {
  return s.replace(/\{(\w+)\}/g, (m, k: string) => (k in p ? String(p[k]) : m));
}

function lookup(lang: Lang, section: string, key: string): Msg | undefined {
  const sec = (MESSAGES as unknown as Record<string, Record<Lang, Record<string, Msg>>>)[section];
  return sec?.[lang]?.[key] ?? sec?.ru?.[key];
}

/** Перевод по ключу «раздел.ключ» на текущий язык; при отсутствии — русский, затем сам ключ. */
export function t(key: MsgKey, params?: Params): string {
  return tIn(current, key, params);
}

/** Перевод на заданный язык (для тестов и подписей переключателя). */
export function tIn(lang: Lang, key: MsgKey, params?: Params): string {
  const dot = key.indexOf('.');
  const m = lookup(lang, key.slice(0, dot), key.slice(dot + 1));
  if (m === undefined) return key;
  if (typeof m === 'function') return m(params ?? {});
  return params ? interpolate(m, params) : m;
}

/** Разделы со словарями серверных сообщений: ключ — code или английский текст сервера, не идентификатор. */
export type ServerSection = 'problemTitle' | 'problemDetail' | 'problemFallback';

type SectionDict = Record<Lang, Record<string, Msg>>;

function serverSection(section: ServerSection): SectionDict {
  return (MESSAGES as unknown as Record<string, SectionDict>)[section];
}

const hasOwn = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);

/** Все ключи раздела серверных сообщений (русский словарь — источник ключей). */
export function serverKeys(section: ServerSection): string[] {
  return Object.keys(serverSection(section).ru);
}

/**
 * Перевод по произвольному ключу раздела на заданный язык (по умолчанию — текущий).
 * Возвращает undefined, если ключа нет: серверный code или текст может быть новым.
 */
export function tryT(section: ServerSection, key: string, params?: Params, lang: Lang = current): string | undefined {
  const sec = serverSection(section);
  if (!hasOwn(sec.ru, key)) return undefined;
  const m = (hasOwn(sec[lang], key) ? sec[lang][key] : undefined) ?? sec.ru[key];
  if (typeof m === 'function') return m(params ?? {});
  return params ? interpolate(m, params) : m;
}

/**
 * Объект-словарь, значения которого переводятся при каждом обращении.
 * Для прежних констант вида `const X_LABEL: Record<K, string> = {...}`:
 * `X_LABEL[k]`, Object.keys/entries продолжают работать, а текст следует за языком.
 */
export function lazyRecord<K extends string>(map: Record<K, () => string>): Record<K, string> {
  const out = {} as Record<K, string>;
  for (const k of Object.keys(map) as K[]) {
    Object.defineProperty(out, k, { enumerable: true, get: map[k] });
  }
  return out;
}
