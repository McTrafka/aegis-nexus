// TanStack Query поверх типизированного клиента (src/api/client.ts).

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { config } from '../config';
import { api, type ExportFormat } from './client';
import type {
  ComparisonCreate,
  ControlSetCreate,
  ProtectiveControlCreate,
  ComponentCreate,
  ComponentUpdate,
  DatasetCreate,
  DependencyCreate,
  DependencyUpdate,
  ModelCreate,
  ModelUpdate,
  ModelVersionCreate,
  ParameterSetCreate,
  ScenarioCreate,
  PublicationDecision,
  RunCreate,
  RunRead,
  TrainCreate,
} from './types';

/** Максимальный limit для коллекций по контракту (limit ≤ 200). */
export const PAGE_MAX = 200;

export const qk = {
  ready: ['system', 'ready'] as const,
  version: ['system', 'version'] as const,
  models: (offset: number) => ['models', { offset }] as const,
  model: (id: string) => ['model', id] as const,
  components: (id: string) => ['model', id, 'components'] as const,
  dependencies: (id: string) => ['model', id, 'dependencies'] as const,
  scenarios: ['scenarios'] as const,
  parameterSets: ['parameter-sets'] as const,
  controlSets: ['control-sets'] as const,
  runs: (offset: number) => ['runs', { offset }] as const,
  run: (id: string) => ['run', id] as const,
  result: (id: string) => ['run', id, 'result'] as const,
  cascade: (id: string) => ['run', id, 'cascade'] as const,
  comparison: (b: string, t: string) => ['comparison', b, t] as const,
  mlCaps: ['ml', 'capabilities'] as const,
  mlDatasets: ['ml', 'datasets'] as const,
  mlModels: ['ml', 'models'] as const,
  risks: ['risks'] as const,
  riskDashboard: ['risks', 'dashboard'] as const,
};

const ACTIVE = new Set(['queued', 'running', 'cancel_requested']);
export const isRunActive = (s?: string | null) => !!s && ACTIVE.has(s);

// ---------- system ----------
/** Единственный источник статуса API — /api/v1/health/ready. */
export function useReady() {
  return useQuery({
    queryKey: qk.ready,
    queryFn: ({ signal }) => api.system.ready(signal),
    refetchInterval: 30_000,
    retry: 0,
  });
}

export function useVersion() {
  return useQuery({ queryKey: qk.version, queryFn: ({ signal }) => api.system.version(signal), staleTime: 10 * 60_000, retry: 0 });
}

// ---------- models ----------
export function useModels(offset = 0) {
  return useQuery({
    queryKey: qk.models(offset),
    queryFn: ({ signal }) => api.models.list({ limit: PAGE_MAX, offset }, signal),
  });
}

export function useModel(id: string) {
  return useQuery({ queryKey: qk.model(id), queryFn: ({ signal }) => api.models.get(id, signal), enabled: !!id });
}

export function useComponents(modelId: string) {
  return useQuery({ queryKey: qk.components(modelId), queryFn: ({ signal }) => api.components.list(modelId, { limit: PAGE_MAX }, signal), enabled: !!modelId });
}

export function useDependencies(modelId: string) {
  return useQuery({ queryKey: qk.dependencies(modelId), queryFn: ({ signal }) => api.dependencies.list(modelId, { limit: PAGE_MAX }, signal), enabled: !!modelId });
}

function useInvalidateModel(id: string) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ['model', id] });
    qc.invalidateQueries({ queryKey: ['models'] });
  };
}

export function useCreateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ModelCreate) => api.models.create(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['models'] }),
  });
}

export function useUpdateModel(id: string) {
  const inv = useInvalidateModel(id);
  return useMutation({
    mutationFn: ({ body, etag }: { body: ModelUpdate; etag: string | null }) => api.models.update(id, body, etag),
    onSuccess: inv,
  });
}

export type ModelAction = 'submit' | 'publish' | 'archive' | 'version';

export function useModelAction(id: string) {
  const inv = useInvalidateModel(id);
  return useMutation({
    mutationFn: ({ action, etag, version }: { action: ModelAction; etag: string | null; version?: ModelVersionCreate }) => {
      switch (action) {
        case 'submit':
          return api.models.submit(id, etag);
        case 'publish':
          return api.models.publish(id, etag);
        case 'archive':
          return api.models.archive(id, etag);
        case 'version':
          return api.models.createVersion(id, version ?? {}, etag);
      }
    },
    onSuccess: inv,
  });
}

