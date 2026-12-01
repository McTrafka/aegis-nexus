// Запуск моделирования: единые правила совместимости входов и построение тела POST /simulation-runs.
//
// Правила повторяют проверки backend (routers/simulation.py, create_run), чтобы форма заранее
// показывала то, что сервер всё равно отклонит:
//  - сценарий опубликован и не в validation_status unvalidated/rejected, его модель опубликована;
//  - parameter set опубликован, относится к модели сценария, режим исполняемый
//    (deterministic | monte_carlo);
//  - набор мер (control set) опубликован и относится к модели сценария;
//  - deterministic: iterations не передаётся; monte_carlo: iterations ≤ лимита parameter set
//    и ≤ 5000 (RunCreate.iterations);
//  - master_seed — целое ≥ 0 (в UI — не больше Number.MAX_SAFE_INTEGER, чтобы число не теряло точность).
// Лимит нагрузки Monte Carlo (итерации × размер модели) сервер проверяет сам — 422
// simulation.workload_limit_exceeded показывается как ошибка запуска.
//
// Используется и Рабочей панелью (/workspace/simulations/new), и технической формой консоли.

import type { ControlSetRead, ModelRead, ParameterSetRead, RunCreate, RunRead, ScenarioVersionRead } from '../api/types';

/** RunCreate.iterations: 1…5000 (OpenAPI 0.22.0-working, backend RunCreate). */
export const RUN_ITERATIONS_MAX = 5000;
/** master_seed в UI: целое ≥ 0 без потери точности в JavaScript. */
export const SEED_MAX = Number.MAX_SAFE_INTEGER;
/** Режимы parameter set, которые backend исполняет. */
export const EXECUTABLE_MODES: readonly string[] = ['deterministic', 'monte_carlo'];
/** Значение seed по умолчанию в формах запуска (как в технической форме). */
export const DEFAULT_SEED = '9090';

const BAD_SCENARIO_VALIDATION = new Set(['unvalidated', 'rejected']);

export type RunKind = 'baseline' | 'treated';

/** Модель доступна для запуска только опубликованной. */
export const isPublishedModel = (m: Pick<ModelRead, 'status'>) => m.status === 'published';

/**
 * Сценарий можно запускать. `models` — известные модели; если модель сценария в списке есть, она
 * должна быть опубликована. Если списка моделей нет, проверяется только сам сценарий.
 */
export function isLaunchableScenario(s: ScenarioVersionRead, models?: ReadonlyArray<Pick<ModelRead, 'id' | 'status'>>): boolean {
  if (s.status !== 'published' || BAD_SCENARIO_VALIDATION.has(s.validation_status)) return false;
  if (!models) return true;
  const m = models.find((x) => x.id === s.model_id);
  return !!m && isPublishedModel(m);
}

export const isExecutableParameterSet = (p: Pick<ParameterSetRead, 'mode'>) => EXECUTABLE_MODES.includes(p.mode);

/** Parameter sets, совместимые со сценарием (та же модель, опубликован, исполняемый режим). */
export function parameterSetsFor(scenario: Pick<ScenarioVersionRead, 'model_id'> | undefined, all: readonly ParameterSetRead[]): ParameterSetRead[] {
  if (!scenario) return [];
  return all.filter((p) => p.status === 'published' && p.model_id === scenario.model_id && isExecutableParameterSet(p));
}

/** Наборы мер, совместимые со сценарием (та же модель, опубликован). */
export function controlSetsFor(scenario: Pick<ScenarioVersionRead, 'model_id'> | undefined, all: readonly ControlSetRead[]): ControlSetRead[] {
  if (!scenario) return [];
  return all.filter((c) => c.status === 'published' && c.model_id === scenario.model_id);
}

/** Сценарии, доступные к запуску на модели. */
export function scenariosFor(modelId: string | undefined, all: readonly ScenarioVersionRead[], models?: ReadonlyArray<Pick<ModelRead, 'id' | 'status'>>): ScenarioVersionRead[] {
  if (!modelId) return [];
  return all.filter((s) => s.model_id === modelId && isLaunchableScenario(s, models));
}

