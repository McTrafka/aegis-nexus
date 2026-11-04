import { describe, expect, it } from 'vitest';
import { readyState } from './health';
import { ApiError } from '../api/problem';
import { csvCell, toCsv } from './csv';
import { shortChecksum, shortId } from './format';
import { can, userRoles } from '../auth/rbac';

describe('csv', () => {
  it('экранирует кавычки, запятые и переводы строк', () => {
    expect(csvCell('a,"b"\nc')).toBe('"a,""b""\nc"');
  });
  it('нейтрализует formula injection', () => {
    expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    expect(csvCell('@SUM(A1)')).toBe("'@SUM(A1)");
  });
  it('оставляет отрицательные числа числами', () => {
    expect(csvCell(-1.5)).toBe('-1.5');
  });
  it('toCsv добавляет BOM и CRLF', () => {
    const out = toCsv(['a', 'b'], [[1, null]]);
    expect(out.startsWith('﻿a,b\r\n1,')).toBe(true);
  });
});

describe('format', () => {
  it('сокращает UUID', () => expect(shortId('123e4567-e89b-12d3-a456-426614174000')).toBe('123e4567…'));
  it('сокращает checksum', () => expect(shortChecksum('sha256:' + 'a'.repeat(64))).toBe('aaaaaaaaaaaa…aaaa'));
});

describe('rbac', () => {
  it('роли из UserSummary.roles в каноническом порядке', () => {
    expect(userRoles({ id: '1', username: 'u', roles: ['Viewer', 'Admin', 'Analyst'] })).toEqual(['Admin', 'Analyst', 'Viewer']);
  });
  it('Viewer не может запускать симуляции', () => {
    expect(can({ id: '1', username: 'u', roles: ['Viewer'] }, 'run.create')).toBe(false);
    expect(can({ id: '1', username: 'u', roles: ['Viewer'] }, 'result.export')).toBe(true);
  });
  it('публикация модели — только Admin', () => {
    expect(can({ id: '1', username: 'u', roles: ['Modeler'] }, 'model.publish')).toBe(false);
    expect(can({ id: '1', username: 'u', roles: ['Admin'] }, 'model.publish')).toBe(true);
  });
  it('без пользователя — ничего', () => expect(can(null, 'result.export')).toBe(false));
});

describe('readyState (/health/ready)', () => {
  it('ready + database ok → ok', () => {
    expect(readyState({ isLoading: false, error: null, data: { status: 'ready', database: 'ok' } }).tone).toBe('ok');
  });
  it('401 — это не падение API', () => {
    expect(readyState({ isLoading: false, error: new ApiError(401, {}) }).text).toBe('нет сессии');
  });
  it('сетевая ошибка или 5xx → down', () => {
    expect(readyState({ isLoading: false, error: new ApiError(503, {}) }).text).toBe('down');
  });
  it('database не ok → warn', () => {
    expect(readyState({ isLoading: false, error: null, data: { status: 'not_ready', database: 'error' } }).tone).toBe('warn');
  });
});
