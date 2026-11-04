// TanStack Query: ключи, загрузчики и мутации. Формы тел запросов помечены ASSUMED —
// сверить с OpenAPI.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { config } from '../config';
import { asList } from '../lib/list';
import { endpoints as E } from './endpoints';
import { apiRequest, http, newIdempotencyKey } from './http';
import type {
  ControlSet,
  HealthStatus,
  InfraModel,
  MlCapabilities,
  MlDataset,
  MlModel,
  MlPrediction,
  ModelStatus,
  ParameterSet,
  RunMode,
  RunStatus,
  Scenario,
  SimulationRun,
  ValidationReport,
} from './types';

export const qk = {
  health: ['health'] as const,
  models: (status?: string) => ['models', { status: status ?? null }] as const,
  model: (id: string) => ['model', id] as const,
  scenarios: ['scenarios'] as const,
  parameterSets: ['parameter-sets'] as const,
  controlSets: ['control-sets'] as const,
  list: (path: string) => ['list', path] as const,
  runs: (status?: string) => ['runs', { status: status ?? null }] as const,
  run: (id: string) => ['run', id] as const,
  result: (id: string) => ['result', id] as const,
  mlCaps: ['ml', 'capabilities'] as const,
  mlDatasets: ['ml', 'datasets'] as const,
  mlModels: ['ml', 'models'] as const,
};

const ACTIVE_RUN: RunStatus[] = ['queued', 'running', 'cancel_requested'];
export const isRunActive = (s?: string) => !!s && (ACTIVE_RUN as string[]).includes(s);

const normalizeModel = (raw: InfraModel): InfraModel => ({
  ...raw,
  version: raw.version ?? raw.version_no,
});

const normalizeRun = (raw: SimulationRun): SimulationRun => ({
  ...raw,
  scenario_id: raw.scenario_id ?? raw.scenario_version_id,
  parameter_set_id: raw.parameter_set_id ?? raw.parameter_set_version_id,
  iterations: raw.iterations ?? raw.iteration_count,
  completed_iterations: raw.completed_iterations ?? raw.iterations_completed,
});

const normalizeComponent = (raw: import('./types').InfraComponent): import('./types').InfraComponent => ({
  ...raw,
  type: raw.type ?? raw.component_type,
});

const normalizeDependency = (raw: import('./types').InfraDependency): import('./types').InfraDependency => ({
  ...raw,
  source: raw.source ?? raw.provider_component_id,
  target: raw.target ?? raw.dependent_component_id,
  type: raw.type ?? raw.dependency_type,
});

// ---------- health ----------
export function useHealth() {
  return useQuery({
    queryKey: qk.health,
    queryFn: ({ signal }) => http.get<HealthStatus>(E.health, undefined, signal),
    refetchInterval: 30_000,
    retry: 0,
  });
}

// ---------- generic list ----------
export function useList<T>(path: string, query?: Record<string, string | undefined>) {
  return useQuery({
    queryKey: [...qk.list(path), query ?? {}],
    queryFn: ({ signal }) => http.get<unknown>(path, query, signal).then((b) => asList<T>(b)),
  });
}

// ---------- infrastructure models ----------
export function useModels(status?: ModelStatus | '') {
  return useQuery({
    queryKey: qk.models(status || undefined),
    queryFn: async ({ signal }) => {
      const page = asList<InfraModel>(await http.get<unknown>(E.models.list, undefined, signal));
      const items = page.items.map(normalizeModel).filter((model) => !status || model.status === status);
      return { ...page, items, total: status ? items.length : page.total };
    },
  });
}

export function useModel(id: string) {
  return useQuery({
    queryKey: qk.model(id),
    queryFn: async ({ signal }) => {
      const [modelResponse, componentsBody, dependenciesBody] = await Promise.all([
        apiRequest<InfraModel>(E.models.one(id), { signal }),
        http.get<unknown>(E.models.components(id), undefined, signal),
        http.get<unknown>(E.models.dependencies(id), undefined, signal),
      ]);
      return {
        ...modelResponse,
        data: {
          ...normalizeModel(modelResponse.data),
          components: asList<import('./types').InfraComponent>(componentsBody).items.map(normalizeComponent),
          dependencies: asList<import('./types').InfraDependency>(dependenciesBody).items.map(normalizeDependency),
        },
      };
    },
  });
}

export function useCreateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; description?: string }) =>
      http.post<InfraModel>(E.models.list, body, { idempotencyKey: newIdempotencyKey() }).then(normalizeModel),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['models'] }),
  });
}

export function useUpdateModel(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, etag }: { body: Partial<InfraModel>; etag: string | null }) =>
      apiRequest<InfraModel>(E.models.one(id), {
        method: 'PATCH',
        json: { name: body.name, description: body.description ?? null },
        ifMatch: etag,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.model(id) });
      qc.invalidateQueries({ queryKey: ['models'] });
    },
  });
}

export type ModelAction = 'validate' | 'submit' | 'publish' | 'archive' | 'nextVersion';

export function useModelAction(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, etag }: { action: ModelAction; etag: string | null }) =>
      apiRequest<InfraModel | ValidationReport>(E.models[action](id), {
        method: 'POST',
        ifMatch: action === 'validate' ? null : etag,
        idempotencyKey: action === 'nextVersion' ? newIdempotencyKey() : undefined,
      }),
    onSuccess: (_r, v) => {
      if (v.action !== 'validate') {
        qc.invalidateQueries({ queryKey: qk.model(id) });
        qc.invalidateQueries({ queryKey: ['models'] });
      }
    },
  });
}

