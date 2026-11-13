import { describe, expect, it } from 'vitest';
import type { ExternalDatasetColumnRead, ExternalDatasetFindingRead } from '../api/types';
import {
  checkDraft, columnClass, mappingDecisionGate, mappingErrorHint, roleCounts, setRole, suggestMapping, toPayload, violationIndex,
} from './featureMapping';

type Col = ExternalDatasetColumnRead;
let ordinal = 0;
function col(name: string, inferred: Col['inferred_type'], extra: Partial<Col> = {}): Col {
  return {
    column_role: 'feature', distinct_count_capped: false, distinct_count_lower_bound: 25, expected_max: null, expected_min: null,
    inferred_type: inferred, missing_count: 0, missing_ratio: 0, normalized_name: name, nullable: false, ordinal_no: ordinal++,
    out_of_range_count: 0, sensitivity: 'none', source_name: name, type_counts: {}, ...extra,
  };
}
function finding(column: string, type: ExternalDatasetFindingRead['finding_type'], code: string, status: ExternalDatasetFindingRead['status'] = 'accepted'): ExternalDatasetFindingRead {
  return { acceptable: true, blocking: false, code, column_name: column, finding_type: type, id: `f-${column}-${code}`, occurrence_count: 1, resolution: null, severity: 'warning', status, title: null };
}

// Синтетический профиль в форме датасета №2 (только имена и типы колонок, без значений).
function scenarioProfile() {
  ordinal = 0;
  return {
    target_column: 'impact_score',
    row_count: 1200,
    columns: [
      col('run_id', 'string', { distinct_count_lower_bound: 1200 }),
      col('split_group_id', 'string', { distinct_count_lower_bound: 60 }),
      col('scenario_type', 'string', { distinct_count_lower_bound: 6 }),
      col('scenario_type_ru', 'string', { distinct_count_lower_bound: 6 }),
      col('description_ru', 'string', { distinct_count_lower_bound: 900 }),
      col('likelihood', 'number'),
      col('asset_count', 'integer'),
      col('mitigated', 'boolean', { distinct_count_lower_bound: 2 }),
      col('created_at', 'string'),
      col('source_file', 'string', { distinct_count_lower_bound: 1 }),
      col('impact_score', 'number', { distinct_count_lower_bound: 800 }),
    ],
    findings: [] as ExternalDatasetFindingRead[],
  };
}

describe('suggestMapping: датасет сценариев (№2)', () => {
  it('target impact_score (continuous), group split_group_id, identifier run_id, *_ru и технические — ignored', () => {
    const d = suggestMapping(scenarioProfile());
    const role = Object.fromEntries(d.columns.map((c) => [c.column, c.role]));
    expect(role).toEqual({
      run_id: 'identifier', split_group_id: 'group', scenario_type: 'feature', scenario_type_ru: 'ignore', description_ru: 'ignore',
      likelihood: 'feature', asset_count: 'feature', mitigated: 'feature', created_at: 'ignore', source_file: 'ignore', impact_score: 'target',
    });
    expect(d.target).toEqual({ column: 'impact_score', kind: 'continuous', positive_label: null });
    expect(d.split.strategy).toBe('group');
    expect(d.split.min_positive).toBeNull();
    expect(d.columns.find((c) => c.column === 'likelihood')).toMatchObject({ feature_type: 'numeric', transform: { kind: 'numeric', missing: 'median' } });
    expect(d.columns.find((c) => c.column === 'mitigated')).toMatchObject({ feature_type: 'boolean', transform: { kind: 'boolean' } });
    expect(checkDraft(d, scenarioProfile())).toEqual([]);
  });

  it('тело запроса без полей интерфейса и только поля схемы', () => {
    const body = toPayload(suggestMapping(scenarioProfile()));
    expect(Object.keys(body).sort()).toEqual(['columns', 'feature_schema_version', 'split', 'target']);
    for (const c of body.columns) expect(Object.keys(c).sort()).toEqual(['column', 'feature_type', 'role', 'transform']);
    expect(body.split.justification).toBeNull();
  });
});

