// Сравнение Baseline / Treated. Логика вычислений вынесена из UI ради тестируемости.

import { toCsv, type CsvValue } from './csv';
import type { NormalizedResult } from './result';

export interface Delta {
  baseline: number | null;
  treated: number | null;
  absolute: number | null; // baseline - treated (положительное = снижение риска)
  relativePct: number | null; // % снижения относительно baseline
}

export interface ItemDelta extends Delta {
  id: string;
  name: string;
}

export interface PairingCheck {
  key: string;
  label: string;
  baseline: string | null;
  treated: string | null;
  match: boolean;
}

export interface ComparisonIssue {
  level: 'error' | 'warning';
  message: string;
}

export interface Comparison {
  impact: Delta;
  p50: Delta;
  p90: Delta;
  p95: Delta;
  components: ItemDelta[];
  services: ItemDelta[];
  serviceAvailability: ItemDelta[];
  pairing: PairingCheck[];
  paired: boolean;
  issues: ComparisonIssue[];
}

export function delta(baseline: number | null, treated: number | null): Delta {
  if (baseline === null || treated === null) return { baseline, treated, absolute: null, relativePct: null };
  const absolute = baseline - treated;
  const relativePct = baseline === 0 ? (treated === 0 ? 0 : null) : (absolute / Math.abs(baseline)) * 100;
  return { baseline, treated, absolute, relativePct };
}

function byId<T extends { id: string; name: string }>(
  a: T[],
  b: T[],
  getter: (x: T) => number | null,
): ItemDelta[] {
  const ids = new Map<string, string>();
  for (const x of a) ids.set(x.id, x.name);
  for (const x of b) if (!ids.has(x.id)) ids.set(x.id, x.name);
  const ma = new Map(a.map((x) => [x.id, x]));
  const mb = new Map(b.map((x) => [x.id, x]));
  return [...ids.entries()].map(([id, name]) => {
    const va = ma.get(id);
    const vb = mb.get(id);
    return { id, name, ...delta(va ? getter(va) : null, vb ? getter(vb) : null) };
  });
}

export function compareResults(base: NormalizedResult, treat: NormalizedResult): Comparison {
  const issues: ComparisonIssue[] = [];

  if (base.controlSetId) issues.push({ level: 'error', message: 'Baseline-запуск выполнен с Control Set. Для baseline выберите запуск без контролей.' });
  if (!treat.controlSetId) issues.push({ level: 'error', message: 'Treated-запуск выполнен без Control Set.' });
  if (base.runId && base.runId === treat.runId) issues.push({ level: 'error', message: 'Выбран один и тот же запуск.' });

  const pairing: PairingCheck[] = [
    { key: 'model', label: 'Инфраструктурная модель', baseline: base.modelId, treated: treat.modelId },
    { key: 'model_version', label: 'Версия модели', baseline: base.modelVersion, treated: treat.modelVersion },
    { key: 'scenario', label: 'Сценарий', baseline: base.scenarioId, treated: treat.scenarioId },
    { key: 'scenario_version', label: 'Версия сценария', baseline: base.scenarioVersion, treated: treat.scenarioVersion },
    { key: 'parameter_set', label: 'Parameter set', baseline: base.parameterSetId, treated: treat.parameterSetId },
    { key: 'parameter_set_version', label: 'Версия parameter set', baseline: base.parameterSetVersion, treated: treat.parameterSetVersion },
    { key: 'mode', label: 'Режим', baseline: base.mode, treated: treat.mode },
    { key: 'seed', label: 'Master seed', baseline: base.seed, treated: treat.seed },
    { key: 'iterations', label: 'Итерации', baseline: base.iterations?.toString() ?? null, treated: treat.iterations?.toString() ?? null },
  ]
    // Поля, отсутствующие в обоих ответах, не участвуют в проверке
    .filter((p) => p.baseline !== null || p.treated !== null)
    .map((p) => ({ ...p, match: p.baseline !== null && p.baseline === p.treated }));

  const critical = new Set(['model', 'scenario', 'parameter_set']);
  const incompatible = pairing.filter((p) => critical.has(p.key) && !p.match);
  if (incompatible.length) {
    issues.push({ level: 'error', message: `Запуски несовместимы: различаются ${incompatible.map((p) => p.label.toLowerCase()).join(', ')}.` });
  }
  const seedCheck = pairing.find((p) => p.key === 'seed');
  const paired = pairing.length > 0 && pairing.every((p) => p.match) && !!seedCheck;
  if (!paired) {
    issues.push({
      level: 'warning',
      message:
        'Сравнение не является paired: seed или входные параметры не совпадают (или не переданы backend). Разница может отражать случайную вариацию, а не эффект контролей.',
    });
  }

  return {
    impact: delta(base.impactScore, treat.impactScore),
    p50: delta(base.quantiles?.p50 ?? null, treat.quantiles?.p50 ?? null),
    p90: delta(base.quantiles?.p90 ?? null, treat.quantiles?.p90 ?? null),
    p95: delta(base.quantiles?.p95 ?? null, treat.quantiles?.p95 ?? null),
    components: byId(base.components, treat.components, (c) => c.contribution),
    services: byId(base.services, treat.services, (s) => s.impact),
    serviceAvailability: byId(base.services, treat.services, (s) => s.availability),
    pairing,
    paired,
    issues,
  };
}

export function comparisonToCsv(c: Comparison, baselineId: string, treatedId: string): string {
  const rows: CsvValue[][] = [];
  const push = (section: string, id: string, name: string, d: Delta) =>
    rows.push([section, id, name, d.baseline, d.treated, d.absolute, d.relativePct]);
  push('summary', 'impact_score', 'Impact score', c.impact);
  push('summary', 'p50', 'p50', c.p50);
  push('summary', 'p90', 'p90', c.p90);
  push('summary', 'p95', 'p95', c.p95);
  for (const x of c.components) push('component', x.id, x.name, x);
  for (const x of c.services) push('business_service', x.id, x.name, x);
  for (const p of c.pairing) rows.push(['pairing', p.key, p.label, p.baseline, p.treated, p.match ? 'match' : 'mismatch', null]);
  rows.push(['meta', 'baseline_run_id', '', baselineId, null, null, null]);
  rows.push(['meta', 'treated_run_id', '', treatedId, null, null, null]);
  rows.push(['meta', 'paired', '', String(c.paired), null, null, null]);
  return toCsv(['section', 'id', 'name', 'baseline', 'treated', 'absolute_reduction', 'relative_reduction_pct'], rows);
}
