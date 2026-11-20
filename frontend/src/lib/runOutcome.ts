// Состояние и результат запуска для Рабочей панели (/workspace/simulations/:runId).
//
// Всё, что показывается пользователю, выводится только из ответов API:
//  - состояние, прогресс и итерации — RunRead (GET /simulation-runs/{id});
//  - показатели — результат (GET /simulation-runs/{id}/result, нормализатор src/lib/result.ts);
//  - каскад — GET /simulation-runs/{id}/cascade-trace.
// Если показателя нет в ответе, он не показывается и не заменяется оценкой. Эффективность мер
// защиты здесь не утверждается: она определяется только сравнением сопоставимой пары запусков.

import type { RunRead } from '../api/types';
import { isComparablePair } from './overview';
import type { NormalizedResult } from './result';

export const ASSET_NAME_UNAVAILABLE = 'Название актива недоступно';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function readableAssetName(name: string | undefined, id: string): string | undefined {
  const value = name?.trim();
  return value && value !== id.trim() && !UUID.test(value) ? value : undefined;
}

/**
 * Выбирает понятное название из состава модели или из результата, отбрасывая идентификаторы.
 */
export function withComponentNames(
  result: NormalizedResult,
  components: readonly { id: string; name: string }[] | undefined,
): NormalizedResult {
  const names = new Map(components?.map((component) => [component.id, component.name]));
  return {
    ...result,
    components: result.components.map((component) => {
      const name = readableAssetName(names.get(component.id), component.id)
        ?? readableAssetName(component.name, component.id)
        ?? ASSET_NAME_UNAVAILABLE;
      return { ...component, name };
    }),
  };
}

const plural = (n: number, one: string, few: string, many: string) => {
  const n10 = n % 10;
  const n100 = n % 100;
  if (n10 === 1 && n100 !== 11) return one;
  if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return few;
  return many;
};

export type RunStage = 'preparing' | 'running' | 'cancelling' | 'completed' | 'failed' | 'cancelled' | 'unknown';

export function runStage(status: string | null | undefined): RunStage {
  switch (status) {
    case 'queued':
      return 'preparing';
    case 'running':
      return 'running';
    case 'cancel_requested':
      return 'cancelling';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'unknown';
  }
}

export const STAGE_TEXT: Record<RunStage, { title: string; text: string; tone: 'info' | 'ok' | 'warn' | 'error' }> = {
  preparing: { title: 'Подготовка', text: 'Запуск принят и ожидает начала расчёта.', tone: 'info' },
  running: { title: 'Выполняется', text: 'Идёт расчёт на цифровой модели инфраструктуры.', tone: 'info' },
  cancelling: { title: 'Отменяется', text: 'Запрошена отмена — расчёт останавливается.', tone: 'warn' },
  completed: { title: 'Завершено', text: 'Расчёт завершён, результат готов.', tone: 'ok' },
  failed: { title: 'Ошибка', text: 'Расчёт завершился ошибкой, результат не сформирован.', tone: 'error' },
  cancelled: { title: 'Отменено', text: 'Запуск отменён, результат не сформирован.', tone: 'warn' },
  unknown: { title: 'Состояние неизвестно', text: 'Сервер вернул состояние, которое интерфейс не распознаёт.', tone: 'warn' },
};

export const isStageActive = (s: RunStage) => s === 'preparing' || s === 'running' || s === 'cancelling';

/** Прогресс только из подтверждённых полей RunRead; null — сервер его не сообщил. */
export function runProgress(run: Pick<RunRead, 'progress_percent' | 'iterations_completed' | 'iteration_count'>): {
  percent: number | null;
  iterations: string | null;
} {
  const p = run.progress_percent;
  const percent = typeof p === 'number' && Number.isFinite(p) ? Math.max(0, Math.min(100, p)) : null;
  const iterations = run.iteration_count !== null && run.iteration_count > 0 ? `${run.iterations_completed ?? 0} из ${run.iteration_count}` : null;
  return { percent, iterations };
}

/** Текст ошибки запуска из RunRead.error (как в консоли) или null. */
export function runErrorText(run: Pick<RunRead, 'error'>): string | null {
  const e = run.error as Record<string, unknown> | null;
  if (!e) return null;
  const v = e.detail ?? e.message ?? e.title;
  return typeof v === 'string' && v ? v : JSON.stringify(e);
}

/**
 * Интервал опроса состояния: штатные 2 с в начале, затем реже (×2 каждые 15 ответов), не чаще
 * базового и не реже 15 с. Для завершённого запуска опрос не нужен (false).
 */
