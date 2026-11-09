// Сборка тел ScenarioCreate / ParameterSetCreate из полей формы с проверкой правил backend.

import type { CommonCauseCreate, ControlEffectCreate, ControlSetCreate, ParameterSetCreate, ScenarioCreate, ScenarioRecoveryCreate, ScenarioSeedCreate } from '../api/types';

const KEY_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const int = (v: string, min: number, max: number) => /^\d+$/.test(v.trim()) && Number(v) >= min && Number(v) <= max;
const prob = (v: string) => v.trim() !== '' && Number.isFinite(Number(v)) && Number(v) >= 0 && Number(v) <= 1;

export type SeedRow = { component_id: string; initial_state: 'degraded' | 'failed'; start_step: string; p: string };
export type RecRow = { component_id: string; delay: string; time: string };
export type CcRow = { external_key: string; name: string; start_step: string; p: string; shock: string; targets: string[] };

/** Сборка ScenarioCreate из строк формы + проверка правил backend (см. ScenarioCreate.unique_entries). */
export function buildScenario(name: string, description: string, modelId: string, seeds: SeedRow[], recs: RecRow[], ccs: CcRow[]): { body: ScenarioCreate | null; errors: string[] } {
  const errors: string[] = [];
  if (!name.trim() || name.trim().length > 200) errors.push('Название: от 1 до 200 символов');
  if (description.length > 2000) errors.push('Описание: до 2000 символов');
  if (!modelId) errors.push('Выберите опубликованную модель');
  if (!seeds.length && !ccs.length) errors.push('Нужен хотя бы один начальный отказ или common-cause событие');
  const seedOut: ScenarioSeedCreate[] = [];
  const seedKeys = new Set<string>();
  seeds.forEach((s, i) => {
    if (!s.component_id) errors.push(`Начальный отказ ${i + 1}: выберите компонент`);
    if (!int(s.start_step, 0, 100)) errors.push(`Начальный отказ ${i + 1}: шаг 0…100`);
    if (s.p.trim() !== '' && !prob(s.p)) errors.push(`Начальный отказ ${i + 1}: вероятность 0…1`);
    const k = `${s.component_id}:${s.start_step}`;
    if (seedKeys.has(k)) errors.push(`Начальный отказ ${i + 1}: дубликат компонента и шага`);
    seedKeys.add(k);
    seedOut.push({ component_id: s.component_id, initial_state: s.initial_state, start_step: Number(s.start_step), initial_failure_probability: s.p.trim() === '' ? null : Number(s.p) });
  });
  const recOut: ScenarioRecoveryCreate[] = [];
  const recKeys = new Set<string>();
  recs.forEach((r, i) => {
    if (!r.component_id) errors.push(`Восстановление ${i + 1}: выберите компонент`);
    if (!int(r.delay, 0, 100) || !int(r.time, 0, 100)) errors.push(`Восстановление ${i + 1}: задержка и длительность 0…100 шагов`);
    if (recKeys.has(r.component_id)) errors.push(`Восстановление ${i + 1}: компонент уже указан`);
    recKeys.add(r.component_id);
    recOut.push({ component_id: r.component_id, recovery_start_delay_steps: Number(r.delay), recovery_time_steps: Number(r.time) });
  });
  const ccOut: CommonCauseCreate[] = [];
  const ccKeys = new Set<string>();
  ccs.forEach((c, i) => {
    if (!KEY_RE.test(c.external_key)) errors.push(`Common-cause ${i + 1}: ключ — латиница, цифры, _ . : - (до 128)`);
    if (!c.name.trim()) errors.push(`Common-cause ${i + 1}: укажите название`);
    if (!int(c.start_step, 0, 100)) errors.push(`Common-cause ${i + 1}: шаг 0…100`);
    if (c.p.trim() !== '' && !prob(c.p)) errors.push(`Common-cause ${i + 1}: условная вероятность 0…1`);
    if (!prob(c.shock)) errors.push(`Common-cause ${i + 1}: сила воздействия 0…1`);
    if (!c.targets.length) errors.push(`Common-cause ${i + 1}: выберите хотя бы один компонент`);
    if (ccKeys.has(c.external_key)) errors.push(`Common-cause ${i + 1}: ключ повторяется`);
    ccKeys.add(c.external_key);
    ccOut.push({ external_key: c.external_key, name: c.name.trim(), start_step: Number(c.start_step), conditional_probability: c.p.trim() === '' ? null : Number(c.p), shock_strength: Number(c.shock), target_component_ids: c.targets });
  });
  if (errors.length) return { body: null, errors };
  return { body: { name: name.trim(), description: description.trim() || null, model_id: modelId, seeds: seedOut, recoveries: recOut, common_cause_events: ccOut }, errors };
}

