// Смысл режима расчёта и форма распределения Monte Carlo (issue #81, OpenAPI 0.18.0-working).
//
// Детерминированный режим считает при условии, что начальные отказы сценария произошли:
// вероятность начального отказа (initial_failure_probability) не применяется. Это свойство метода,
// поэтому подпись выводится по режиму и для результатов, сохранённых до 0.18.0.
// Доля итераций без влияния и p05/p10 есть только в результатах Monte Carlo, сохранённых с 0.18.0;
// для более старых результатов показывается «нет данных», значения не оцениваются.

import { t } from '../i18n/core';
import type { NormalizedResult } from './result';

// Строковые константы ниже — русский текст (для тестов и обратной совместимости). В интерфейсе
// используйте функции noData(), deterministicTitle(), deterministicNote(), monteCarloNote():
// они следуют за выбранным языком.
export const NO_DATA = 'нет данных';

export const DETERMINISTIC_TITLE = 'Расчёт при условии, что начальные отказы произошли';
export const DETERMINISTIC_NOTE =
  'Детерминированный расчёт показывает последствия при условии, что начальные отказы сценария произошли: ' +
  'вероятность начального отказа не применяется. Это не ожидаемое значение — разброс и долю исходов без ' +
  'последствий показывает Monte Carlo.';
export const MONTE_CARLO_NOTE =
  'Monte Carlo: в каждой итерации начальные отказы, зависимости и общие причины разыгрываются с их вероятностями.';

export const noData = () => t('sim.esNoData');
export const deterministicTitle = () => t('sim.esDeterministicTitle');
export const deterministicNote = () => t('sim.esDeterministicNote');
export const monteCarloNote = () => t('sim.esMonteCarloNote');

/** Подпись режима для экранов («Режим расчёта»). */
export function modeLabel(mode: string | null | undefined): string {
  if (mode === 'deterministic') return t('sim.esModeDeterministic', { title: deterministicTitle().toLowerCase() });
  if (mode === 'monte_carlo') return t('sim.esModeMonteCarlo');
  return mode ?? noData();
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
  const missing = t('sim.esMissing');
  const quantileRow = (key: 'p05' | 'p10', label: string, hint: string, v: number | null | undefined): ShapeRow =>
    typeof v === 'number' && Number.isFinite(v)
      ? { key, label, text: fmt(v), hasData: true, hint }
      : { key, label, text: noData(), hasData: false, hint: missing };
  const share = r.zeroImpactShare;
  const zero: ShapeRow =
    share !== null
      ? {
          key: 'zero_impact',
          label: t('sim.esZeroLabel'),
          text: r.zeroImpactIterations !== null && r.iterations !== null
            ? t('sim.esZeroText', { pct: pct(share), n: r.zeroImpactIterations, total: r.iterations })
            : pct(share),
          hasData: true,
          hint: t('sim.esZeroHint'),
        }
      : { key: 'zero_impact', label: t('sim.esZeroLabel'), text: noData(), hasData: false, hint: missing };
  return [
    quantileRow('p05', t('sim.esP05Label'), t('sim.esP05Hint'), r.quantiles?.p05),
    quantileRow('p10', 'p10', t('sim.esP10Hint'), r.quantiles?.p10),
    zero,
  ];
}
