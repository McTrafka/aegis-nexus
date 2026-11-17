import { describe, expect, it } from 'vitest';
import type { ModelRead, RiskDashboard, RiskRead, RunRead, ScenarioVersionRead } from '../api/types';
import { attentionItems, bandBreakdown, count, currentBand, workflowSteps } from './overview';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;

const risk = (n: number, p: Partial<RiskRead>): RiskRead => ({
  id: ID(n), organization_id: ID(0), code: `R-${n}`, title: `Риск ${n}`, description: null, category: 'cyber', status: 'assessed',
  owner_user_id: null, model_id: null, source_run_id: null, version_no: 1, asset_ids: [],
  latest_inherent_score: null, latest_inherent_band: null, latest_residual_score: null, latest_residual_band: null,
  assessment_count: 1, action_count: 0, open_action_count: 0, created_by: ID(0), created_at: T0, updated_at: T0, ...p,
});

const run = (n: number, p: Partial<RunRead>): RunRead => ({
  id: ID(100 + n), model_id: ID(1), scenario_version_id: ID(50), parameter_set_version_id: ID(60), mode: 'monte_carlo', control_set_id: null,
  status: 'completed', phase: 'finished', progress_percent: 100, current_step: 1, iterations_completed: 1, iteration_count: 1,
  simulator_version: '1', impact_method_version: '1', master_seed: 1, validation_status: 'valid', error: null,
  created_at: T0, updated_at: T0, started_at: T0, finished_at: T0, ...p,
} as RunRead);

const model = (n: number, status: ModelRead['status']): ModelRead => ({
  id: ID(200 + n), organization_id: ID(0), version_no: 1, status, name: `M${n}`, description: null, checksum: null,
  created_by: ID(0), created_at: T0, updated_at: T0, published_at: null, archived_at: null,
} as ModelRead);

const scenario = (status: string): ScenarioVersionRead => ({
  scenario_id: ID(49), version_id: ID(50), organization_id: ID(0), model_id: ID(1), name: 'Ransomware', description: null,
  version_no: 1, status, validation_status: 'valid', checksum: null, created_at: T0, published_at: null,
} as ScenarioVersionRead);

const dashboard = (p: Partial<RiskDashboard>): RiskDashboard => ({ total: 0, by_band: {}, by_status: {}, open_actions: 0, overdue_actions: 0, ...p });
const all = { contour: true, scenario: true, run: true, compare: true, risk: true };

describe('overview: требует внимания', () => {
  it('текущий уровень — остаточный, если он оценён', () => {
    expect(currentBand(risk(1, { latest_inherent_band: 'critical', latest_residual_band: 'medium' }))).toBe('medium');
    expect(currentBand(risk(1, { latest_inherent_band: 'high' }))).toBe('high');
  });

  it('критический риск без мер — выше ошибок запусков и моделей на проверке', () => {
    const items = attentionItems(
      {
        risks: [
          risk(1, { latest_inherent_band: 'critical', open_action_count: 0 }),
          risk(2, { latest_inherent_band: 'high', open_action_count: 2 }),
          risk(3, { assessment_count: 0, status: 'identified' }),
          risk(4, { latest_inherent_band: 'low' }),
        ],
        runs: [run(1, { status: 'failed' }), run(2, {})],
        models: [model(1, 'validating'), model(2, 'published')],
        dashboard: dashboard({ overdue_actions: 2 }),
      },
      () => 'Ransomware · v1',
    );
    expect(items.map((i) => i.key)).toEqual([
      `risk-noaction-${ID(1)}`,
      'overdue-actions',
      `run-${ID(101)}`,
      `risk-unassessed-${ID(3)}`,
      `model-${ID(201)}`,
    ]);
    expect(items[2].title).toContain('Ransomware · v1');
    expect(items[2].to).toBe(`/simulation/runs/${ID(101)}`);
  });

  it('без данных и без проблем — пусто, ничего не придумывает', () => {
    expect(attentionItems({}, () => '')).toEqual([]);
    expect(attentionItems({ risks: [risk(1, { latest_inherent_band: 'high', open_action_count: 1 })], dashboard: dashboard({}) }, () => '')).toEqual([]);
  });
});

describe('overview: рабочий путь', () => {
  it('первый незавершённый шаг становится следующим', () => {
    const steps = workflowSteps(
      { models: [model(1, 'published')], scenarios: [scenario('published')], runs: [run(1, {})], controlSets: [], dashboard: dashboard({}) },
      all,
    );
    expect(steps.map((s) => s.state)).toEqual(['done', 'done', 'done', 'next', 'open']);
    expect(steps[0].fact).toBe('Опубликовано: 1 из 1 версии');
    expect(steps[3].fact).toBe('С мерами защиты: 0 запусков · наборов мер: 0');
  });

  it('сравнение готово только при наличии запусков без мер и с мерами', () => {
    const steps = workflowSteps({ runs: [run(1, {}), run(2, { control_set_id: ID(7) })] }, all);
    expect(steps.find((s) => s.id === 'compare')?.state).toBe('done');
  });

  it('недоступные роли шаги заблокированы, незагруженные — неизвестны', () => {
    const steps = workflowSteps({ models: [], dashboard: dashboard({ total: 3, open_actions: 1 }) }, { ...all, scenario: false, run: false, compare: false });
    expect(steps.map((s) => s.state)).toEqual(['next', 'locked', 'locked', 'locked', 'done']);
    expect(steps[4].fact).toBe('В реестре: 3 риска · открытых мер: 1');
    expect(workflowSteps({}, all).every((s) => s.state === 'unknown' && s.fact === null)).toBe(true);
  });
});

describe('overview: уровни рисков и склонения', () => {
  it('добавляет «не оценены» из остатка общего числа', () => {
    const rows = bandBreakdown(dashboard({ total: 5, by_band: { critical: 1, low: 2 } }));
    expect(rows.map((r) => [r.band, r.count])).toEqual([['critical', 1], ['high', 0], ['medium', 0], ['low', 2], ['unassessed', 2]]);
  });

  it('склоняет существительные', () => {
    expect(count(1, 'риск', 'риска', 'рисков')).toBe('1 риск');
    expect(count(3, 'риск', 'риска', 'рисков')).toBe('3 риска');
    expect(count(11, 'риск', 'риска', 'рисков')).toBe('11 рисков');
    expect(count(22, 'риск', 'риска', 'рисков')).toBe('22 риска');
  });
});
