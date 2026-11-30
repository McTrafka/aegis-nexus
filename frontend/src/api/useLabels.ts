// Подписи для идентификаторов из RunRead (scenario_version_id, parameter_set_version_id,
// control_set_id, model_id) — чтобы вместо UUID и «?» показывать имя и версию.

import { useMemo } from 'react';
import { useControlSets, useModels, useParameterSets, useScenarios } from './queries';
import type { ControlSetRead, ModelRead, ParameterSetRead, RunRead, ScenarioVersionRead } from './types';

export interface Labels {
  scenario: (versionId: string | null | undefined) => string;
  parameterSet: (id: string | null | undefined) => string;
  controlSet: (id: string | null | undefined) => string;
  model: (id: string | null | undefined) => string;
  run: (r: RunRead) => string;
  scenarios: Map<string, ScenarioVersionRead>;
  parameterSets: Map<string, ParameterSetRead>;
  controlSets: Map<string, ControlSetRead>;
  models: Map<string, ModelRead>;
}

const short = (id: string) => id.slice(0, 8);

export function useLabels(): Labels {
  const sc = useScenarios();
  const ps = useParameterSets();
  const cs = useControlSets();
  const md = useModels();

  return useMemo(() => {
    const scenarios = new Map((sc.data?.items ?? []).map((x) => [x.version_id, x] as const));
    const parameterSets = new Map((ps.data?.items ?? []).map((x) => [x.id, x] as const));
    const controlSets = new Map((cs.data?.items ?? []).map((x) => [x.id, x] as const));
    const models = new Map((md.data?.items ?? []).map((x) => [x.id, x] as const));
    const scenario = (id: string | null | undefined) => {
      if (!id) return '—';
      const x = scenarios.get(id);
      return x ? `${x.name} · v${x.version_no}` : short(id);
    };
    const parameterSet = (id: string | null | undefined) => {
      if (!id) return '—';
      const x = parameterSets.get(id);
      return x ? `${x.name} · v${x.version_no}` : short(id);
    };
    const controlSet = (id: string | null | undefined) => {
      if (!id) return 'без мер';
      const x = controlSets.get(id);
      return x ? `${x.name} · v${x.version_no}` : short(id);
    };
    const model = (id: string | null | undefined) => {
      if (!id) return '—';
      const x = models.get(id);
      return x ? `${x.name} · v${x.version_no}` : short(id);
    };
    const run = (r: RunRead) =>
      `${scenario(r.scenario_version_id)} · ${r.mode === 'deterministic' ? 'пошаговый' : 'вероятностный'} · ${r.control_set_id ? `с мерами (${controlSet(r.control_set_id)})` : 'без мер'} · seed ${r.master_seed} · ${short(r.id)}`;
    return { scenario, parameterSet, controlSet, model, run, scenarios, parameterSets, controlSets, models };
  }, [sc.data, ps.data, cs.data, md.data]);
}
