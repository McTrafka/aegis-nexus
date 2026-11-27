import { describe, expect, it } from 'vitest';
import { histogram, normalizeResult, quantile } from './result';
import { checkPairing, delta, itemDeltas, normalizeComparison } from './compare';
import type { RunRead } from '../api/types';

describe('quantile / histogram', () => {
  it('линейная интерполяция', () => {
    expect(quantile([1, 2, 3, 4, 5], 0.5)).toBe(3);
    expect(quantile([0, 10], 0.9)).toBe(9);
    expect(quantile([], 0.5)).toBeNull();
  });
  it('гистограмма сохраняет число наблюдений', () => {
    const bins = histogram([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 5);
    expect(bins.length).toBe(5);
    expect(bins.reduce((a, b) => a + b.count, 0)).toBe(10);
  });
});

describe('normalizeResult', () => {
  it('разбирает явную форму', () => {
    const r = normalizeResult({
      run_id: 'r1',
      impact_score: 42.5,
      quantiles: { p50: 40, p90: 55, p95: 60 },
      confidence_interval: { level: 0.95, lower: 41, upper: 44 },
      components: [{ id: 'db', name: 'DB', state: 'failed', risk_contribution: 0.6 }],
      business_services: [{ id: 'pay', name: 'Payments', availability: 99.5, impact: 10 }],
      trace_event_count: 120,
      warnings: ['w1', { message: 'w2' }],
      provenance: { master_seed: 7, model_id: 'm1' },
      synthetic: true,
    });
    expect(r.impactScore).toBe(42.5);
    expect(r.quantiles).toEqual({ p05: null, p10: null, p50: 40, p90: 55, p95: 60 });
    expect(r.components[0].contribution).toBe(0.6);
    expect(r.services[0].availability).toBeCloseTo(0.995);
    expect(r.warnings).toEqual(['w1', 'w2']);
    expect(r.seed).toBe('7');
    expect(r.modelId).toBe('m1');
    expect(r.synthetic).toBe(true);
  });

  it('вычисляет квантили и гистограмму из samples', () => {
    const samples = Array.from({ length: 101 }, (_, i) => i);
    const r = normalizeResult({ samples });
    expect(r.quantiles?.p50).toBe(50);
    expect(r.quantiles?.p95).toBe(95);
    expect(r.distribution.reduce((a, b) => a + b.count, 0)).toBe(101);
  });

  it('поддерживает вложенный result и numpy-гистограмму', () => {
    const r = normalizeResult({ id: 'x', result: { distribution: { counts: [1, 2], edges: [0, 1, 2] } } });
    expect(r.distribution.map((b) => b.count)).toEqual([1, 2]);
  });

  it('строит каскад из trace events', () => {
    const r = normalizeResult({ trace_events: [{ step: 0, type: 'initial_failure' }, { step: 1, type: 'propagation' }, { step: 1, type: 'recovery' }] });
    expect(r.cascade).toEqual([{ step: 0, failed: 1, events: 1 }, { step: 1, failed: 1, events: 2 }]);
    expect(r.traceEventCount).toBe(3);
  });

  it('пустой ответ не падает', () => {
    const r = normalizeResult(null);
    expect(r.impactScore).toBeNull();
    expect(r.components).toEqual([]);
  });
});

describe('compare', () => {
  const run = (over: Partial<RunRead>): RunRead => ({
    id: 'b', model_id: 'm', scenario_version_id: 'sv', parameter_set_version_id: 'pv', mode: 'monte_carlo', control_set_id: null,
    status: 'completed', phase: 'done', progress_percent: 100, current_step: null, iterations_completed: 1000, iteration_count: 1000,
    simulator_version: '1', impact_method_version: '1', master_seed: 1, validation_status: 'valid', error: null,
    created_at: '2026-11-01T00:00:00Z', updated_at: '2026-11-01T00:00:00Z', started_at: null, finished_at: null, ...over,
  });
  const base = normalizeResult({ impact_score: 80, quantiles: { p50: 70, p90: 90, p95: 95 }, components: [{ id: 'db', risk_contribution: 0.5 }], business_services: [{ id: 'pay', impact: 40 }] });
  const treat = normalizeResult({ impact_score: 60, quantiles: { p50: 50, p90: 72, p95: 80 }, components: [{ id: 'db', risk_contribution: 0.3 }], business_services: [{ id: 'pay', impact: 30 }] });

  it('delta: абсолютное и относительное снижение', () => {
    expect(delta(80, 60)).toEqual({ baseline: 80, treated: 60, absolute: 20, relativePct: 25 });
    expect(delta(0, 0).relativePct).toBe(0);
    expect(delta(0, 5).relativePct).toBeNull();
    expect(delta(null, 5).absolute).toBeNull();
  });

  it('paired: совпадают seed и все входные версии', () => {
    const r = checkPairing(run({}), run({ id: 't', control_set_id: 'cs' }));
    expect(r.paired).toBe(true);
    expect(r.issues).toEqual([]);
  });

  it('разный seed → предупреждение non-paired', () => {
    const r = checkPairing(run({}), run({ id: 't', control_set_id: 'cs', master_seed: 2 }));
    expect(r.paired).toBe(false);
    expect(r.issues.some((i) => i.level === 'warning')).toBe(true);
  });

  it('разные версии сценария → ошибка совместимости', () => {
    const r = checkPairing(run({}), run({ id: 't', control_set_id: 'cs', scenario_version_id: 'other' }));
    expect(r.issues.some((i) => i.level === 'error' && i.message.includes('версия сценария'))).toBe(true);
  });

  it('baseline с контролями и treated без контролей — ошибки', () => {
    const r = checkPairing(run({ control_set_id: 'cs' }), run({ id: 't' }));
    expect(r.issues.filter((i) => i.level === 'error').length).toBe(2);
  });

  it('разбивка по компонентам и квантилям', () => {
    const d = itemDeltas(base, treat);
    expect(d.components[0].absolute).toBeCloseTo(0.2);
    expect(d.p95.absolute).toBe(15);
  });

  it('итоги берутся из ответа сервера, иначе — из результатов', () => {
    const srv = normalizeComparison({ baseline_impact_score: 10, treated_impact_score: 8, relative_reduction: 0.2, paired: true }, base, treat);
    expect(srv.source).toBe('server');
    expect(srv.impact.relativePct).toBeCloseTo(20);
    expect(srv.paired).toBe(true);
    const fb = normalizeComparison({}, base, treat);
    expect(fb.source).toBe('results');
    expect(fb.impact.relativePct).toBe(25);
  });
});

describe('normalizeResult: документ результата 0.18.0 (issue #81)', () => {
  const mc = (extra: Record<string, unknown> = {}) => ({
    run_id: 'r-mc',
    impact_score: '21.659260',
    validation_status: 'synthetic_only',
    parameter_set: { mode: 'monte_carlo' },
    execution_semantics: { mode: 'monte_carlo', kind: 'sampled_iterations', description: '…' },
    monte_carlo: {
      iterations: 300,
      master_seed: 20261127,
      quantiles: { p05: '0.000000', p10: '0.000000', p50: '32.592593', p90: '32.592593', p95: '32.592593' },
      confidence_interval_95: { lower: '20.046688', upper: '23.271831' },
      zero_impact_iterations: 60,
      zero_impact_share: '0.200000',
      ...extra,
    },
  });

  it('читает p05, p10, долю без влияния, интервал и режим из реального документа', () => {
    const r = normalizeResult(mc());
    expect(r.mode).toBe('monte_carlo');
    expect(r.executionSemantics).toBe('sampled_iterations');
    expect(r.quantiles).toEqual({ p05: 0, p10: 0, p50: 32.592593, p90: 32.592593, p95: 32.592593 });
    expect(r.zeroImpactShare).toBe(0.2);
    expect(r.zeroImpactIterations).toBe(60);
    expect(r.confidenceInterval).toEqual({ level: 0.95, lower: 20.046688, upper: 23.271831 });
  });

  it('старый результат без новых полей: null (на экране — «нет данных»), без подстановки оценок', () => {
    const legacy = mc();
    const m = legacy.monte_carlo as Record<string, unknown>;
    delete m.zero_impact_iterations;
    delete m.zero_impact_share;
    m.quantiles = { p50: '32.592593', p90: '32.592593', p95: '32.592593' };
    const r = normalizeResult(legacy);
    expect(r.quantiles?.p05).toBeNull();
    expect(r.quantiles?.p10).toBeNull();
    expect(r.zeroImpactShare).toBeNull();
    expect(r.zeroImpactIterations).toBeNull();
  });

  it('доля вне [0, 1] не принимается', () => {
    expect(normalizeResult(mc({ zero_impact_share: '1.5' })).zeroImpactShare).toBeNull();
    expect(normalizeResult(mc({ zero_impact_share: '-0.1' })).zeroImpactShare).toBeNull();
  });

  it('детерминированный результат: режим и смысл из документа', () => {
    const r = normalizeResult({
      impact_score: '32.592593',
      parameter_set: { mode: 'deterministic' },
      execution_semantics: { mode: 'deterministic', kind: 'conditional_on_initial_failures', description: '…' },
      monte_carlo: null,
    });
    expect(r.mode).toBe('deterministic');
    expect(r.executionSemantics).toBe('conditional_on_initial_failures');
    expect(r.zeroImpactShare).toBeNull();
  });
});
