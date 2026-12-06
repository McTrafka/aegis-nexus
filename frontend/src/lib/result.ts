// Нормализация результата симуляции.
//
// Схема результата в ТЗ описана перечнем показателей, без точных имён полей.
// Нормализатор принимает несколько правдоподобных форм и сводит их к одной модели
// для экранов. При известной схеме OpenAPI правьте только этот файл.

import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

export interface ComponentState {
  id: string;
  name: string;
  state: string;
  contribution: number | null;
  failureProbability: number | null;
  downtime: number | null;
}

export interface ServiceImpact {
  id: string;
  name: string;
  availability: number | null; // доля 0..1
  impact: number | null;
  /** Целевое RTO сервиса, минуты. */
  rto: number | null;
  /** Целевое RPO сервиса, минуты. */
  rpo: number | null;
  /** Расчётное время восстановления, минуты; null — не восстановлен к концу сценария (или поля нет). */
  recoveryMinutes: number | null;
  /** Расчётная потеря данных, минуты; null — не моделируется (старые результаты отдают 0). */
  dataLossMinutes: number | null;
  /** Шаг сценария, на котором сервис впервые затронут (необязательное поле сервера). */
  firstImpactStep: number | null;
  /** Был ли у сервиса эффект: недоступность, последствия или шаг первого влияния. */
  hadImpact: boolean;
}

export interface HistogramBin {
  label: string;
  from: number;
  to: number;
  count: number;
}

export interface CascadeStep {
  step: number;
  failed: number;
  events: number;
}

export interface Quantiles {
  /** С OpenAPI 0.18.0-working; в результатах, сохранённых раньше, нет (null → «нет данных»). */
  p05: number | null;
  /** С OpenAPI 0.18.0-working; в результатах, сохранённых раньше, нет (null → «нет данных»). */
  p10: number | null;
  p50: number | null;
  p90: number | null;
  p95: number | null;
}

export interface ConfidenceInterval {
  level: number | null;
  lower: number | null;
  upper: number | null;
}

export interface NormalizedResult {
  runId: string | null;
  mode: string | null;
  impactScore: number | null;
  quantiles: Quantiles | null;
  /**
   * Доля итераций Monte Carlo без влияния (0..1): impact_score итерации — та же величина, по которой
   * считаются квантили, — равен 0.000000. null — результат без этого поля (сохранён до 0.18.0).
   */
  zeroImpactShare: number | null;
  zeroImpactIterations: number | null;
  /** execution_semantics.kind (0.18.0): conditional_on_initial_failures | sampled_iterations. */
  executionSemantics: string | null;
  confidenceInterval: ConfidenceInterval | null;
  mean: number | null;
  stdDev: number | null;
  rto: number | null;
  rpo: number | null;
  timeUnit: string;
  components: ComponentState[];
  services: ServiceImpact[];
  /** Среднее число затронутых активов за повтор (Монте-Карло), если сервер его передал. */
  meanImpactedComponents?: number | null;
  distribution: HistogramBin[];
  cascade: CascadeStep[];
  traceEventCount: number | null;
  warnings: string[];
  assumptions: string[];
  provenance: Record<string, unknown> | null;
  checksum: string | null;
  publicationStatus: string | null;
  synthetic: boolean | null;
  seed: string | null;
  iterations: number | null;
  modelId: string | null;
  modelVersion: string | null;
  scenarioId: string | null;
  scenarioVersion: string | null;
  parameterSetId: string | null;
  parameterSetVersion: string | null;
  controlSetId: string | null;
}

type Obj = Record<string, unknown>;

function isObj(v: unknown): v is Obj {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Значение по первому существующему пути: 'a.b.c'. */
export function pick(o: unknown, ...paths: string[]): unknown {
  for (const p of paths) {
    let cur: unknown = o;
    for (const seg of p.split('.')) {
      if (!isObj(cur)) {
        cur = undefined;
        break;
      }
      cur = cur[seg];
    }
    if (cur !== undefined && cur !== null) return cur;
  }
  return undefined;
}

export function num(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) return Number(v);
  return null;
}

function str(v: unknown): string | null {
  if (typeof v === 'string' && v) return v;
  if (typeof v === 'number') return String(v);
  return null;
}

function strList(v: unknown): string[] {
  if (!Array.isArray(v)) return typeof v === 'string' ? [v] : [];
  return v
    .map((x) => {
      if (typeof x === 'string') return x;
      if (isObj(x)) return str(x.message) ?? str(x.detail) ?? str(x.text) ?? str(x.code) ?? JSON.stringify(x);
      return String(x);
    })
    .filter(Boolean);
}

