import { describe, expect, it } from 'vitest';
import { csvCell, toCsv } from './csv';
import { asList } from './list';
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

describe('asList', () => {
  it('массив', () => expect(asList([1, 2]).items).toEqual([1, 2]));
  it('{items,total}', () => expect(asList({ items: [1], total: 10 })).toEqual({ items: [1], total: 10 }));
  it('{data}', () => expect(asList({ data: [3] }).items).toEqual([3]));
  it('мусор → пусто', () => expect(asList('x')).toEqual({ items: [], total: 0 }));
});

describe('format', () => {
  it('сокращает UUID', () => expect(shortId('123e4567-e89b-12d3-a456-426614174000')).toBe('123e4567…'));
  it('сокращает checksum', () => expect(shortChecksum('sha256:' + 'a'.repeat(64))).toBe('aaaaaaaaaaaa…aaaa'));
});

describe('rbac', () => {
  it('нормализует роли из roles и role', () => {
    expect(userRoles({ id: '1', roles: ['ANALYST', 'role_viewer'], role: 'admin' })).toEqual(['Admin', 'Analyst', 'Viewer']);
  });
  it('Viewer не может запускать симуляции', () => {
    expect(can({ id: '1', roles: ['Viewer'] }, 'run.create')).toBe(false);
    expect(can({ id: '1', roles: ['Viewer'] }, 'result.export')).toBe(true);
  });
  it('публикация модели — только Admin', () => {
    expect(can({ id: '1', roles: ['Modeler'] }, 'model.publish')).toBe(false);
    expect(can({ id: '1', roles: ['Admin'] }, 'model.publish')).toBe(true);
  });
  it('серверные permissions дополняют матрицу', () => {
    expect(can({ id: '1', roles: ['Viewer'], permissions: ['run.create'] }, 'run.create')).toBe(true);
  });
  it('без пользователя — ничего', () => expect(can(null, 'result.export')).toBe(false));
});
