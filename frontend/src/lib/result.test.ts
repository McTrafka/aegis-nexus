import { describe, expect, it } from 'vitest';
import { histogram, normalizeResult, quantile } from './result';
import { compareResults, comparisonToCsv, delta } from './compare';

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
    expect(r.quantiles).toEqual({ p50: 40, p90: 55, p95: 60 });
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
  const base = normalizeResult({
    run_id: 'b', impact_score: 80, quantiles: { p50: 70, p90: 90, p95: 95 },
    components: [{ id: 'db', risk_contribution: 0.5 }],
    business_services: [{ id: 'pay', impact: 40 }],
    provenance: { model_id: 'm', scenario_id: 's', parameter_set_id: 'p', master_seed: 1, iterations: 1000 },
  });
  const treat = normalizeResult({
    run_id: 't', impact_score: 60, quantiles: { p50: 50, p90: 72, p95: 80 },
    components: [{ id: 'db', risk_contribution: 0.3 }],
    business_services: [{ id: 'pay', impact: 30 }],
    provenance: { model_id: 'm', scenario_id: 's', parameter_set_id: 'p', master_seed: 1, iterations: 1000, control_set_id: 'cs' },
  });

  it('delta: абсолютное и относительное снижение', () => {
    expect(delta(80, 60)).toEqual({ baseline: 80, treated: 60, absolute: 20, relativePct: 25 });
    expect(delta(0, 0).relativePct).toBe(0);
    expect(delta(0, 5).relativePct).toBeNull();
    expect(delta(null, 5).absolute).toBeNull();
  });

  it('paired-сравнение без ошибок', () => {
    const c = compareResults(base, treat);
    expect(c.paired).toBe(true);
    expect(c.issues).toEqual([]);
    expect(c.impact.relativePct).toBe(25);
    expect(c.components[0].absolute).toBeCloseTo(0.2);
  });

  it('разный seed → предупреждение non-paired', () => {
    const t2 = { ...treat, seed: '2' };
    const c = compareResults(base, t2);
    expect(c.paired).toBe(false);
    expect(c.issues.some((i) => i.level === 'warning')).toBe(true);
  });

  it('разные сценарии → ошибка совместимости', () => {
    const c = compareResults(base, { ...treat, scenarioId: 'other' });
    expect(c.issues.some((i) => i.level === 'error' && i.message.includes('сценарий'))).toBe(true);
  });

  it('baseline с контролями и treated без контролей — ошибки', () => {
    const c = compareResults(treat, base);
    expect(c.issues.filter((i) => i.level === 'error').length).toBe(2);
  });

  it('CSV содержит итоги и meta', () => {
    const csv = comparisonToCsv(compareResults(base, treat), 'b', 't');
    expect(csv.includes('summary,impact_score,Impact score,80,60,20,25')).toBe(true);
    expect(csv.includes('meta,paired,,true')).toBe(true);
  });
});