/** Причина, по которой модель нельзя выбрать (или null — можно). */
export function modelBlocker(m: ModelRead, scenarios: readonly ScenarioVersionRead[], models: readonly ModelRead[]): string | null {
  if (!isPublishedModel(m)) return 'Модель не опубликована — запуск возможен только на опубликованной модели.';
  if (!scenariosFor(m.id, scenarios, models).length) return 'Для модели нет опубликованных проверенных сценариев.';
  return null;
}

/** Верхняя граница итераций для parameter set (null — итерации не задаются: deterministic). */
export function iterationLimit(p: Pick<ParameterSetRead, 'mode' | 'monte_carlo_iterations'> | undefined): number | null {
  if (!p || p.mode !== 'monte_carlo') return null;
  const own = p.monte_carlo_iterations;
  return own && own > 0 ? Math.min(own, RUN_ITERATIONS_MAX) : RUN_ITERATIONS_MAX;
}

/** Ошибка seed или null. */
export function seedError(seed: string): string | null {
  const t = seed.trim();
  if (!/^\d+$/.test(t)) return 'Введите целое число от 0';
  const n = Number(t);
  if (!Number.isSafeInteger(n) || n > SEED_MAX) return `Не больше ${SEED_MAX}`;
  return null;
}

/** Ошибка числа итераций или null. Пустое значение — «как в parameter set». */
export function iterationsError(value: string, p: Pick<ParameterSetRead, 'mode' | 'monte_carlo_iterations'> | undefined): string | null {
  const t = value.trim();
  if (t === '') return null;
  if (!p) return null;
  if (p.mode !== 'monte_carlo') return 'Для детерминированного расчёта число итераций не задаётся';
  const limit = iterationLimit(p) ?? RUN_ITERATIONS_MAX;
  if (!/^\d+$/.test(t)) return `Целое число от 1 до ${limit}`;
  const n = Number(t);
  if (n < 1 || n > limit) return `Целое число от 1 до ${limit}${p.monte_carlo_iterations && p.monte_carlo_iterations < RUN_ITERATIONS_MAX ? ' (лимит опубликованного набора параметров)' : ''}`;
  return null;
}

export interface LaunchCatalog {
  models: readonly ModelRead[];
  scenarios: readonly ScenarioVersionRead[];
  parameterSets: readonly ParameterSetRead[];
  controlSets: readonly ControlSetRead[];
}

export interface LaunchDraft {
  modelId: string;
  scenarioVersionId: string;
  parameterSetId: string;
  kind: RunKind;
  controlSetId: string;
  seed: string;
  iterations: string;
}

export type LaunchField = 'model' | 'scenario' | 'parameterSet' | 'controlSet' | 'seed' | 'iterations';
export type LaunchIssues = Partial<Record<LaunchField, string>>;

export const emptyDraft = (): LaunchDraft => ({
  modelId: '',
  scenarioVersionId: '',
  parameterSetId: '',
  kind: 'baseline',
  controlSetId: '',
  seed: DEFAULT_SEED,
  iterations: '',
});

export interface ResolvedLaunch {
  model?: ModelRead;
  scenario?: ScenarioVersionRead;
  parameterSet?: ParameterSetRead;
  controlSet?: ControlSetRead;
}

export function resolveDraft(d: LaunchDraft, c: LaunchCatalog): ResolvedLaunch {
  return {
    model: c.models.find((m) => m.id === d.modelId),
    scenario: c.scenarios.find((s) => s.version_id === d.scenarioVersionId),
    parameterSet: c.parameterSets.find((p) => p.id === d.parameterSetId),
    controlSet: d.kind === 'treated' ? c.controlSets.find((x) => x.id === d.controlSetId) : undefined,
  };
}

