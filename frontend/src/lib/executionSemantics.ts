// Смысл режима расчёта и форма распределения Monte Carlo (issue #81, OpenAPI 0.18.0-working).
//
// Детерминированный режим считает при условии, что начальные отказы сценария произошли:
// вероятность начального отказа (initial_failure_probability) не применяется. Это свойство метода,
// поэтому подпись выводится по режиму и для результатов, сохранённых до 0.18.0.
// Доля итераций без влияния и p05/p10 есть только в результатах Monte Carlo, сохранённых с 0.18.0;
// для более старых результатов показывается «нет данных», значения не оцениваются.

import type { NormalizedResult } from './result';

export const NO_DATA = 'нет данных';

export const DETERMINISTIC_TITLE = 'Расчёт при условии, что начальные отказы произошли';
export const DETERMINISTIC_NOTE =
  'Детерминированный расчёт показывает последствия при условии, что начальные отказы сценария произошли: ' +
  'вероятность начального отказа не применяется. Это не ожидаемое значение — разброс и долю исходов без ' +
  'последствий показывает Monte Carlo.';
export const MONTE_CARLO_NOTE =
  'Monte Carlo: в каждой итерации начальные отказы, зависимости и общие причины разыгрываются с их вероятностями.';

/** Подпись режима для экранов («Режим расчёта»). */
export function modeLabel(mode: string | null | undefined): string {
  if (mode === 'deterministic') return `Детерминированный — ${DETERMINISTIC_TITLE.toLowerCase()}`;
  if (mode === 'monte_carlo') return 'Вероятностный (Монте-Карло): много повторов расчёта со случайными событиями';
  return mode ?? NO_DATA;
}

export function isDeterministic(r: Pick<NormalizedResult, 'mode' | 'executionSemantics'>, runMode?: string | null): boolean {
  return r.executionSemantics === 'conditional_on_initial_failures' || (r.mode ?? runMode) === 'deterministic';
}

export function isMonteCarlo(r: Pick<NormalizedResult, 'mode' | 'executionSemantics' | 'quantiles'>, runMode?: string | null): boolean {
  return r.executionSemantics === 'sampled_iterations' || (r.mode ?? runMode) === 'monte_carlo' || r.quantiles !== null;
}

export interface ShapeRow {
  key: 'p05' | 'p10' | 'zero_impact';
  label: string;
  /** Готовое значение для экрана или «нет данных». */
  text: string;
  hasData: boolean;
  hint: string;
}

/**
 * Форма распределения Monte Carlo: p05, p10 и доля итераций без влияния. «Без влияния» — итерация,
 * у которой impact score (та же величина, по которой считаются квантили) равен 0.
 */
export function monteCarloShape(r: NormalizedResult, fmt: (v: number) => string, pct: (v: number) => string): ShapeRow[] {
  const missing = 'Результат сохранён до появления этого показателя: сервер его не передал.';
  const quantileRow = (key: 'p05' | 'p10', label: string, hint: string, v: number | null | undefined): ShapeRow =>
    typeof v === 'number' && Number.isFinite(v)
      ? { key, label, text: fmt(v), hasData: true, hint }
      : { key, label, text: NO_DATA, hasData: false, hint: missing };
  const share = r.zeroImpactShare;
  const zero: ShapeRow =
    share !== null
      ? {
          key: 'zero_impact',
          label: 'Повторы без последствий',
          text: r.zeroImpactIterations !== null && r.iterations !== null
            ? `${pct(share)} (${r.zeroImpactIterations} из ${r.iterations})`
            : pct(share),
          hasData: true,
          hint: 'Доля повторов расчёта, в которых атака не привела ни к каким последствиям (показатель последствий равен 0).',
        }
      : { key: 'zero_impact', label: 'Повторы без последствий', text: NO_DATA, hasData: false, hint: missing };
  return [
    quantileRow('p05', 'Лёгкий исход (p05)', '1 из 20 смоделированных исходов не тяжелее этого значения.', r.quantiles?.p05),
    quantileRow('p10', 'p10', '1 из 10 смоделированных исходов не тяжелее этого значения.', r.quantiles?.p10),
    zero,
  ];
}
