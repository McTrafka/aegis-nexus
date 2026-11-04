import { describe, expect, it } from 'vitest';
import { fieldErrors, statusHint, toProblem } from './problem';

describe('toProblem', () => {
  it('сохраняет поля problem+json', () => {
    const p = toProblem(422, { title: 'Invalid', status: 422, code: 'validation', detail: 'Bad', correlation_id: 'abc' });
    expect(p.code).toBe('validation');
    expect(p.correlation_id).toBe('abc');
    expect(p.detail).toBe('Bad');
  });

  it('удаляет stack trace', () => {
    const p = toProblem(500, { detail: 'boom', stack: 'Error at foo.py:1', traceback: '...' });
    expect(p.stack).toBeUndefined();
    expect(p.traceback).toBeUndefined();
  });

  it('не показывает HTML / traceback из текстового тела', () => {
    const p = toProblem(500, 'Traceback (most recent call last): File "x.py"');
    expect(p.detail).toBeUndefined();
    expect(p.title).toBe('Внутренняя ошибка сервера');
  });

  it('подставляет заголовок по статусу и correlation id из заголовка', () => {
    const p = toProblem(503, null, 'corr-9');
    expect(p.title).toBe('Сервис временно недоступен');
    expect(p.correlation_id).toBe('corr-9');
  });

  it('FastAPI-формат detail: [...] переносится в errors', () => {
    const p = toProblem(422, { detail: [{ loc: ['body', 'iterations'], msg: 'must be > 0' }] });
    expect(fieldErrors(p)).toEqual([{ field: 'iterations', message: 'must be > 0' }]);
  });
});

describe('fieldErrors', () => {
  it('поддерживает объект {field: [msg]}', () => {
    expect(fieldErrors({ errors: { name: ['required'] } })).toEqual([{ field: 'name', message: 'required' }]);
  });
  it('поддерживает JSON pointer', () => {
    expect(fieldErrors({ errors: [{ pointer: '/params/seed', detail: 'bad' }] })).toEqual([
      { field: 'params.seed', message: 'bad' },
    ]);
  });
});

describe('statusHint', () => {
  it('есть подсказки для статусов из ТЗ', () => {
    for (const s of [401, 403, 404, 405, 409, 422, 428, 429, 500, 502, 503]) expect(typeof statusHint(s)).toBe('string');
  });
});