function asArray(v: unknown): Obj[] {
  if (Array.isArray(v)) return v.filter(isObj);
  // Словарь { id: {...} } -> массив
  if (isObj(v)) return Object.entries(v).map(([id, x]) => (isObj(x) ? { id, ...x } : { id, value: x }));
  return [];
}

/** Доля 0..1 из процента или доли. */
function fraction(v: unknown): number | null {
  const n = num(v);
  if (n === null) return null;
  return n > 1 ? n / 100 : n;
}

export function histogram(samples: number[], bins = 20): HistogramBin[] {
  const vals = samples.filter((x) => Number.isFinite(x));
  if (vals.length === 0) return [];
  let min = Infinity;
  let max = -Infinity;
  for (const x of vals) {
    if (x < min) min = x;
    if (x > max) max = x;
  }
  if (min === max) return [{ label: fmtBin(min, max), from: min, to: max, count: vals.length }];
  const width = (max - min) / bins;
  const counts = new Array<number>(bins).fill(0);
  for (const x of vals) counts[Math.min(bins - 1, Math.floor((x - min) / width))]++;
  return counts.map((count, i) => {
    const from = min + i * width;
    const to = from + width;
    return { label: fmtBin(from, to), from, to, count };
  });
}

function fmtBin(a: number, b: number): string {
  const r = (x: number) => (Math.abs(x) >= 100 ? x.toFixed(0) : x.toFixed(2));
  return a === b ? r(a) : `${r(a)}–${r(b)}`;
}