export function useValidateModel(id: string) {
  return useMutation({ mutationFn: () => api.models.validate(id) });
}

// Состав модели. If-Match = ETag модели (optimistic lock draft-модели) — см. README «Открытые вопросы».
export function useComponentMutations(modelId: string) {
  const inv = useInvalidateModel(modelId);
  return {
    create: useMutation({ mutationFn: ({ body, etag }: { body: ComponentCreate; etag: string | null }) => api.components.create(modelId, body, etag), onSuccess: inv }),
    update: useMutation({
      mutationFn: ({ id, body, etag }: { id: string; body: ComponentUpdate; etag: string | null }) => api.components.update(modelId, id, body, etag),
      onSuccess: inv,
    }),
    remove: useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.components.remove(modelId, id, etag), onSuccess: inv }),
  };
}

export function useDependencyMutations(modelId: string) {
  const inv = useInvalidateModel(modelId);
  return {
    create: useMutation({ mutationFn: ({ body, etag }: { body: DependencyCreate; etag: string | null }) => api.dependencies.create(modelId, body, etag), onSuccess: inv }),
    update: useMutation({
      mutationFn: ({ id, body, etag }: { id: string; body: DependencyUpdate; etag: string | null }) => api.dependencies.update(modelId, id, body, etag),
      onSuccess: inv,
    }),
    remove: useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.dependencies.remove(modelId, id, etag), onSuccess: inv }),
  };
}

// ---------- catalogs ----------
export const useScenarios = () =>
  useQuery({ queryKey: qk.scenarios, queryFn: ({ signal }) => api.scenarios.list({ limit: PAGE_MAX }, signal) });
export const useParameterSets = () =>
  useQuery({ queryKey: qk.parameterSets, queryFn: ({ signal }) => api.parameterSets.list({ limit: PAGE_MAX }, signal) });
export const useControlSets = () =>
  useQuery({ queryKey: qk.controlSets, queryFn: ({ signal }) => api.controlSets.list({ limit: PAGE_MAX }, signal) });

// ---------- runs ----------
export function useRuns(offset = 0) {
  return useQuery({
    queryKey: qk.runs(offset),
    queryFn: ({ signal }) => api.runs.list({ limit: PAGE_MAX, offset }, signal),
    refetchInterval: (q) => (q.state.data?.items.some((r: RunRead) => isRunActive(r.status)) ? config.runPollIntervalMs * 2 : false),
  });
}

export function useRun(id: string) {
  return useQuery({
    queryKey: qk.run(id),
    queryFn: ({ signal }) => api.runs.get(id, signal),
    enabled: !!id,
    refetchInterval: (q) => (isRunActive(q.state.data?.status) ? config.runPollIntervalMs : false),
  });
}

export function useRunResult(id: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: qk.result(id ?? ''),
    queryFn: ({ signal }) => api.runs.result(id!, signal),
    enabled: !!id && enabled,
    staleTime: 60_000,
  });
}

export function useCascadeTrace(id: string, enabled: boolean) {
  return useQuery({
    queryKey: qk.cascade(id),
    queryFn: ({ signal }) => api.runs.cascadeTrace(id, signal),
    enabled,
    staleTime: Infinity,
    retry: 0,
  });
}

export function useCreateRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: RunCreate; idempotencyKey: string }) => api.runs.create(body, idempotencyKey),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  });
}

export function useCancelRun(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.runs.cancel(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.run(id) });
      qc.invalidateQueries({ queryKey: ['runs'] });
    },
  });
}

export function useApproveRun(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PublicationDecision) => api.runs.approve(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['run', id] }),
  });
}

export function useExportRun(id: string) {
  return useMutation({ mutationFn: (format: ExportFormat) => api.runs.export(id, format) });
}

// ---------- comparison ----------
export function useComparison(baselineId: string, treatedId: string) {
  return useQuery({
    queryKey: qk.comparison(baselineId, treatedId),
    queryFn: () => api.comparisons.create({ baseline_run_id: baselineId, treated_run_id: treatedId }),
    enabled: !!baselineId && !!treatedId && baselineId !== treatedId,
    retry: 0,
    staleTime: 60_000,
  });
}

export function useExportComparison(body: ComparisonCreate) {
  return useMutation({ mutationFn: (format: ExportFormat) => api.comparisons.export(body, format) });
}