// ---------- scenarios / params / controls (для выбора в запуске) ----------
export const useScenarios = () => useQuery({
  queryKey: qk.scenarios,
  queryFn: async ({ signal }) => {
    const page = asList<Scenario>(await http.get<unknown>(E.scenarios.list, undefined, signal));
    return {
      ...page,
      items: page.items.map((item) => ({
        ...item,
        id: item.version_id ?? item.id,
        version: item.version ?? item.version_no,
      })),
    };
  },
});

export const useParameterSets = () => useQuery({
  queryKey: qk.parameterSets,
  queryFn: async ({ signal }) => {
    const page = asList<ParameterSet>(await http.get<unknown>(E.parameterSets.list, undefined, signal));
    return { ...page, items: page.items.map((item) => ({ ...item, version: item.version ?? item.version_no })) };
  },
});

export const useControlSets = () => useQuery({
  queryKey: qk.controlSets,
  queryFn: async ({ signal }) => {
    const page = asList<ControlSet>(await http.get<unknown>(E.controlSets.list, undefined, signal));
    return { ...page, items: page.items.map((item) => ({ ...item, version: item.version ?? item.version_no })) };
  },
});

// ---------- runs ----------
export function useRuns(status?: RunStatus | '') {
  return useQuery({
    queryKey: qk.runs(status || undefined),
    queryFn: async ({ signal }) => {
      const page = asList<SimulationRun>(await http.get<unknown>(E.runs.list, undefined, signal));
      const items = page.items.map(normalizeRun).filter((run) => !status || run.status === status);
      return { ...page, items, total: status ? items.length : page.total };
    },
    // Обновлять список, пока есть активные запуски
    refetchInterval: (q) => (q.state.data?.items.some((r) => isRunActive(r.status)) ? config.runPollIntervalMs * 2 : false),
  });
}

export function useRun(id: string) {
  return useQuery({
    queryKey: qk.run(id),
    queryFn: ({ signal }) => http.get<SimulationRun>(E.runs.one(id), undefined, signal).then(normalizeRun),
    refetchInterval: (q) => (isRunActive(q.state.data?.status) ? config.runPollIntervalMs : false),
  });
}

export function useRunResult(id: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: qk.result(id ?? ''),
    queryFn: ({ signal }) => http.get<unknown>(E.runs.result(id!), undefined, signal),
    enabled: !!id && enabled,
    staleTime: Infinity, // результат завершённого запуска неизменен
  });
}

export interface CreateRunInput {
  model_id: string;
  scenario_id: string;
  parameter_set_id: string;
  control_set_id: string | null;
  mode: RunMode;
  master_seed?: number;
  iterations?: number;
}

export function useCreateRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: CreateRunInput; idempotencyKey: string }) =>
      http.post<{ run_id: string; status: RunStatus }>(E.runs.list, {
        scenario_version_id: body.scenario_id,
        parameter_set_version_id: body.parameter_set_id,
        control_set_id: body.control_set_id,
        master_seed: body.master_seed ?? 0,
        iterations: body.mode === 'monte_carlo' ? body.iterations : undefined,
      }, { idempotencyKey }).then((accepted) => ({ id: accepted.run_id, status: accepted.status } as SimulationRun)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  });
}

export function useCancelRun(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => http.post<SimulationRun>(E.runs.cancel(id)),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.run(id) });
      qc.invalidateQueries({ queryKey: ['runs'] });
    },
  });
}

// ---------- ML ----------
export function useMlCapabilities() {
  return useQuery({
    queryKey: qk.mlCaps,
    queryFn: ({ signal }) => http.get<MlCapabilities>(E.ml.capabilities, undefined, signal),
    staleTime: 5 * 60_000,
  });
}

export function useMlDatasets() {
  return useQuery({
    queryKey: qk.mlDatasets,
    queryFn: ({ signal }) => http.get<unknown>(E.ml.datasets, undefined, signal).then((b) => asList<MlDataset>(b)),
  });
}

export function useMlModels() {
  return useQuery({
    queryKey: qk.mlModels,
    queryFn: ({ signal }) => http.get<unknown>(E.ml.models, undefined, signal).then((b) => asList<MlModel>(b)),
    refetchInterval: (q) => (q.state.data?.items.some((m) => m.status === 'training') ? config.runPollIntervalMs * 2 : false),
  });
}

export interface CreateDatasetInput {
  name: string;
  max_runs?: number;
}

export function useCreateDataset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateDatasetInput) =>
      http.post<MlDataset>(E.ml.datasets, body, { idempotencyKey: newIdempotencyKey() }),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlDatasets }),
  });
}

export interface TrainInput {
  dataset_id: string;
  algorithm: string;
  name?: string;
}

export function useTrainModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TrainInput) => http.post<MlModel>(E.ml.train, {
      dataset_id: body.dataset_id,
      name: body.name || 'Local Risk Model',
      alpha: 1.0,
    }, { idempotencyKey: newIdempotencyKey() }),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }),
  });
}

export function usePublishMlModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => http.post<MlModel>(E.ml.publish(id)),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }),
  });
}

export function usePredict() {
  return useMutation({
    mutationFn: ({ modelId, runId }: { modelId: string; runId: string }) =>
      http.post<MlPrediction>(E.ml.predictions(modelId), { run_id: runId }),
  });
}
