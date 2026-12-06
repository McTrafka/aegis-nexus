import { afterEach, describe, expect, it } from 'vitest';
import { LANGS, serverKeys, setLang, tryT } from './core';
import { localizeProblem, fieldErrors } from '../api/problem';
import catalog from './problemCatalog.json';

afterEach(() => setLang('ru'));

interface CatalogEntry {
  title: string;
  details: string[];
  detail_patterns?: string[];
  dynamic_detail?: boolean;
}
const codes = catalog.codes as Record<string, CatalogEntry>;

/** «{}» из каталога -> «{0}», «{1}»: так записаны подстановки в словаре. */
const numbered = (pattern: string) => {
  let i = 0;
  return pattern.replace(/\{\}/g, () => `{${i++}}`);
};

describe('каталог серверных сообщений и словари problems.ts', () => {
  it('в каталоге есть коды, варианты и динамические коды', () => {
    expect(Object.keys(codes).length).toBeGreaterThan(150);
    expect(Object.values(codes).some((c) => c.details.length > 1)).toBe(true);
    expect(Object.values(codes).some((c) => c.dynamic_detail)).toBe(true);
  });

  it.each(LANGS)('каждый code, вариант detail и шаблон переведён (%s)', (lang) => {
    for (const [code, entry] of Object.entries(codes)) {
      const title = tryT('problemTitle', code, undefined, lang);
      expect(title, `title ${code} (${lang})`).toBeTruthy();
      for (const detail of entry.details) {
        expect(tryT('problemDetail', detail, undefined, lang), `detail «${detail}» (${lang})`).toBeTruthy();
      }
      for (const pattern of entry.detail_patterns ?? []) {
        expect(tryT('problemDetail', numbered(pattern), undefined, lang), `pattern «${pattern}» (${lang})`).toBeTruthy();
      }
      if (entry.dynamic_detail) {
        expect(tryT('problemFallback', code, undefined, lang), `fallback ${code} (${lang})`).toBeTruthy();
      }
    }
  });

  it('русские переводы не совпадают с английским текстом сервера', () => {
    for (const [code, entry] of Object.entries(codes)) {
      expect(tryT('problemTitle', code, undefined, 'ru')).not.toBe(entry.title);
      for (const detail of entry.details) {
        expect(tryT('problemDetail', detail, undefined, 'ru'), detail).not.toBe(detail);
      }
    }
  });

  it('в словарях нет лишних code и текстов, которых нет в каталоге', () => {
    const titles = Object.keys(codes);
    const details = new Set(
      Object.values(codes).flatMap((c) => [...c.details, ...(c.detail_patterns ?? []).map(numbered)]),
    );
    for (const k of serverKeys('problemTitle')) expect(titles, `title ${k}`).toContain(k);
    for (const k of serverKeys('problemDetail')) expect(details.has(k), `detail ${k}`).toBe(true);
    for (const k of serverKeys('problemFallback')) expect(codes[k]?.dynamic_detail, `fallback ${k}`).toBe(true);
  });
});

