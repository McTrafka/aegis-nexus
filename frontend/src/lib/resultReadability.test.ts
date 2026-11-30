// Понятность результата для пользователя: то, что сервер передаёт, не теряется и не искажается.
import { describe, expect, it } from 'vitest';
import { activeBandBreakdown } from './overview';
import { normalizeResult } from './result';
import { assetStatements, failureFrequencies, servicesWithData, shareText, warningText } from './runOutcome';
import { normalizeComparison } from './compare';

const mc = {
  execution_semantics: { mode: 'monte_carlo', kind: 'sampled_iterations' },
  aggregates: { mean_impacted_component_count: '1.938', impacted_component_count: 0 },
  component_results: [
    { component_id: 'a', final_state: 'operational', failure_frequency: '0.0868' },
    { component_id: 'b', final_state: 'operational', failure_frequency: '0.3' },
    { component_id: 'c', final_state: 'operational', failure_frequency: '0' },
  ],
  service_results: [
    { service_id: 's1', availability: '0.9634', service_impact: '0.0365', rto_target_minutes: 30, rpo_target_minutes: 5 },
    { service_id: 's2', availability: '0.80', service_impact: '0.2', rto_target_minutes: 240, rpo_target_minutes: 60 },
  ],
};

describe('Монте-Карло: активы по частоте отказов, а не по одному повтору', () => {
  it('частоты отказов по убыванию, нулевые не показываются', () => {
    const f = failureFrequencies(normalizeResult(mc));
    expect(f?.map((x) => [x.id, x.share])).toEqual([['b', 0.3], ['a', 0.0868]]);
  });

  it('вывод не говорит «ни один актив не затронут», когда активы отказывали', () => {
    const lines = assetStatements(normalizeResult(mc));
    expect(lines.join(' ')).not.toMatch(/ни один актив/);
    expect(lines[0]).toBe('В среднем за один повтор затрагивается 1,9 актива модели.');
    expect(lines[1]).toMatch(/^Хотя бы в одном повторе отказали 2 актива; чаще всего: b \(30 % повторов\), a \(8,7 % повторов\)\.$/);
  });

  it('ни одного отказа во всех повторах — так и сказано', () => {
    const r = normalizeResult({ ...mc, component_results: [{ component_id: 'a', final_state: 'operational', failure_frequency: '0' }] });
    expect(assetStatements(r)).toEqual(['Ни в одном из повторов расчёта активы модели не отказали.']);
  });

  it('пошаговый расчёт — по состояниям, как раньше', () => {
    expect(failureFrequencies(normalizeResult({ component_results: [{ component_id: 'a', final_state: 'failed' }] }))).toBeNull();
  });

  it('проценты', () => {
    expect([0.3, 0.0868, 0, 1].map(shareText)).toEqual(['30 %', '8,7 %', '0 %', '100 %']);
  });
});

describe('бизнес-сервисы из service_results', () => {
  it('показатели распознаны; без каталога — название по целевому RTO; сначала худшая доступность', () => {
    const s = servicesWithData(normalizeResult(mc));
    expect(s.map((x) => [x.name, x.availability, x.impact])).toEqual([
      ['Бизнес-сервис с целевым RTO 4 ч', 0.8, 0.2],
      ['Бизнес-сервис с целевым RTO 30 мин', 0.9634, 0.0365],
    ]);
  });

  it('с каталогом — настоящие названия', () => {
    const s = servicesWithData(normalizeResult(mc), new Map([['s1', 'Онлайн-платежи']]));
    expect(s.find((x) => x.id === 's1')?.name).toBe('Онлайн-платежи');
  });
});

describe('предупреждения расчёта по-русски', () => {
  it('эффекты мер вне сценария', () => {
    expect(warningText('4 control effect(s) matched no scenario parameter')).toBe(
      '4 эффекта из набора мер защиты относятся к активам, которых нет в этом сценарии, — на этот результат они не влияют.',
    );
    expect(warningText('something else')).toBe('something else');
  });
});

describe('сравнение: ответ сервера impact_score.{baseline,treated}', () => {
  it('распознаётся без результатов запусков', () => {
    const c = normalizeComparison(
      { paired: true, impact_score: { baseline: '13.54', treated: '3.70', absolute_reduction: '9.84', relative_reduction_percent: '72.67' } },
      null,
      null,
    );
    expect(c.impact).toEqual({ baseline: 13.54, treated: 3.7, absolute: 9.84, relativePct: 72.67 });
    expect(c.paired).toBe(true);
  });
});

describe('обзор: уровни только активных рисков', () => {
  it('принятые и закрытые не считаются; уровень после мер, иначе до мер', () => {
    const b = activeBandBreakdown([
      { status: 'treatment_planned', latest_residual_band: 'medium', latest_inherent_band: 'high' },
      { status: 'identified', latest_residual_band: null, latest_inherent_band: 'critical' },
      { status: 'assessed', latest_residual_band: null, latest_inherent_band: null },
      { status: 'closed', latest_residual_band: 'medium', latest_inherent_band: 'critical' },
      { status: 'accepted', latest_residual_band: 'low', latest_inherent_band: 'low' },
    ]);
    expect(b.total).toBe(3);
    expect(Object.fromEntries(b.rows.map((r) => [r.band, r.count]))).toEqual({ critical: 1, high: 0, medium: 1, low: 0, unassessed: 1 });
  });
});
