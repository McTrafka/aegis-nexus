import { describe, expect, it } from 'vitest';
import type { ExternalDatasetColumnRead, ExternalDatasetFindingRead } from '../api/types';
import {
  canonicalColumnName, checkDraft, columnClass, draftFromMapping, isPostSimulationOutcome, isSeedColumn, limitReason, mappingDecisionGate,
  mappingErrorHint, MAX_FEATURES, OUTCOME_REASON, POST_SIMULATION_OUTCOMES, roleCounts, SEED_REASON, setRole, suggestMapping, toPayload,
  violationIndex,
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

// Issue #40: seed прогона, target и подтверждённые post-simulation исходы не предлагаются признаками;
// фильтр выполняется до лимита MAX_FEATURES. Профили синтетические: только имена и типы колонок.
const OUTCOMES = [
  'affected_component_count', 'failed_component_count', 'degraded_component_count', 'affected_service_count',
  'cascade_end_step', 'max_service_recovery_minutes', 'mean_service_availability', 'recovery_capped_flag',
];

/** Профиль в форме датасета №2 v2 (#40): seed и 8 исходов идут раньше безопасных признаков. */
function leakageProfile(safe = 20) {
  ordinal = 0;
  return {
    target_column: 'impact_score',
    row_count: 1200,
    columns: [
      col('run_id', 'string', { distinct_count_lower_bound: 1200 }),
      col('graph_instance_id', 'string', { distinct_count_lower_bound: 50 }),
      col('split_group_id', 'string', { distinct_count_lower_bound: 60 }),
      col('random_seed', 'integer', { distinct_count_lower_bound: 1200 }),
      ...OUTCOMES.map((n) => col(n, n === 'recovery_capped_flag' ? 'boolean' : 'number', { distinct_count_lower_bound: n === 'recovery_capped_flag' ? 2 : 300 })),
      ...Array.from({ length: safe }, (_, j) => col(`input_${String(j).padStart(2, '0')}`, 'number')),
      col('impact_score', 'number', { distinct_count_lower_bound: 800 }),
    ],
    findings: [] as ExternalDatasetFindingRead[],
  };
}
const roleOf = (d: ReturnType<typeof suggestMapping>) => Object.fromEntries(d.columns.map((c) => [c.column, c.role]));
const features = (d: ReturnType<typeof suggestMapping>) => d.columns.filter((c) => c.role === 'feature').map((c) => c.column);

describe('issue #40: target leakage в предложенном mapping', () => {
  it('1. random_seed — ignored как технический параметр прогона', () => {
    const d = suggestMapping(leakageProfile());
    expect(d.columns.find((c) => c.column === 'random_seed')).toEqual({ column: 'random_seed', role: 'ignore', feature_type: null, transform: null, reason: SEED_REASON });
  });

  it('2. варианты seed-названий (регистр, разделители, camelCase) — ignored; похожие имена не задеты', () => {
    const seeds: [string, string][] = [
      ['seed', 'seed'], ['Seed', 'seed'], ['SEED', 'seed'], ['seeds', 'seeds'], ['random_seed', 'random_seed'],
      ['Random-Seed', 'random_seed'], ['Random Seed', 'random_seed'], ['RANDOM.SEED', 'random_seed'], ['randomSeed', 'randomseed'],
      ['rng_seed', 'rng_seed'], ['RngSeed', 'rngseed'], ['master_seed', 'master_seed'], ['masterSeed', 'masterseed'], ['simulation_seed', 'simulation_seed'],
    ];
    ordinal = 0;
    const v = {
      target_column: 'impact_score', row_count: 100, findings: [] as ExternalDatasetFindingRead[],
      columns: [
        ...seeds.map(([source, normalized]) => col(normalized, 'integer', { source_name: source })),
        col('seedling_count', 'integer'), col('seed_bank', 'string', { distinct_count_lower_bound: 4 }), col('linseed', 'number'),
        col('impact_score', 'number'),
      ],
    };
    for (const [source, normalized] of seeds) expect(isSeedColumn({ source_name: source, normalized_name: normalized }), source).toBe(true);
    const d = suggestMapping(v);
    for (const c of d.columns.slice(0, seeds.length)) expect(c, c.column).toMatchObject({ role: 'ignore', reason: SEED_REASON });
    expect(roleOf(d)).toMatchObject({ seedling_count: 'feature', seed_bank: 'feature', linseed: 'feature', impact_score: 'target' });
  });

  it('3. target-колонка никогда не становится признаком (по normalized и по source имени)', () => {
    const d = suggestMapping(leakageProfile());
    expect(roleOf(d).impact_score).toBe('target');
    expect(features(d)).not.toContain('impact_score');
    ordinal = 0;
    const bySource = {
      target_column: 'Impact Score', row_count: 100, findings: [] as ExternalDatasetFindingRead[],
      columns: [col('likelihood', 'number'), col('impact_score', 'number', { source_name: 'Impact Score' })],
    };
    const d2 = suggestMapping(bySource);
    expect(d2.columns.map((c) => c.role)).toEqual(['feature', 'target']);
    expect(d2.target.column).toBe('impact_score');
    // даже при лимите: target не участвует в отборе признаков
    const many = suggestMapping(leakageProfile(MAX_FEATURES + 10));
    expect(roleCounts(many.columns).target).toBe(1);
    expect(features(many)).not.toContain('impact_score');
  });

  it('4. подтверждённые post-simulation исходы — ignored с причиной «нужно решение» (закрытый список, варианты имени)', () => {
    expect([...POST_SIMULATION_OUTCOMES].sort()).toEqual([...OUTCOMES].sort());
    const d = suggestMapping(leakageProfile());
    for (const n of OUTCOMES) expect(d.columns.find((c) => c.column === n), n).toMatchObject({ role: 'ignore', feature_type: null, transform: null, reason: OUTCOME_REASON });
    expect(isPostSimulationOutcome({ source_name: 'Affected-Component-Count', normalized_name: 'affected_component_count' })).toBe(true);
    expect(isPostSimulationOutcome({ source_name: 'meanServiceAvailability', normalized_name: 'meanserviceavailability' })).toBe(true);
    // не широкая эвристика по словам (#39 — отдельно): похожие входные имена остаются признаками
    for (const n of ['component_count', 'service_count', 'availability_target', 'recovery_minutes', 'failed_login_attempts', 'cascade_depth_limit']) {
      expect(isPostSimulationOutcome({ source_name: n, normalized_name: n }), n).toBe(false);
    }
    // ручное решение пользователя сохраняется: исход можно явно вернуть в feature
    const v = leakageProfile();
    const manual = setRole(d, 'failed_component_count', 'feature', v.columns);
    expect(manual.columns.find((c) => c.column === 'failed_component_count')).toMatchObject({ role: 'feature', feature_type: 'numeric' });
  });

  it('5. безопасные входные признаки предлагаются как раньше', () => {
    const d = suggestMapping(leakageProfile(20));
    expect(features(d)).toEqual(Array.from({ length: 20 }, (_, j) => `input_${String(j).padStart(2, '0')}`));
    expect(d.columns.find((c) => c.column === 'input_00')).toMatchObject({ feature_type: 'numeric', transform: { kind: 'numeric', missing: 'median', scale: 'zscore' } });
    expect(d.notices?.some((n) => n.startsWith('Кандидатов'))).toBe(false);
  });

  it('6. фильтр выполняется до лимита MAX_FEATURES: запрещённые колонки не занимают места и не попадают в признаки', () => {
    // ровно MAX_FEATURES безопасных: все остаются признаками, хотя seed и исходы идут раньше по порядку
    const exact = suggestMapping(leakageProfile(MAX_FEATURES));
    expect(features(exact)).toHaveLength(MAX_FEATURES);
    expect(features(exact).every((n) => n.startsWith('input_'))).toBe(true);
    expect(exact.notices?.some((n) => n.startsWith('Кандидатов'))).toBe(false);
    // больше лимита: обрезаются только безопасные кандидаты, по порядку, с явной причиной и предупреждением
    const over = suggestMapping(leakageProfile(MAX_FEATURES + 5));
    expect(features(over)).toEqual(Array.from({ length: MAX_FEATURES }, (_, j) => `input_${String(j).padStart(2, '0')}`));
    for (let j = MAX_FEATURES; j < MAX_FEATURES + 5; j += 1) {
      expect(over.columns.find((c) => c.column === `input_${j}`)).toMatchObject({ role: 'ignore', reason: limitReason() });
    }
    expect(over.columns.find((c) => c.column === 'random_seed')!.reason).toBe(SEED_REASON);
    for (const n of OUTCOMES) expect(over.columns.find((c) => c.column === n)!.reason).toBe(OUTCOME_REASON);
    expect(over.notices).toContain(
      `Кандидатов в признаки ${MAX_FEATURES + 5} — больше лимита ${MAX_FEATURES}: последние 5 по порядку колонок переведены в ignored. Порядок колонок не означает важность — выберите признаки вручную.`,
    );
    expect(checkDraft(over, leakageProfile(MAX_FEATURES + 5)).some((i) => i.message.startsWith('Признаков должно быть'))).toBe(false);
  });

  it('7. результат детерминирован: одинаковый профиль и любой порядок колонок в ответе API дают одно предложение', () => {
    const a = suggestMapping(leakageProfile(MAX_FEATURES + 3));
    const b = suggestMapping(leakageProfile(MAX_FEATURES + 3));
    expect(b).toEqual(a);
    const shuffled = leakageProfile(MAX_FEATURES + 3);
    shuffled.columns = [...shuffled.columns].reverse();
    expect(suggestMapping(shuffled)).toEqual(a);
  });

  it('8. корректный mapping не деградирует: признаки утверждённой формы датасета №2, payload, ручная правка, сохранённый mapping', () => {
    // форма из backend/tests/test_ml_prepare.py (HEADER и утверждённый mapping_document)
    ordinal = 0;
    const v = {
      target_column: 'impact_score', row_count: 384, findings: [] as ExternalDatasetFindingRead[],
      columns: [
        col('run_id', 'string', { distinct_count_lower_bound: 384 }), col('graph_family_id', 'string', { distinct_count_lower_bound: 4 }),
        col('graph_instance_id', 'string', { distinct_count_lower_bound: 16 }), col('split_group_id', 'string', { distinct_count_lower_bound: 32 }),
        col('random_seed', 'integer', { distinct_count_lower_bound: 384 }),
        ...Array.from({ length: 27 }, (_, j) => col(`num_${String(j).padStart(2, '0')}`, 'number')),
        col('entry_component_type', 'string', { distinct_count_lower_bound: 8 }), col('impact_score', 'number', { distinct_count_lower_bound: 380 }),
        col('label_ru', 'string', { distinct_count_lower_bound: 1 }),
      ],
    };
    const d = suggestMapping(v);
    const nums = Array.from({ length: 27 }, (_, j) => `num_${String(j).padStart(2, '0')}`);
    expect(features(d)).toEqual([...nums, 'entry_component_type']);
    // graph_family_id по имени (*_id) — identifier, как и до #40 (поведение не менялось)
    expect(roleOf(d)).toMatchObject({ random_seed: 'ignore', impact_score: 'target', label_ru: 'ignore', run_id: 'identifier', graph_family_id: 'identifier' });
    // group по имени — с явным предупреждением (утверждённый mapping использует graph_instance_id; выбор за пользователем)
    expect(roleOf(d).split_group_id).toBe('group');
    expect(d.notices).toContain('Группа «split_group_id» выбрана по имени: подтвердите, что одна сущность (граф, клиент, объект) не входит в несколько групп.');
    let regrouped = setRole(setRole(d, 'split_group_id', 'ignore', v.columns), 'graph_instance_id', 'group', v.columns);
    regrouped = setRole(regrouped, 'graph_family_id', 'feature', v.columns);
    expect(checkDraft(regrouped, v)).toEqual([]);
    // после ручных правок роли совпадают с утверждённым mapping_document (backend/tests/test_ml_prepare.py)
    expect(roleOf(regrouped)).toEqual({
      run_id: 'identifier', graph_family_id: 'feature', graph_instance_id: 'group', split_group_id: 'ignore', random_seed: 'ignore',
      ...Object.fromEntries(nums.map((n) => [n, 'feature'])), entry_component_type: 'feature', impact_score: 'target', label_ru: 'ignore',
    });
    // тело запроса без полей интерфейса (reason, notices)
    const body = toPayload(regrouped);
    expect(Object.keys(body).sort()).toEqual(['columns', 'feature_schema_version', 'split', 'target']);
    for (const c of body.columns) expect(Object.keys(c).sort()).toEqual(['column', 'feature_type', 'role', 'transform']);
    // сохранённый mapping открывается как есть: предложение его не переписывает
    const saved = draftFromMapping({ id: 'm-1', mapping_document: { ...toPayload(regrouped) } as never }, false);
    expect(saved.columns).toEqual(body.columns);
    expect(saved.notices).toBeUndefined();
    // прежний сценарий (первый тест файла) не изменился
    expect(roleOf(suggestMapping(scenarioProfile()))).toEqual({
      run_id: 'identifier', split_group_id: 'group', scenario_type: 'feature', scenario_type_ru: 'ignore', description_ru: 'ignore',
      likelihood: 'feature', asset_count: 'feature', mitigated: 'feature', created_at: 'ignore', source_file: 'ignore', impact_score: 'target',
    });
  });

  it('каноническое имя: регистр, разделители и camelCase', () => {
    expect(canonicalColumnName(' Random-Seed ')).toBe('random_seed');
    expect(canonicalColumnName('meanServiceAvailability')).toBe('mean_service_availability');
    expect(canonicalColumnName('MAX.service recovery__minutes')).toBe('max_service_recovery_minutes');
  });
});