/** Квантиль по отсортированной выборке (линейная интерполяция, как numpy 'linear'). */
export function quantile(sorted: number[], q: number): number | null {
  if (sorted.length === 0) return null;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

function normalizeDistribution(r: unknown): { bins: HistogramBin[]; samples: number[] } {
  const samplesRaw = pick(r, 'samples', 'impact_samples', 'monte_carlo.samples', 'distribution.samples');
  const samples = Array.isArray(samplesRaw) ? samplesRaw.map(num).filter((x): x is number => x !== null) : [];

  const histRaw = pick(r, 'distribution.bins', 'distribution.histogram', 'histogram', 'monte_carlo.histogram', 'distribution');
  if (Array.isArray(histRaw) && histRaw.length && isObj(histRaw[0])) {
    const bins = (histRaw as Obj[]).map((b) => {
      const from = num(b.from ?? b.lower ?? b.bin_start ?? b.start ?? b.x0) ?? 0;
      const to = num(b.to ?? b.upper ?? b.bin_end ?? b.end ?? b.x1) ?? from;
      return { from, to, count: num(b.count ?? b.frequency ?? b.n ?? b.value) ?? 0, label: fmtBin(from, to) };
    });
    return { bins, samples };
  }
  // { counts: [...], edges: [...] } (numpy.histogram)
  const counts = pick(r, 'distribution.counts', 'histogram.counts');
  const edges = pick(r, 'distribution.edges', 'distribution.bin_edges', 'histogram.edges', 'histogram.bin_edges');
  if (Array.isArray(counts) && Array.isArray(edges) && edges.length === counts.length + 1) {
    const bins = counts.map((c, i) => {
      const from = num(edges[i]) ?? 0;
      const to = num(edges[i + 1]) ?? from;
      return { from, to, count: num(c) ?? 0, label: fmtBin(from, to) };
    });
    return { bins, samples };
  }
  return { bins: samples.length ? histogram(samples) : [], samples };
}

export function normalizeCascade(r: unknown): CascadeStep[] {
  const raw = pick(r, 'cascade', 'cascade_steps', 'timeline', 'steps');
  if (Array.isArray(raw)) {
    return asArray(raw).map((s, i) => ({
      step: num(s.step ?? s.index ?? s.t ?? s.time) ?? i,
      failed: num(s.failed ?? s.failed_count ?? s.failed_components) ?? (Array.isArray(s.failed_components) ? s.failed_components.length : 0),
      events: num(s.events ?? s.event_count) ?? (Array.isArray(s.events) ? s.events.length : 0),
    }));
  }
  // По trace events: группировка по шагу
  const trace = pick(r, 'trace_events', 'trace', 'events');
  if (Array.isArray(trace) && trace.length) {
    const byStep = new Map<number, { failed: number; events: number }>();
    for (const e of asArray(trace)) {
      const step = num(e.step ?? e.t ?? e.time ?? e.tick) ?? 0;
      const cur = byStep.get(step) ?? { failed: 0, events: 0 };
      cur.events++;
      const kind = String(e.type ?? e.kind ?? e.event ?? '').toLowerCase();
      if (kind.includes('fail') || kind.includes('down') || kind.includes('propag')) cur.failed++;
      byStep.set(step, cur);
    }
    return [...byStep.entries()].sort((a, b) => a[0] - b[0]).map(([step, v]) => ({ step, ...v }));
  }
  return [];
}

/** Минуты из `*_minutes`; старые поля без единицы считаются минутами, `*_hours` переводятся в минуты. */
function serviceMinutes(s: Obj, minutesKey: string, plainKey: string, hoursKey: string): number | null {
  const m = num(s[minutesKey] ?? s[plainKey]);
  if (m !== null) return m;
  const h = num(s[hoursKey]);
  return h === null ? null : h * 60;
}

function serviceHadImpact(s: Obj): boolean {
  if (num(s.first_impact_step) !== null) return true;
  const impact = num(s.service_impact ?? s.impact ?? s.impact_score ?? s.loss);
  if (impact !== null && impact > 0) return true;
  const avail = fraction(s.availability ?? s.availability_percent ?? s.uptime);
  return avail !== null && avail < 1;
}

export function normalizeResult(raw: unknown): NormalizedResult {
  const r = isObj(raw) && isObj(raw.result) ? { ...raw, ...raw.result } : raw;
  const { bins, samples } = normalizeDistribution(r);

  const sorted = [...samples].sort((a, b) => a - b);
  const q = pick(r, 'quantiles', 'impact_quantiles', 'monte_carlo.quantiles', 'statistics.quantiles', 'summary.quantiles');
  let quantiles: Quantiles | null = null;
  if (isObj(q)) {
    quantiles = {
      p05: num(q.p05 ?? q['0.05']),
      p10: num(q.p10 ?? q['0.1']),
      p50: num(q.p50 ?? q['0.5'] ?? q.median),
      p90: num(q.p90 ?? q['0.9']),
      p95: num(q.p95 ?? q['0.95']),
    };
  } else if (num(pick(r, 'p50', 'impact_p50')) !== null) {
    quantiles = { p05: num(pick(r, 'p05', 'impact_p05')), p10: num(pick(r, 'p10', 'impact_p10')), p50: num(pick(r, 'p50', 'impact_p50')), p90: num(pick(r, 'p90', 'impact_p90')), p95: num(pick(r, 'p95', 'impact_p95')) };
  } else if (sorted.length) {
    quantiles = { p05: quantile(sorted, 0.05), p10: quantile(sorted, 0.1), p50: quantile(sorted, 0.5), p90: quantile(sorted, 0.9), p95: quantile(sorted, 0.95) };
  }

  const shareRaw = num(pick(r, 'monte_carlo.zero_impact_share'));
  const zeroImpactShare = shareRaw !== null && shareRaw >= 0 && shareRaw <= 1 ? shareRaw : null;
  const zeroIterationsRaw = num(pick(r, 'monte_carlo.zero_impact_iterations'));
  const zeroImpactIterations = zeroIterationsRaw !== null && Number.isInteger(zeroIterationsRaw) && zeroIterationsRaw >= 0 ? zeroIterationsRaw : null;

  const ciRaw = pick(r, 'confidence_interval', 'ci', 'monte_carlo.confidence_interval_95', 'monte_carlo.confidence_interval', 'statistics.confidence_interval', 'summary.confidence_interval');
  let confidenceInterval: ConfidenceInterval | null = null;
  if (Array.isArray(ciRaw) && ciRaw.length === 2) {
    confidenceInterval = { level: 0.95, lower: num(ciRaw[0]), upper: num(ciRaw[1]) };
  } else if (isObj(ciRaw)) {
    confidenceInterval = {
      level: fraction(ciRaw.level ?? ciRaw.confidence ?? 0.95),
      lower: num(ciRaw.lower ?? ciRaw.low ?? ciRaw.lo),
      upper: num(ciRaw.upper ?? ciRaw.high ?? ciRaw.hi),
    };
  }

  const components: ComponentState[] = asArray(pick(r, 'components', 'component_states', 'component_results')).map((c) => ({
    id: str(c.id ?? c.component_id) ?? '?',
    name: localizeData(str(c.name ?? c.label) ?? str(c.id ?? c.component_id) ?? '?'),
    state: str(c.state ?? c.status ?? c.final_state) ?? '—',
    contribution: num(c.risk_contribution ?? c.contribution ?? c.impact_contribution ?? c.share),
    failureProbability: num(c.failure_probability ?? c.failure_frequency ?? c.p_failure ?? c.failure_rate),
    downtime: num(c.downtime ?? c.downtime_hours ?? c.outage_duration),
  }));

  const services: ServiceImpact[] = asArray(pick(r, 'service_results', 'business_services', 'services', 'service_impacts', 'business_impact')).map((s) => ({
    id: str(s.id ?? s.service_id) ?? '?',
    name: localizeData(str(s.name ?? s.label) ?? str(s.id ?? s.service_id) ?? '?'),
    availability: fraction(s.availability ?? s.availability_percent ?? s.uptime),
    impact: num(s.service_impact ?? s.impact ?? s.impact_score ?? s.loss),
    rto: serviceMinutes(s, 'rto_target_minutes', 'rto', 'rto_hours'),
    rpo: serviceMinutes(s, 'rpo_target_minutes', 'rpo', 'rpo_hours'),
    recoveryMinutes: num(s.simulated_recovery_minutes),
    dataLossMinutes: num(s.simulated_data_loss_minutes),
    firstImpactStep: num(s.first_impact_step),
    hadImpact: serviceHadImpact(s),
  }));

  const trace = pick(r, 'trace_events', 'trace');
  const prov = pick(r, 'provenance');

  return {
    runId: str(pick(r, 'run_id', 'simulation_run_id', 'id')),
    mode: str(pick(r, 'mode', 'execution_semantics.mode', 'parameter_set.mode', 'provenance.mode')),
    impactScore: num(pick(r, 'impact_score', 'impact.score', 'summary.impact_score', 'mean_impact_score', 'statistics.mean')),
    quantiles,
    zeroImpactShare,
    zeroImpactIterations,
    executionSemantics: str(pick(r, 'execution_semantics.kind')),
    confidenceInterval,
    mean: num(pick(r, 'mean', 'statistics.mean', 'summary.mean')) ?? (sorted.length ? sorted.reduce((a, b) => a + b, 0) / sorted.length : null),
    stdDev: num(pick(r, 'std', 'std_dev', 'stddev', 'statistics.std', 'statistics.std_dev', 'summary.std')),
    rto: num(pick(r, 'rto', 'rto_hours', 'recovery.rto', 'summary.rto')),
    rpo: num(pick(r, 'rpo', 'rpo_hours', 'recovery.rpo', 'summary.rpo')),
    timeUnit: str(pick(r, 'time_unit', 'recovery.unit')) ?? t('shell.unitHours'),
    components,
    services,
    meanImpactedComponents: num(pick(r, 'aggregates.mean_impacted_component_count')),
    distribution: bins,
    cascade: normalizeCascade(r),
    traceEventCount: num(pick(r, 'trace_event_count', 'trace_events_count', 'trace.count')) ?? (Array.isArray(trace) ? trace.length : null),
    warnings: strList(pick(r, 'warnings')),
    assumptions: strList(pick(r, 'assumptions')),
    provenance: isObj(prov) ? prov : null,
    checksum: str(pick(r, 'checksum', 'result_checksum', 'provenance.checksum')),
    publicationStatus: str(pick(r, 'publication_status', 'publication.status')),
    synthetic: typeof pick(r, 'synthetic', 'synthetic_only', 'provenance.synthetic') === 'boolean'
      ? (pick(r, 'synthetic', 'synthetic_only', 'provenance.synthetic') as boolean)
      : null,
    seed: str(pick(r, 'master_seed', 'seed', 'provenance.master_seed', 'provenance.seed', 'parameters.master_seed')),
    iterations: num(pick(r, 'iterations', 'provenance.iterations', 'parameters.iterations', 'monte_carlo.iterations')),
    modelId: str(pick(r, 'model_id', 'provenance.model_id', 'provenance.model.id')),
    modelVersion: str(pick(r, 'model_version', 'provenance.model_version', 'provenance.model.version')),
    scenarioId: str(pick(r, 'scenario_id', 'provenance.scenario_id', 'provenance.scenario.id')),
    scenarioVersion: str(pick(r, 'scenario_version', 'provenance.scenario_version', 'provenance.scenario.version', 'provenance.scenario_checksum')),
    parameterSetId: str(pick(r, 'parameter_set_id', 'provenance.parameter_set_id', 'provenance.parameter_set.id')),
    parameterSetVersion: str(pick(r, 'parameter_set_version', 'provenance.parameter_set_version', 'provenance.parameter_set.version', 'provenance.parameter_set_checksum')),
    controlSetId: str(pick(r, 'control_set_id', 'provenance.control_set_id', 'provenance.control_set.id')),
  };
}