/** Проверка всех шагов формы; пустой объект — можно отправлять. */
export function validateDraft(d: LaunchDraft, c: LaunchCatalog): LaunchIssues {
  const issues: LaunchIssues = {};
  const r = resolveDraft(d, c);
  if (!r.model) issues.model = 'Выберите модель инфраструктуры';
  else {
    const b = modelBlocker(r.model, c.scenarios, c.models);
    if (b) issues.model = b;
  }
  if (!r.scenario) issues.scenario = 'Выберите сценарий';
  else if (r.scenario.model_id !== d.modelId) issues.scenario = 'Сценарий относится к другой модели';
  else if (!isLaunchableScenario(r.scenario, c.models)) issues.scenario = 'Сценарий не опубликован или не прошёл проверку';
  if (!r.parameterSet) issues.parameterSet = 'Выберите набор параметров моделирования';
  else if (!r.scenario || !parameterSetsFor(r.scenario, c.parameterSets).some((p) => p.id === r.parameterSet!.id)) {
    issues.parameterSet = 'Набор параметров не опубликован, не исполняется или относится к другой модели';
  }
  if (d.kind === 'treated') {
    if (!d.controlSetId) issues.controlSet = 'Выберите опубликованный набор мер защиты';
    else if (!r.controlSet || !r.scenario || !controlSetsFor(r.scenario, c.controlSets).some((x) => x.id === r.controlSet!.id)) {
      issues.controlSet = 'Набор мер не опубликован или относится к другой модели';
    }
  }
  const se = seedError(d.seed);
  if (se) issues.seed = se;
  const ie = iterationsError(d.iterations, r.parameterSet);
  if (ie) issues.iterations = ie;
  return issues;
}

/**
 * Тело RunCreate — только поля контракта. iterations передаётся лишь для Monte Carlo и только если
 * пользователь его задал; control_set_id — только для запуска с мерами. Трасса каскада включена,
 * чтобы результат мог показать цепочку событий.
 */
export function buildRunCreate(d: LaunchDraft, c: LaunchCatalog): RunCreate | null {
  if (Object.keys(validateDraft(d, c)).length) return null;
  const r = resolveDraft(d, c);
  const body: RunCreate = {
    scenario_version_id: r.scenario!.version_id,
    parameter_set_version_id: r.parameterSet!.id,
    master_seed: Number(d.seed.trim()),
    include_trace: true,
  };
  if (d.kind === 'treated' && r.controlSet) body.control_set_id = r.controlSet.id;
  if (r.parameterSet!.mode === 'monte_carlo' && d.iterations.trim() !== '') body.iterations = Number(d.iterations.trim());
  return body;
}

/** Стабильный отпечаток тела — для повторного использования Idempotency-Key только при том же теле. */
export function bodyFingerprint(body: RunCreate): string {
  const keys = Object.keys(body).sort() as Array<keyof RunCreate>;
  return JSON.stringify(keys.map((k) => [k, body[k]]));
}

// ---------- предзаполнение (повтор запуска, сопоставимый запуск) ----------

/** Параметры адреса /workspace/simulations/new для повторного или сопоставимого запуска. */
export function draftParamsFromRun(run: RunRead, kind: RunKind): URLSearchParams {
  const p = new URLSearchParams({
    model: run.model_id,
    scenario: run.scenario_version_id,
    parameters: run.parameter_set_version_id,
    kind,
    seed: String(run.master_seed),
  });
  if (kind === 'treated' && run.control_set_id) p.set('controls', run.control_set_id);
  // Monte Carlo: число итераций — как у исходного запуска, иначе пара не будет сопоставимой
  if (run.mode === 'monte_carlo' && run.iteration_count !== null) p.set('iterations', String(run.iteration_count));
  return p;
}

/** Черновик из адреса; значения потом проверяются validateDraft по загруженным каталогам. */
export function draftFromParams(params: URLSearchParams): LaunchDraft {
  const d = emptyDraft();
  const kind = params.get('kind');
  return {
    modelId: params.get('model') ?? d.modelId,
    scenarioVersionId: params.get('scenario') ?? d.scenarioVersionId,
    parameterSetId: params.get('parameters') ?? d.parameterSetId,
    kind: kind === 'treated' ? 'treated' : 'baseline',
    controlSetId: params.get('controls') ?? d.controlSetId,
    seed: params.get('seed') ?? d.seed,
    iterations: params.get('iterations') ?? d.iterations,
  };
}

