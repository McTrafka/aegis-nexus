import { describe, expect, it } from 'vitest';
import type { RunRead } from '../api/types';
import { normalizeResult } from './result';
import {
  affectedComponents,
  availableMetrics,
  counterpartFor,
  isStageActive,
  outcomeSummary,
  pollInterval,
  runErrorText,
  runProgress,
  runStage,
  servicesWithData,
  STAGE_TEXT,
} from './runOutcome';

const T0 = '2026-11-01T00:00:00Z';
const ID = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const run = (n: number, p: Partial<RunRead> = {}): RunRead => ({
  id: ID(100 + n), model_id: ID(1), scenario_version_id: ID(50), parameter_set_version_id: ID(60), mode: 'monte_carlo', control_set_id: null,
  status: 'completed', phase: 'finished', progress_percent: 100, current_step: 1, iterations_completed: 200, iteration_count: 200,
  simulator_version: '1', impact_method_version: '1', master_seed: 9090, validation_status: 'valid', error: null,
  created_at: `2026-11-0${n}T00:00:00Z`, updated_at: T0, started_at: T0, finished_at: T0, ...p,
});
const fmt = (v: number) => v.toFixed(1);

describe('состояния запуска', () => {
  it('статусы сервера → понятные этапы', () => {
    expect(runStage('queued')).toBe('preparing');
    expect(runStage('running')).toBe('running');
    expect(runStage('cancel_requested')).toBe('cancelling');
    expect(runStage('completed')).toBe('completed');
    expect(runStage('failed')).toBe('failed');
    expect(runStage('cancelled')).toBe('cancelled');
    expect(runStage('weird')).toBe('unknown');
    expect(runStage(undefined)).toBe('unknown');
    expect(STAGE_TEXT.preparing.title).toBe('Подготовка');
    expect(STAGE_TEXT.running.title).toBe('Выполняется');
    expect(STAGE_TEXT.completed.title).toBe('Завершено');
    expect(STAGE_TEXT.failed.title).toBe('Ошибка');
    expect(STAGE_TEXT.cancelled.title).toBe('Отменено');
    expect(['preparing', 'running', 'cancelling'].every((s) => isStageActive(s as never))).toBe(true);
    expect(['completed', 'failed', 'cancelled', 'unknown'].some((s) => isStageActive(s as never))).toBe(false);
  });

  it('прогресс — только из полей RunRead', () => {
    expect(runProgress(run(1, { status: 'running', progress_percent: 40, iterations_completed: 80 }))).toEqual({ percent: 40, iterations: '80 из 200' });
    expect(runProgress(run(1, { progress_percent: 140 })).percent).toBe(100);
    expect(runProgress(run(1, { mode: 'deterministic', iteration_count: null, iterations_completed: null })).iterations).toBeNull();
    expect(runProgress(run(1, { iterations_completed: null, iteration_count: 50 })).iterations).toBe('0 из 50');
  });

  it('текст ошибки запуска', () => {
    expect(runErrorText(run(1, { error: { detail: 'Worker timeout' } }))).toBe('Worker timeout');
    expect(runErrorText(run(1, { error: { message: 'boom' } }))).toBe('boom');
    expect(runErrorText(run(1, { error: { code: 'x' } }))).toBe('{"code":"x"}');
    expect(runErrorText(run(1))).toBeNull();
  });

  it('опрос: штатно, затем реже, без опроса после завершения', () => {
    expect(pollInterval(true, 0, 2000)).toBe(2000);
    expect(pollInterval(true, 14, 2000)).toBe(2000);
    expect(pollInterval(true, 15, 2000)).toBe(4000);
    expect(pollInterval(true, 30, 2000)).toBe(8000);
    expect(pollInterval(true, 1000, 2000)).toBe(15000);
    expect(pollInterval(false, 3, 2000)).toBe(false);
  });
});

