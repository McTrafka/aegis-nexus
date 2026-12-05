import { afterEach, describe, expect, it } from 'vitest';
import { getLang, lazyRecord, LANGS, setLang, t, tIn } from './core';
import { MESSAGES } from './messages';
import { pluralRu } from './define';
import { formatMinutes } from '../lib/format';

afterEach(() => setLang('ru'));

describe('i18n core', () => {
  it('русский — язык по умолчанию', () => {
    expect(getLang()).toBe('ru');
    expect(t('shell.logout')).toBe('Выйти');
  });

  it('переключает язык и подставляет параметры', () => {
    setLang('en');
    expect(t('shell.server', { state: 'ok' })).toBe('Server: ok');
    setLang('kk');
    expect(t('shell.logout')).toBe('Шығу');
  });

  it('форматирование следует за языком', () => {
    expect(formatMinutes(90)).toBe('1 ч 30 мин');
    setLang('en');
    expect(formatMinutes(90)).toBe('1 h 30 min');
    setLang('kk');
    expect(formatMinutes(30)).toBe('30 мин');
  });

  it('lazyRecord пересчитывает значения при смене языка', () => {
    const r = lazyRecord({ a: () => t('shell.logout') });
    expect(r.a).toBe('Выйти');
    setLang('en');
    expect(r.a).toBe('Sign out');
    expect(Object.keys(r)).toEqual(['a']);
  });

  it('pluralRu', () => {
    expect([1, 2, 5, 11, 21, 22].map((n) => pluralRu(n, 'a', 'b', 'c'))).toEqual(['a', 'b', 'c', 'c', 'a', 'b']);
  });

  it('во всех разделах en и kk содержат ровно ключи ru, без пустых строк', () => {
    for (const [name, sec] of Object.entries(MESSAGES)) {
      const ru = Object.keys(sec.ru).sort();
      for (const lang of LANGS) {
        const dict = sec[lang] as Record<string, unknown>;
        expect(Object.keys(dict).sort(), `${name}.${lang}`).toEqual(ru);
        for (const [k, v] of Object.entries(dict)) {
          expect(v === '' || v === undefined, `${name}.${k} (${lang})`).toBe(false);
        }
      }
    }
  });

  it('tIn не меняет текущий язык', () => {
    expect(tIn('en', 'shell.logout')).toBe('Sign out');
    expect(getLang()).toBe('ru');
  });
});