/** Есть ли в адресе предзаполнение. */
export const hasPrefill = (params: URLSearchParams) => ['model', 'scenario', 'parameters'].every((k) => params.has(k));

/**
 * Начальный черновик мастера: полное предзаполнение (повтор запуска) — из адреса; только модель
 * (переход с карты инфраструктуры) — выбранная модель, остальное по умолчанию; иначе пустой.
 */
export function initialDraft(params: URLSearchParams): LaunchDraft {
  if (hasPrefill(params)) return draftFromParams(params);
  const model = params.get('model');
  return model ? { ...emptyDraft(), modelId: model } : emptyDraft();
}

// ---------- ошибки создания запуска ----------

export interface LaunchErrorInfo {
  title: string;
  advice: string;
  /** Можно ли повторить тот же запрос (сеть, 5xx, 429). */
  retryable: boolean;
}

const CODE_ADVICE: Record<string, string> = {
  'simulation.input_not_found': 'Сценарий или набор параметров больше не найден. Обновите страницу и выберите заново.',
  'simulation.input_not_published': 'Модель, сценарий и набор параметров должны быть опубликованы и относиться к одной модели. Обновите данные и выберите заново.',
  'simulation.control_set_not_found': 'Набор мер защиты больше не найден. Выберите другой набор.',
  'simulation.control_set_not_published': 'Набор мер защиты должен быть опубликован для модели сценария.',
  'simulation.mode_not_executable': 'Режим выбранного набора параметров не исполняется сервером.',
  'simulation.iterations_not_applicable': 'Для детерминированного расчёта число итераций не задаётся.',
  'simulation.iteration_limit_exceeded': 'Число итераций больше лимита опубликованного набора параметров.',
  'simulation.workload_limit_exceeded': 'Расчёт слишком велик для модели: уменьшите число итераций.',
  'idempotency.conflict': 'Ключ повторной отправки уже использован для другого запроса. Отправьте запуск ещё раз.',
  'idempotency.key_required': 'Запрос отклонён без ключа повторной отправки. Отправьте запуск ещё раз.',
};

/** Понятное сообщение об ошибке POST /simulation-runs по HTTP-статусу и коду problem+json. */
export function launchErrorInfo(status: number, code?: string): LaunchErrorInfo {
  const advice = code ? CODE_ADVICE[code] : undefined;
  if (status === 0) return { title: 'Нет связи с сервером', advice: 'Проверьте подключение и отправьте запуск ещё раз — повтор с тем же ключом не создаст дубликат.', retryable: true };
  if (status === 401) return { title: 'Сессия завершилась', advice: 'Войдите снова — после входа вы вернётесь к этой странице.', retryable: false };
  if (status === 403) return { title: 'Недостаточно прав', advice: 'Запуск моделирования выполняют роли Администратор и Аналитик.', retryable: false };
  if (status === 404) return { title: 'Входные данные не найдены', advice: advice ?? 'Обновите данные и выберите модель, сценарий и параметры заново.', retryable: false };
  if (status === 409) return { title: 'Входные данные изменились', advice: advice ?? 'Обновите данные и проверьте выбор.', retryable: false };
  if (status === 422) return { title: 'Параметры запуска отклонены', advice: advice ?? 'Проверьте параметры запуска.', retryable: false };
  if (status === 428) return { title: 'Запрос не принят', advice: advice ?? 'Отправьте запуск ещё раз.', retryable: true };
  if (status === 429) return { title: 'Слишком много запросов', advice: 'Подождите и отправьте запуск ещё раз.', retryable: true };
  if (status >= 500) return { title: 'Ошибка сервера', advice: 'Запуск не создан. Повторите позже; повтор с тем же ключом не создаст дубликат.', retryable: true };
  return { title: 'Запуск не создан', advice: advice ?? 'Проверьте параметры и повторите.', retryable: false };
}