describe('политика колонок', () => {
  it('класс по находкам: accepted не снимает, false_positive снимает', () => {
    const c = col('email', 'string');
    expect(columnClass(c, [finding('email', 'personal_data', 'pii.email', 'accepted')])).toBe('personal');
    expect(columnClass(c, [finding('email', 'personal_data', 'pii.email', 'false_positive')])).toBe('none');
    expect(columnClass(c, [finding('email', 'secret', 'secret.jwt', 'false_positive'), finding('email', 'target_leakage', 'leakage.correlation')])).toBe('leakage');
    expect(columnClass(c, [finding('email', 'secret', 'secret.jwt', 'open')])).toBe('secret');
  });
  it('персональная колонка не предлагается признаком, бинарная target — binary', () => {
    ordinal = 0;
    const v = {
      target_column: 'incident', row_count: 40,
      columns: [col('email', 'string', { distinct_count_lower_bound: 40 }), col('zone', 'string', { distinct_count_lower_bound: 3 }), col('incident', 'integer', { distinct_count_lower_bound: 2 })],
      findings: [finding('email', 'personal_data', 'pii.email')],
    };
    const d = suggestMapping(v);
    expect(d.columns.map((c) => c.role)).toEqual(['ignore', 'feature', 'target']);
    expect(d.target).toEqual({ column: 'incident', kind: 'binary', positive_label: '1' });
    expect(d.split.strategy).toBe('random_stratified');
    expect(checkDraft(d, v).map((i) => i.message)).toContain('Для random_stratified нужно обоснование (не меньше 20 символов).');
    const asFeature = setRole(d, 'email', 'feature', v.columns);
    expect(checkDraft(asFeature, v).some((i) => i.column === 'email')).toBe(true);
  });
  it('пропуски выше 50% запрещают признак', () => {
    const v = scenarioProfile();
    v.columns.find((c) => c.normalized_name === 'likelihood')!.missing_ratio = 0.7;
    const d = suggestMapping(v);
    expect(d.columns.find((c) => c.column === 'likelihood')!.role).toBe('ignore');
    const forced = setRole(d, 'likelihood', 'feature', v.columns);
    expect(checkDraft(forced, v).some((i) => i.column === 'likelihood')).toBe(true);
  });
  it('смена target переносит вид и min_positive', () => {
    const v = scenarioProfile();
    const d = setRole(suggestMapping(v), 'mitigated', 'target', v.columns);
    expect(d.target).toEqual({ column: 'mitigated', kind: 'binary', positive_label: 'true' });
    expect(d.columns.find((c) => c.column === 'impact_score')!.role).toBe('ignore');
    expect(d.split.min_positive).toEqual({ train: 5, validation: 2, test: 2 });
    expect(roleCounts(d.columns).target).toBe(1);
  });
});

describe('голосование и ошибки', () => {
  const base = { status: 'submitted' as const, created_by: 'author', submitted_by: 'author', decisions: [] as { voter_id: string; decision: 'approve' | 'reject'; id: string; decided_at: string }[] };
  it('автор, повторный голос, неверный статус, отсутствие права', () => {
    expect(mappingDecisionGate(base, 'admin', true).allowed).toBe(true);
    expect(mappingDecisionGate(base, 'author', true).reasons).toContain('Автор mapping не голосует.');
    expect(mappingDecisionGate({ ...base, decisions: [{ voter_id: 'admin', decision: 'approve', id: 'd', decided_at: '' }] }, 'admin', true).allowed).toBe(false);
    expect(mappingDecisionGate({ ...base, status: 'approved' }, 'admin', true).allowed).toBe(false);
    expect(mappingDecisionGate(base, 'admin', false).allowed).toBe(false);
  });
  it('подсказки по кодам и указатели нарушений', () => {
    expect(mappingErrorHint(403, 'ml.external_mapping.creator_review')).toMatch(/Создатель/);
    expect(mappingErrorHint(412, 'resource.precondition_failed')).toMatch(/изменён/);
    expect(violationIndex('/columns/3/role')).toBe(3);
    expect(violationIndex('/split/strategy')).toBeNull();
  });
});