export function pollInterval(active: boolean, updates: number, baseMs: number, maxMs = 15_000): number | false {
  if (!active) return false;
  const factor = 2 ** Math.floor(Math.max(0, updates) / 15);
  return Math.min(maxMs, baseMs * factor);
}

// ---------- результат ----------

/** Подтверждённый набор рабочих состояний компонента. Всё остальное известное — «затронут». */
export const OK_STATES: ReadonlySet<string> = new Set(['ok', 'operational', 'up', 'healthy', 'normal', 'available', 'running', 'active', 'nominal']);

export interface AffectedComponent {
  id: string;
  name: string;
  state: string;
}

/** Состояние известно, только если сервер передал непустое значение (нормализатор подставляет «—»). */
export const isKnownState = (state: string | null | undefined): state is string => !!state && state.trim() !== '' && state.trim() !== '—';

export interface ComponentStates {
  /** Компоненты с переданным состоянием вне рабочего набора. */
  affected: AffectedComponent[];
  /** С подтверждённым рабочим состоянием. */
  operational: number;
  /** Без переданного состояния — не считаются ни рабочими, ни затронутыми. */
  unknown: number;
  total: number;
}

export function componentStates(r: NormalizedResult): ComponentStates {
  const out: ComponentStates = { affected: [], operational: 0, unknown: 0, total: r.components.length };
  for (const c of r.components) {
    if (!isKnownState(c.state)) out.unknown++;
    else if (OK_STATES.has(c.state.trim().toLowerCase())) out.operational++;
    else out.affected.push({ id: c.id, name: c.name, state: c.state });
  }
  return out;
}

/** Компоненты, состояние которых в результате передано и отличается от рабочего. */
export function affectedComponents(r: NormalizedResult): AffectedComponent[] {
  return componentStates(r).affected;
}

/**
 * Утверждения о состоянии активов — только по переданным состояниям:
 *  - «ни один актив не перешёл…» — только если состояния переданы для всех компонентов и все рабочие;
 *  - если состояний нет ни у одного компонента — так и сказано;
 *  - если часть неизвестна — подтверждённые затронутые активы и отдельное указание на неизвестные.
 */
export function assetStatements(r: NormalizedResult): string[] {
  const st = componentStates(r);
  if (st.total === 0) return [];
  if (st.unknown === st.total) return ['Сервер не передал состояния активов модели.'];
  const lines: string[] = [];
  if (st.affected.length) {
    const head = st.affected.slice(0, 3).map((a) => a.name).join(', ');
    const n = st.affected.length;
    lines.push(`Затронуто ${n} ${plural(n, 'актив', 'актива', 'активов')} модели: ${head}${n > 3 ? ` и ещё ${n - 3}` : ''}.`);
  } else if (st.unknown === 0) {
    lines.push('По данным расчёта ни один актив модели не перешёл в нерабочее состояние.');
  } else {
    lines.push('Среди активов с переданным состоянием затронутых нет.');
  }
  if (st.unknown > 0) lines.push(`Состояние ${st.unknown} ${plural(st.unknown, 'актива', 'активов', 'активов')} сервером не передано.`);
  return lines;
}

export interface ServiceLine {
  id: string;
  name: string;
  availability: number | null;
  impact: number | null;
}

/** Бизнес-сервисы с переданными показателями (без показателей сервис не выводится). */
export function servicesWithData(r: NormalizedResult): ServiceLine[] {
  return r.services
    .filter((s) => s.availability !== null || s.impact !== null)
    .map((s) => ({ id: s.id, name: s.name, availability: s.availability, impact: s.impact }));
}

export interface Metric {
  key: string;
  label: string;
  value: number;
  hint: string;
}

/** Показатели, которые есть в результате. Отсутствующие — не показываются. */
export function availableMetrics(r: NormalizedResult): Metric[] {
  const out: Metric[] = [];
  const add = (key: string, label: string, v: number | null | undefined, hint: string) => {
    if (typeof v === 'number' && Number.isFinite(v)) out.push({ key, label, value: v, hint });
  };
  add('impact', 'Показатель последствий (impact score)', r.impactScore, 'Расчётная оценка последствий атаки на модели по методу impact. Чем больше — тем тяжелее последствия.');
  add('p50', 'Типичный исход (p50)', r.quantiles?.p50, 'Половина смоделированных исходов не тяжелее этого значения.');
  add('p90', 'Неблагоприятный исход (p90)', r.quantiles?.p90, '9 из 10 смоделированных исходов не тяжелее этого значения.');
  add('p95', 'Тяжёлый исход (p95)', r.quantiles?.p95, '19 из 20 смоделированных исходов не тяжелее этого значения.');
  add('rto', 'Время восстановления (RTO)', r.rto, 'Время восстановления по результату расчёта.');
  add('rpo', 'Допустимая потеря данных (RPO)', r.rpo, 'Потеря данных по результату расчёта.');
  return out;
}