describe('localizeProblem', () => {
  it('переводит известный code и detail', () => {
    const r = localizeProblem({ code: 'run.not_found', title: 'Simulation run not found', detail: 'The requested run was not found' });
    expect(r.title).toBe('Запуск не найден');
    expect(r.detail).toBe('Запрошенный запуск не найден.');
    expect(r.serverTitle).toBe('Simulation run not found');
    expect(r.serverDetail).toBe('The requested run was not found');
  });

  it('различает варианты detail одного code', () => {
    const base = { code: 'resource.precondition_required', title: 'If-Match required' };
    const a = localizeProblem({ ...base, detail: 'Supply the current ETag before publishing this resource' });
    const b = localizeProblem({ ...base, detail: 'Supply the current ETag before updating this resource' });
    expect(a.detail).toContain('публикацией');
    expect(b.detail).toContain('изменением');
    expect(a.detail).not.toBe(b.detail);
  });

  it('подставляет значения в шаблонные detail (f-строки сервера)', () => {
    const r = localizeProblem({ code: 'llm_draft.unavailable', detail: 'The local model server returned HTTP 502' });
    expect(r.detail).toBe('Локальный сервер модели вернул ошибку HTTP 502.');
    const f = localizeProblem({ code: 'import.empty_file', detail: 'assets.csv is empty' });
    expect(f.detail).toBe('Файл «assets.csv» пуст.');
  });

  it('динамический detail известного кода заменяется общим пояснением', () => {
    const r = localizeProblem({ code: 'ml.training_rejected', title: 'ML training rejected', detail: 'No samples after filtering' });
    expect(r.title).toBe('Обучение отклонено');
    expect(r.detail).toContain('Подробности — в тексте сервера');
    expect(r.serverDetail).toBe('No samples after filtering');
  });

  it('неизвестный code и текст остаются как пришли с сервера', () => {
    const r = localizeProblem({ code: 'brand.new_code', title: 'Brand new', detail: 'Something new happened' });
    expect(r).toEqual({ title: 'Brand new', detail: 'Something new happened', serverTitle: undefined, serverDetail: undefined });
  });

  it('известный code с новым текстом detail: заголовок переведён, detail — серверный', () => {
    const r = localizeProblem({ code: 'run.not_found', title: 'Simulation run not found', detail: 'A brand new wording' });
    expect(r.title).toBe('Запуск не найден');
    expect(r.detail).toBe('A brand new wording');
  });

  it('безопасно относится к служебным именам в detail', () => {
    expect(localizeProblem({ detail: 'constructor' }).detail).toBe('constructor');
    expect(localizeProblem({ detail: '__proto__' }).detail).toBe('__proto__');
  });

  it('следует за сменой языка', () => {
    const p = { code: 'auth.invalid_credentials', title: 'Authentication failed', detail: 'Invalid username or password' };
    expect(localizeProblem(p).detail).toBe('Неверное имя пользователя или пароль.');
    setLang('en');
    expect(localizeProblem(p).title).toBe('Sign-in failed');
    expect(localizeProblem(p).detail).toBe('Invalid username or password');
    setLang('kk');
    expect(localizeProblem(p).detail).toBe('Пайдаланушы аты немесе құпиясөз қате.');
    expect(localizeProblem(p, 'ru').title).toBe('Не удалось войти');
  });
});

describe('fieldErrors: сообщения pydantic', () => {
  const run = (item: Record<string, unknown>) => fieldErrors({ errors: [{ loc: ['body', 'name'], ...item }] })[0];

  it('переводит по type и подставляет числа из ctx', () => {
    expect(run({ type: 'missing', msg: 'Field required' }).message).toBe('Обязательное поле');
    expect(run({ type: 'string_too_short', msg: 'x', ctx: { min_length: 3 } }).message).toBe('Слишком коротко: минимум 3 симв.');
    expect(run({ type: 'string_too_long', msg: 'x', ctx: { max_length: 10 } }).message).toBe('Слишком длинно: максимум 10 симв.');
    expect(run({ type: 'greater_than_equal', msg: 'x', ctx: { ge: 1 } }).message).toBe('Значение должно быть не меньше 1');
    expect(run({ type: 'less_than_equal', msg: 'x', ctx: { le: 5 } }).message).toBe('Значение должно быть не больше 5');
    expect(run({ type: 'enum', msg: 'x', ctx: { expected: "'a' or 'b'" } }).message).toBe("Допустимые значения: 'a' or 'b'");
    for (const type of ['int_parsing', 'float_parsing', 'uuid_parsing', 'json_invalid', 'extra_forbidden', 'string_pattern_mismatch']) {
      expect(run({ type, msg: 'Server text' }).message, type).not.toBe('Server text');
    }
  });

  it('value_error сохраняет текст валидатора', () => {
    expect(run({ type: 'value_error', msg: 'Value error, must be positive' }).message).toBe('Недопустимое значение: must be positive');
  });

  it('неизвестный type и тип без нужного ctx оставляют текст сервера', () => {
    expect(run({ type: 'some_new_type', msg: 'Server text' }).message).toBe('Server text');
    expect(run({ type: 'string_too_short', msg: 'Server text' }).message).toBe('Server text');
  });

  it('следует за языком', () => {
    setLang('en');
    expect(run({ type: 'missing', msg: 'Field required' }).message).toBe('Required field');
    setLang('kk');
    expect(run({ type: 'missing', msg: 'Field required' }).message).toBe('Міндетті өріс');
  });
});
