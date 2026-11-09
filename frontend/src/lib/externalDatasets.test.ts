import { describe, expect, it } from 'vitest';
import { allowedDecisions, buildProvenance, checkDatasetFile, checkRationale, splitFindings, type Finding, type ProvenanceForm } from './externalDatasets';

const base: ProvenanceForm = {
  source_owner: ' Risk Office ', source_uri: '', lawful_basis: 'no_personal_data', permitted_purposes: ['research', 'research'],
  license_or_terms: 'internal', contains_personal_data: false, retention_until: '',
};

describe('external datasets', () => {
  it('checkDatasetFile: форматы из контракта', () => {
    expect(checkDatasetFile(null)).toMatch(/Выберите/);
    expect(checkDatasetFile({ name: 'a.csv', size: 0 })).toMatch(/пустой/);
    expect(checkDatasetFile({ name: 'a.exe', size: 5 })).toMatch(/не поддерживается/);
    for (const n of ['a.csv', 'b.JSON', 'c.ndjson', 'd.parquet', 'e.xlsx']) expect(checkDatasetFile({ name: n, size: 1 })).toBeNull();
  });
  it('allowedDecisions: неприемлемые находки — только false_positive, решённые — ничего', () => {
    expect(allowedDecisions({ status: 'open', acceptable: true })).toEqual(['accepted', 'false_positive']);
    expect(allowedDecisions({ status: 'open', acceptable: false })).toEqual(['false_positive']);
    expect(allowedDecisions({ status: 'accepted', acceptable: true })).toEqual([]);
  });
  it('checkRationale: 10..2000', () => {
    expect(checkRationale('short')).not.toBeNull();
    expect(checkRationale('достаточно длинное')).toBeNull();
    expect(checkRationale('x'.repeat(2001))).not.toBeNull();
  });
  it('buildProvenance: обрезка, null для пустых, дедупликация целей', () => {
    const r = buildProvenance(base);
    expect(r.body).toEqual({
      source_owner: 'Risk Office', source_uri: null, lawful_basis: 'no_personal_data', permitted_purposes: ['research'],
      license_or_terms: 'internal', contains_personal_data: false, retention_until: null,
    });
  });
  it('buildProvenance: ошибки обязательных полей', () => {
    const r = buildProvenance({ ...base, source_owner: ' ', license_or_terms: '', retention_until: '31.12.2030' });
    expect(r.body).toBeUndefined();
    expect(Object.keys(r.errors).sort()).toEqual(['license_or_terms', 'retention_until', 'source_owner']);
  });
  it('splitFindings: приватность отдельно от качества', () => {
    const f = (t: Finding['finding_type']) => ({ finding_type: t }) as Finding;
    const r = splitFindings([f('secret'), f('duplicate'), f('personal_data'), f('schema')]);
    expect(r.privacy.map((x) => x.finding_type)).toEqual(['secret', 'personal_data']);
    expect(r.quality.map((x) => x.finding_type)).toEqual(['duplicate', 'schema']);
  });
});
