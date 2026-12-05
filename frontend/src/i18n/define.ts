// Описание словарей. Без импортов, чтобы файлы словарей не создавали циклов с core.ts.

export type Lang = 'ru' | 'en' | 'kk';

export type Params = Record<string, string | number>;

/**
 * Сообщение: строка с подстановками {name} или функция — для плюралов и фраз,
 * где порядок слов зависит от языка.
 */
export type Msg = string | ((p: Params) => string);

/**
 * Раздел словаря. Русский — источник ключей; английский и казахский обязаны
 * содержать ровно те же ключи (проверяется компилятором).
 */
export function defineMessages<const T extends Record<string, Msg>>(
  ru: T,
  en: { [K in keyof T]: Msg },
  kk: { [K in keyof T]: Msg },
): { ru: T; en: { [K in keyof T]: Msg }; kk: { [K in keyof T]: Msg } } {
  return { ru, en, kk };
}

/** Русские формы множественного числа: 1 актив, 2 актива, 5 активов. */
export function pluralRu(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}

/** Английские формы: 1 asset, 2 assets. */
export function pluralEn(n: number, one: string, other: string): string {
  return Math.abs(n) === 1 ? one : other;
}