// ---------- ML ----------
export const useMlCapabilities = () =>
  useQuery({ queryKey: qk.mlCaps, queryFn: ({ signal }) => api.ml.capabilities(signal), staleTime: 5 * 60_000 });

export const useMlDatasets = () => useQuery({ queryKey: qk.mlDatasets, queryFn: ({ signal }) => api.ml.datasets(PAGE_MAX, signal) });

export const useMlModels = () => useQuery({ queryKey: qk.mlModels, queryFn: ({ signal }) => api.ml.models(PAGE_MAX, signal) });

// ---------- risks and response ----------
export const useRisks = () => useQuery({
  queryKey: qk.risks,
  queryFn: ({ signal }) => api.risks.list({ limit: PAGE_MAX }, signal),
});

export const useRiskDashboard = () => useQuery({
  queryKey: qk.riskDashboard,
  queryFn: ({ signal }) => api.risks.dashboard(signal),
});

export function useCreateDataset() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (body: DatasetCreate) => api.ml.createDataset(body), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlDatasets }) });
}

export function useTrainModel() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (body: TrainCreate) => api.ml.train(body), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }) });
}

export function usePublishMlModel() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (id: string) => api.ml.publish(id), onSuccess: () => qc.invalidateQueries({ queryKey: qk.mlModels }) });
}

export function usePredict() {
  return useMutation({ mutationFn: ({ modelId, runId }: { modelId: string; runId: string }) => api.ml.predict(modelId, { run_id: runId }) });
}

// ---------- imports ----------
export function useImportPreview(id: string) {
  return useQuery({
    queryKey: ['import', id] as const,
    queryFn: ({ signal }) => api.imports.preview(id, signal),
    enabled: !!id,
    retry: 0,
  });
}

export function useImportUpload() {
  return useMutation({ mutationFn: (files: File[]) => api.imports.upload(files) });
}

export function useImportValidate(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.imports.validate(id), onSuccess: () => qc.invalidateQueries({ queryKey: ['import', id] }) });
}

export function useImportCommit(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.imports.commit(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['import', id] });
      qc.invalidateQueries({ queryKey: ['models'] });
    },
  });
}

// ---------- scenario / parameter set editors ----------
export function useCreateScenario() {
  return useMutation({ mutationFn: (body: ScenarioCreate) => api.scenarios.create(body) });
}
export function usePublishScenario() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ scenarioId, versionId, etag }: { scenarioId: string; versionId: string; etag: string | null }) => api.scenarios.publish(scenarioId, versionId, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.scenarios }),
  });
}
export function useCreateParameterSet() {
  return useMutation({ mutationFn: (body: ParameterSetCreate) => api.parameterSets.create(body) });
}
export function usePublishParameterSet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.parameterSets.publish(id, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.parameterSets }),
  });
}

// ---------- protective controls / control sets ----------
export function useProtectiveControl(id: string) {
  return useQuery({ queryKey: ['protective-control', id] as const, queryFn: ({ signal }) => api.protectiveControls.get(id, signal), enabled: !!id, retry: 0 });
}
export function useControlSet(id: string) {
  return useQuery({ queryKey: ['control-set', id] as const, queryFn: ({ signal }) => api.controlSets.get(id, signal), enabled: !!id, retry: 0 });
}
export function useCreateProtectiveControl() {
  return useMutation({ mutationFn: (body: ProtectiveControlCreate) => api.protectiveControls.create(body) });
}
export function usePublishProtectiveControl() {
  return useMutation({ mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.protectiveControls.publish(id, etag) });
}
export function useCreateControlSet() {
  return useMutation({ mutationFn: (body: ControlSetCreate) => api.controlSets.create(body) });
}
export function usePublishControlSet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, etag }: { id: string; etag: string | null }) => api.controlSets.publish(id, etag),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.controlSets }),
  });
}

// ---------- system status ----------
export const useLive = () => useQuery({ queryKey: ['system', 'live'] as const, queryFn: ({ signal }) => api.system.live(signal), refetchInterval: 30_000, retry: 0 });
export const useApiContract = () => useQuery({ queryKey: ['system', 'contract'] as const, queryFn: ({ signal }) => api.system.apiContract(signal), staleTime: 10 * 60_000, retry: 0 });
export const useSimulationCapabilities = () =>
  useQuery({ queryKey: ['system', 'simulation-capabilities'] as const, queryFn: ({ signal }) => api.system.simulationCapabilities(signal), staleTime: 10 * 60_000, retry: 0 });