describe('результат: только данные API', () => {
  const full = normalizeResult({
    impact_score: 80,
    quantiles: { p50: 75, p90: 90, p95: 95 },
    components: [
      { id: 'c1', name: 'Межсетевой экран', state: 'failed' },
      { id: 'c2', name: 'VPN-шлюз', state: 'degraded' },
      { id: 'c3', name: 'ERP', state: 'ok' },
    ],
    business_services: [{ id: 'pay', name: 'Платежи', availability: 0.99, impact: 40 }, { id: 'x', name: 'Пустой' }],
  });

  it('показатели: только переданные', () => {
    expect(availableMetrics(full).map((m) => m.key)).toEqual(['impact', 'p50', 'p90', 'p95']);
    expect(availableMetrics(normalizeResult({}))).toEqual([]);
    expect(availableMetrics(normalizeResult({ impact_score: 5 })).map((m) => m.key)).toEqual(['impact']);
  });

  it('затронутые активы — по состоянию из результата; сервисы — только с показателями', () => {
    expect(affectedComponents(full).map((a) => a.name)).toEqual(['Межсетевой экран', 'VPN-шлюз']);
    expect(servicesWithData(full).map((s) => s.name)).toEqual(['Платежи']);
  });

  it('краткий вывод: числа только из ответа', () => {
    const s = outcomeSummary(full, { control_set_id: null }, { scenario: 'Ransomware · v2' }, fmt);
    expect(s.lines[0]).toContain('80.0');
    expect(s.lines.join(' ')).toContain('Затронуто 2 актива модели: Межсетевой экран, VPN-шлюз');
    expect(s.lines.join(' ')).toContain('типичный 75.0, неблагоприятный (p90) 90.0');
    expect(s.measures).toMatch(/не применялись/);
    expect(s.synthetic).toMatch(/не реальный инцидент/);
  });

  it('нет показателей — нет выдуманных чисел и оценок', () => {
    const s = outcomeSummary(normalizeResult({}), { control_set_id: null }, { scenario: 'S' }, fmt);
    expect(s.lines).toEqual(['Сервер не передал показателей для краткого вывода — подробности доступны в технической консоли.']);
    expect(s.lines.join(' ')).not.toMatch(/\d/);
    // без компонентов не утверждается, что ничего не затронуто
    expect(s.lines.join(' ')).not.toMatch(/ни один актив/);
  });

  it('все компоненты в рабочем состоянии — так и сказано', () => {
    const s = outcomeSummary(normalizeResult({ components: [{ id: 'a', name: 'A', state: 'ok' }] }), { control_set_id: null }, { scenario: 'S' }, fmt);
    expect(s.lines).toContain('По данным расчёта ни один актив модели не перешёл в нерабочее состояние.');
  });

  it('меры защиты: факт применения без заявлений об эффективности', () => {
    const s = outcomeSummary(full, { control_set_id: ID(70) }, { scenario: 'S', controlSet: 'EDR · v1' }, fmt);
    expect(s.measures).toContain('«EDR · v1»');
    expect(s.measures).toMatch(/только сравнение/);
    expect(`${s.lines.join(' ')} ${s.measures}`).not.toMatch(/снизил|эффективн[а-я]* (мер )?(подтвержд|доказ)|сократил/);
  });
});

describe('сопоставимая пара для сравнения', () => {
  it('baseline ↔ treated с теми же входами, seed и итерациями', () => {
    const base = run(1);
    const treated = run(2, { control_set_id: ID(70) });
    const otherSeed = run(3, { control_set_id: ID(70), master_seed: 1 });
    expect(counterpartFor(base, [base, otherSeed, treated])).toEqual({ baseline: base, treated });
    expect(counterpartFor(treated, [base, treated])).toEqual({ baseline: base, treated });
    expect(counterpartFor(otherSeed, [base, otherSeed])).toBeNull();
  });

  it('незавершённый или другой сценарий — пары нет', () => {
    const base = run(1);
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), status: 'running' })])).toBeNull();
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), scenario_version_id: ID(51) })])).toBeNull();
    expect(counterpartFor(base, [base, run(2, { control_set_id: ID(70), iteration_count: 100 })])).toBeNull();
  });
});
