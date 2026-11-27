import { describe, expect, it } from 'vitest';
import { normalizeResult } from './result';
import { DETERMINISTIC_NOTE, NO_DATA, isDeterministic, isMonteCarlo, modeLabel, monteCarloShape } from './executionSemantics';

const fmt = (v: number) => v.toFixed(2);
const pct = (v: number) => `${(v * 100).toFixed(1)} %`;

describe('смысл режима расчёта (issue #81)', () => {
  it('детерминированный режим подписан как расчёт при условии начальных отказов', () => {
    expect(modeLabel('deterministic')).toContain('при условии, что начальные отказы произошли');
    expect(DETERMINISTIC_NOTE).toContain('вероятность начального отказа не применяется');
    expect(DETERMINISTIC_NOTE).not.toContain('фиксированным вероятностям');
  });

  it('режим берётся из execution_semantics, а без него — из режима запуска', () => {
    expect(isDeterministic(normalizeResult({ execution_semantics: { kind: 'conditional_on_initial_failures' } }))).toBe(true);
    expect(isDeterministic(normalizeResult({}), 'deterministic')).toBe(true);
    expect(isMonteCarlo(normalizeResult({}), 'monte_carlo')).toBe(true);
    expect(isMonteCarlo(normalizeResult({}), 'deterministic')).toBe(false);
  });
});

describe('форма распределения Monte Carlo', () => {
  it('новый результат: p05, p10 и доля итераций без влияния с числом итераций', () => {
    const r = normalizeResult({
      monte_carlo: { iterations: 300, quantiles: { p05: '0', p10: '0', p50: '32.59', p90: '32.59', p95: '32.59' }, zero_impact_iterations: 60, zero_impact_share: '0.2' },
    });
    const rows = monteCarloShape(r, fmt, pct);
    expect(rows.map((x) => [x.key, x.text, x.hasData])).toEqual([
      ['p05', '0.00', true],
      ['p10', '0.00', true],
      ['zero_impact', '20.0 % (60 из 300)', true],
    ]);
  });

  it('старый результат без полей: «нет данных», без оценок', () => {
    const r = normalizeResult({ monte_carlo: { iterations: 300, quantiles: { p50: '32.59', p90: '32.59', p95: '32.59' } } });
    const rows = monteCarloShape(r, fmt, pct);
    expect(rows.every((x) => x.text === NO_DATA && !x.hasData)).toBe(true);
  });
});
