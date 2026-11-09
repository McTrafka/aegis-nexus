import { describe, expect, it } from 'vitest';
import { checkImportSelection, normalizeImportReport } from './importReport';

describe('normalizeImportReport', () => {
  it('разбирает отчёт backend', () => {
    const r = normalizeImportReport({
      status: 'invalid',
      schema_version: '1.0',
      summary: { components: 5, dependencies: 4, business_services: 1, errors: 1, warnings: 1 },
      issues: [
        { code: 'dependency.cycle', severity: 'error', message: 'Cycle', entity_type: 'dependency', entity_key: 'a->b', cycle_path: ['a', 'b', 'a'] },
        { code: 'component.capacity', severity: 'warning', message: 'Low', field_name: 'capacity' },
      ],
    })!;
    expect(r.status).toBe('invalid');
    expect(r.counts).toEqual([['components', 5], ['dependencies', 4], ['business_services', 1]]);
    expect([r.errors, r.warnings]).toEqual([1, 1]);
    expect(r.issues[0].where).toBe('dependency · a->b');
    expect(r.issues[0].cyclePath).toEqual(['a', 'b', 'a']);
  });
  it('нет отчёта → null', () => expect(normalizeImportReport(null)).toBeNull());
});

describe('checkImportSelection', () => {
  it('один JSON', () => expect(checkImportSelection(['infra.json']).format).toBe('json'));
  it('CSV-пакет', () => expect(checkImportSelection(['manifest.json', 'business_services.csv', 'components.csv', 'dependencies.csv']).format).toBe('csv'));
  it('не хватает файлов CSV', () => expect(checkImportSelection(['manifest.json', 'components.csv']).error).toContain('dependencies.csv'));
  it('лишний файл', () => expect(checkImportSelection(['manifest.json', 'x.csv']).error).toContain('x.csv'));
  it('несколько JSON', () => expect(checkImportSelection(['a.json', 'b.json']).format).toBeNull());
});