export function buildParameterSet(f: { model_id: string; name: string; mode: 'deterministic' | 'monte_carlo'; max_steps: string; step: string; iterations: string; parameters: string }): { body: ParameterSetCreate | null; errors: string[] } {
  const errors: string[] = [];
  if (!f.model_id) errors.push('Выберите опубликованную модель');
  if (!f.name.trim() || f.name.trim().length > 200) errors.push('Название: от 1 до 200 символов');
  if (!int(f.max_steps, 1, 100)) errors.push('Максимум шагов: 1…100');
  if (f.step.trim() !== '' && !(Number(f.step) > 0)) errors.push('Длительность шага: число больше 0 (минуты)');
  if (f.mode === 'monte_carlo' && !int(f.iterations, 1, 5000)) errors.push('Итерации Monte Carlo: 1…5000');
  let parameters: Record<string, unknown> = {};
  if (f.parameters.trim()) {
    try {
      const v = JSON.parse(f.parameters);
      if (typeof v !== 'object' || v === null || Array.isArray(v)) errors.push('Параметры: JSON-объект');
      else parameters = v as Record<string, unknown>;
    } catch {
      errors.push('Параметры: некорректный JSON');
    }
  }
  if (errors.length) return { body: null, errors };
  const body: ParameterSetCreate = { model_id: f.model_id, name: f.name.trim(), mode: f.mode, max_steps: Number(f.max_steps), parameters };
  if (f.step.trim() !== '') body.step_duration_minutes = Number(f.step);
  body.monte_carlo_iterations = f.mode === 'monte_carlo' ? Number(f.iterations) : null;
  return { body, errors };
}


// ---------- Control Set ----------
export interface EffectRow {
  control_id: string;
  target_type: 'component' | 'dependency' | 'redundancy_group';
  target_id: string;
  parameter_name: 'failure_probability_multiplier' | 'propagation_probability_multiplier' | 'recovery_time_multiplier';
  multiplier: string;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function buildControlSet(modelId: string, name: string, rows: EffectRow[]): { body: ControlSetCreate | null; errors: string[] } {
  const errors: string[] = [];
  if (!modelId) errors.push('Выберите опубликованную модель');
  if (!name.trim() || name.trim().length > 200) errors.push('Название: от 1 до 200 символов');
  const effects: ControlEffectCreate[] = [];
  rows.forEach((r, i) => {
    const n = i + 1;
    if (!r.control_id) errors.push(`Эффект ${n}: выберите опубликованный контроль`);
    if (!UUID.test(r.target_id.trim())) errors.push(`Эффект ${n}: выберите цель`);
    const m = Number(r.multiplier);
    if (r.multiplier.trim() === '' || !Number.isFinite(m) || m < 0 || m > 10) errors.push(`Эффект ${n}: множитель 0…10`);
    effects.push({ protective_control_id: r.control_id, target_type: r.target_type, target_id: r.target_id.trim(), parameter_name: r.parameter_name, multiplier: m });
  });
  if (errors.length) return { body: null, errors };
  return { body: { model_id: modelId, name: name.trim(), effects }, errors };
}