export interface OutcomeSummary {
  /** Короткие утверждения, каждое — только по данным ответа. */
  lines: string[];
  measures: string;
  synthetic: string;
}


/**
 * Краткий человеческий вывод. Утверждения строятся только из переданных значений; если данных нет,
 * об этом сказано прямо. Про меры защиты — только факт применения набора, без оценки эффективности.
 */
export function outcomeSummary(
  r: NormalizedResult,
  run: Pick<RunRead, 'control_set_id'>,
  names: { scenario: string; controlSet?: string | null },
  fmt: (v: number) => string,
): OutcomeSummary {
  const lines: string[] = [];
  const services = servicesWithData(r);
  if (r.impactScore !== null) lines.push(`Сценарий «${names.scenario}» на модели даёт показатель последствий ${fmt(r.impactScore)} (impact score).`);
  const p50 = r.quantiles?.p50 ?? null;
  const p90 = r.quantiles?.p90 ?? null;
  if (p50 !== null && p90 !== null) lines.push(`Разброс исходов: типичный ${fmt(p50)}, неблагоприятный (p90) ${fmt(p90)}.`);
  lines.push(...assetStatements(r));
  if (services.length) lines.push(`Последствия рассчитаны для ${services.length} ${plural(services.length, 'бизнес-сервиса', 'бизнес-сервисов', 'бизнес-сервисов')}.`);
  if (!lines.length) lines.push('Сервер не передал показателей для краткого вывода — подробности доступны в технической консоли.');

  const measures = run.control_set_id
    ? `Применялся набор мер защиты «${names.controlSet ?? 'набор мер'}». Насколько меры снижают последствия, показывает только сравнение с сопоставимым запуском без мер.`
    : 'Меры защиты не применялись: это исходный уровень (baseline) для сравнения.';
  const synthetic = 'Это расчёт на цифровой модели инфраструктуры, а не реальный инцидент. Реальные атаки не выполнялись, рабочие системы не затрагивались.';
  return { lines, measures, synthetic };
}

// ---------- сравнение ----------

/** Сопоставимый запуск «без мер / с мерами» для данного, по правилам backend сравнения. */
export function counterpartFor(run: RunRead, runs: readonly RunRead[]): { baseline: RunRead; treated: RunRead } | null {
  const others = runs.filter((r) => r.id !== run.id).sort((a, b) => b.created_at.localeCompare(a.created_at));
  if (run.control_set_id === null) {
    const t = others.find((x) => isComparablePair(run, x));
    return t ? { baseline: run, treated: t } : null;
  }
  const b = others.find((x) => isComparablePair(x, run));
  return b ? { baseline: b, treated: run } : null;
}

/**
 * Проверка сопоставимой пары по журналу запусков (GET /simulation-runs, последние 200).
 * Отсутствие пары утверждается только по фактически проверенной выборке:
 *  - unavailable — роль не может читать журнал (запрос не выполняется), вывода о паре нет;
 *  - loading / error — вывода о паре нет; при ошибке источник называется и предлагается повтор;
 *  - pair-found — пара найдена (даже если журнал неполный);
 *  - pair-not-found — с охватом checked-complete (проверены все запуски) или checked-partial
 *    (total > items.length: проверены только последние, более ранние — нет).
 */
export type PairCheckState = 'unavailable' | 'loading' | 'error' | 'pair-found' | 'pair-not-found';
export type PairCoverage = 'checked-complete' | 'checked-partial';

export interface PairCheck {
  state: PairCheckState;
  coverage: PairCoverage | null;
  pair: { baseline: RunRead; treated: RunRead } | null;
  checked: number;
  total: number | null;
}

export function pairCheck(
  run: RunRead,
  source: { allowed: boolean; isLoading: boolean; error: unknown; data?: { items: RunRead[]; total: number } },
): PairCheck {
  const none = { pair: null, checked: 0, total: null, coverage: null };
  if (!source.allowed) return { state: 'unavailable', ...none };
  if (!source.data) return { state: source.error ? 'error' : 'loading', ...none };
  const { items, total } = source.data;
  const coverage: PairCoverage = total > items.length ? 'checked-partial' : 'checked-complete';
  const pair = counterpartFor(run, items);
  return { state: pair ? 'pair-found' : 'pair-not-found', coverage, pair, checked: items.length, total };
}
