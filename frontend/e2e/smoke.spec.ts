import { expect, test, type Page, type Route } from '@playwright/test';
import specJson from '../contract/openapi-v11.1.json';
import { validateRequest, validateValue, type OpenApiDoc } from '../src/api/openapiValidator';

// Smoke по чек-листу приёмки на production-сборке. API подменяется здесь (в сборку не попадает).
// Каждый запрос UI проверяется против OpenAPI v11.1, а каждая фикстура — против схемы ответа.

const spec = specJson as unknown as OpenApiDoc;
const T0 = '2026-11-04T08:00:00Z';
const ORG = '00000000-0000-4000-8000-000000000000';
const U = '00000000-0000-4000-8000-0000000000aa';
const M = '11111111-1111-4111-8111-111111111111';
const C1 = '22222222-2222-4222-8222-222222222221';
const C2 = '22222222-2222-4222-8222-222222222222';
const D1 = '33333333-3333-4333-8333-333333333331';
const B = '44444444-4444-4444-8444-444444444441';
const T = '44444444-4444-4444-8444-444444444442';
const NEW_RUN = '44444444-4444-4444-8444-444444444443';
const SV = '55555555-5555-4555-8555-555555555555';
const SID = '55555555-5555-4555-8555-555555555500';
const PV = '66666666-6666-4666-8666-666666666666';
const CS = '77777777-7777-4777-8777-777777777777';
const DS = '88888888-8888-4888-8888-888888888888';
const ML = '99999999-9999-4999-8999-999999999999';

/** Фикстура, проверенная по схеме ответа из OpenAPI. */
function fx<T>(schema: string, value: T): T {
  const errors = validateValue(spec, { $ref: `#/components/schemas/${schema}` }, value);
  if (errors.length) throw new Error(`Фикстура ${schema} не соответствует контракту: ${errors.join('; ')}`);
  return value;
}

const user = fx('UserSummary', { id: U, username: 'admin', roles: ['Admin'] });
const model = fx('aegis_nexus__routers__infrastructure__ModelRead', {
  id: M, organization_id: ORG, version_no: 3, status: 'published', name: 'Core Banking', description: null, checksum: 'sha256:' + 'a'.repeat(64),
  created_by: U, created_at: T0, updated_at: T0, published_at: T0, archived_at: null,
});
const comp = (id: string, key: string, name: string) =>
  fx('ComponentRead', { id, model_id: M, external_key: key, name, component_type: 'database', criticality: 'critical', capacity: null, created_at: T0, updated_at: T0 });
const dependency = fx('DependencyRead', { id: D1, model_id: M, provider_id: C1, dependent_id: C2, dependency_type: 'hard', weight: '0.8', propagation_probability: '0.5', delay_steps: 1, created_at: T0, updated_at: T0 });
const scenario = fx('ScenarioVersionRead', { scenario_id: SID, version_id: SV, organization_id: ORG, model_id: M, name: 'Ransomware core', description: null, version_no: 2, status: 'published', validation_status: 'valid', checksum: 'c1', created_at: T0, published_at: T0 });
const pset = fx('ParameterSetRead', { id: PV, organization_id: ORG, model_id: M, name: 'MC 200', version_no: 1, mode: 'monte_carlo', max_steps: 10, step_duration_minutes: '60', monte_carlo_iterations: 200, parameters: {}, checksum: 'p1', status: 'published', created_at: T0, published_at: T0 });
const cset = fx('ControlSetRead', { id: CS, organization_id: ORG, model_id: M, name: 'EDR + backups', version_no: 1, status: 'published', checksum: 'k1', effect_count: 3, created_at: T0, published_at: T0 });
const run = (id: string, control: string | null) =>
  fx('RunRead', {
    id, model_id: M, scenario_version_id: SV, parameter_set_version_id: PV, mode: 'monte_carlo', control_set_id: control, status: 'completed', phase: 'finished',
    progress_percent: 100, current_step: 10, iterations_completed: 200, iteration_count: 200, simulator_version: '1.0', impact_method_version: '1.0',
    master_seed: 9090, validation_status: 'valid', error: null, created_at: T0, updated_at: T0, started_at: T0, finished_at: T0,
  });
const result = (impact: number) => ({
  impact_score: impact,
  quantiles: { p50: impact - 5, p90: impact + 10, p95: impact + 15 },
  confidence_interval: { level: 0.95, lower: impact - 1, upper: impact + 1 },
  components: [{ id: C1, name: 'Core DB', state: 'failed', risk_contribution: impact / 100 }],
  business_services: [{ id: 'pay', name: 'Payments', availability: 0.99, impact: impact / 2 }],
  samples: Array.from({ length: 200 }, (_, i) => impact - 20 + (i % 40)),
  trace_event_count: 321,
  warnings: ['synthetic warning'],
  checksum: 'sha256:' + 'f'.repeat(64),
  synthetic: true,
});
const page = <T,>(schema: string, items: T[]) => fx(schema, { items, total: items.length, limit: 200, offset: 0 });
const dataset = fx('DatasetRead', { id: DS, name: 'Synthetic Dataset', version_no: 1, feature_schema_version: 'fs-1', row_count: 400, checksum: 'd1', validation_status: 'valid', created_at: T0 });
const mlModel = (status: 'draft' | 'published') =>
  fx('aegis_nexus__routers__ml__ModelRead', { id: ML, dataset_id: DS, name: 'Local Risk Model', version_no: 1, status, algorithm: 'ridge-regression-local-1.0', feature_schema_version: 'fs-1', metrics: { mae: 1.2, rmse: 1.8, r2: 0.91 }, checksum: 'm1', created_at: T0 });

const json = (route: Route, body: unknown, status = 200, headers: Record<string, string> = {}) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body), headers });

async function mockApi(page_: Page, opts: { loggedIn?: boolean } = {}) {
  let loggedIn = !!opts.loggedIn;
  let mlStatus: 'draft' | 'published' = 'draft';
  const violations: string[] = [];
  const seen: string[] = [];

  await page_.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const m = req.method();
    const p = url.pathname.replace('/api/v1', '');
    const raw = req.postData();
    const body = raw && (req.headers()['content-type'] ?? '').includes('json') ? JSON.parse(raw) : undefined;
    const check = validateRequest(spec, { method: m, url: url.pathname + url.search, headers: new Headers(req.headers()), body });
    violations.push(...check.errors.map((e) => `${m} ${url.pathname}: ${e}`));
    if (check.match) seen.push(`${check.match.method} ${check.match.template}`);
    if (m !== 'GET' && p !== '/auth/login' && req.headers()['x-csrf-token'] !== 'csrf-1') violations.push(`${m} ${p}: нет X-CSRF-Token`);

    if (p === '/auth/me') return loggedIn ? json(route, user) : json(route, { status: 401, title: 'Unauthorized' }, 401);
    if (p === '/auth/login') {
      if (body.password !== 'secret') return json(route, { status: 401, title: 'Unauthorized', code: 'auth.invalid' }, 401);
      loggedIn = true;
      await page_.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-1', url: url.origin }]);
      return route.fulfill({ status: 204 });
    }
    if (p === '/auth/logout') { loggedIn = false; return route.fulfill({ status: 204 }); }
    if (p === '/health/ready') return json(route, fx('ReadyResponse', { status: 'ready', database: 'ok' }));
    if (p === '/version') return json(route, fx('VersionResponse', { name: 'aegis', version: '0.11.1-working', document_status: 'working', environment: 'test', checked_at: T0 }));
    if (p === '/models') return json(route, page('aegis_nexus__routers__infrastructure__ModelPage', [model]));
    if (p === `/models/${M}`) return json(route, model, 200, { ETag: '"m-v3"' });
    if (p === `/models/${M}/archive`) return json(route, { status: 409, title: 'Conflict', code: 'model.etag_mismatch', detail: 'Model was modified', correlation_id: 'corr-409' }, 409);
    if (p === `/models/${M}/components`) return json(route, page('ComponentPage', [comp(C1, 'core-db', 'Core DB'), comp(C2, 'core-app', 'Core App')]));
    if (p === `/models/${M}/dependencies`) return json(route, page('DependencyPage', [dependency]));
    if (p === '/scenarios') return json(route, page('ScenarioVersionPage', [scenario]));
    if (p === '/parameter-sets') return json(route, page('ParameterSetPage', [pset]));
    if (p === '/control-sets') return json(route, page('ControlSetPage', [cset]));
    if (p === '/simulation-runs' && m === 'POST') return json(route, fx('RunAccepted', { run_id: NEW_RUN, status: 'queued', status_url: `/api/v1/simulation-runs/${NEW_RUN}`, result_url: `/api/v1/simulation-runs/${NEW_RUN}/result`, correlation_id: 'c-run' }), 202);
    if (p === '/simulation-runs') return json(route, page('RunPage', [run(B, null), run(T, CS)]));
    if (p === `/simulation-runs/${NEW_RUN}`) return json(route, { ...run(NEW_RUN, CS), status: 'running', progress_percent: 40, phase: 'simulating' });
    if (p === `/simulation-runs/${B}`) return json(route, run(B, null));
    if (p === `/simulation-runs/${T}`) return json(route, run(T, CS));
    if (p === `/simulation-runs/${B}/result`) return json(route, result(80));
    if (p === `/simulation-runs/${T}/result`) return json(route, result(60));
    if (p.endsWith('/cascade-trace')) return json(route, { events: [{ step: 0, type: 'initial_failure' }, { step: 1, type: 'propagation' }] });
    if (p === `/simulation-runs/${B}/export`) return route.fulfill({ status: 200, contentType: 'text/csv', body: 'a,b\r\n1,2\r\n', headers: { 'Content-Disposition': `attachment; filename="run-${B}.csv"` } });
    if (p === '/simulation-comparisons') return json(route, { baseline_impact_score: 80, treated_impact_score: 60, absolute_reduction: 20, relative_reduction_percent: 25, paired: true });
    if (p === '/simulation-comparisons/export') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}', headers: { 'Content-Disposition': 'attachment; filename="comparison.json"' } });
    if (p === '/ml-capabilities') return json(route, { algorithm: 'ridge-regression-local-1.0', synthetic_only: true, local_execution: true });
    if (p === '/ml/datasets' && m === 'POST') return json(route, dataset, 201);
    if (p === '/ml/datasets') return json(route, fx('DatasetPage', { items: [dataset], total: 1 }));
    if (p === '/ml/models/train') return json(route, mlModel('draft'), 201);
    if (p === `/ml/models/${ML}/publish`) { mlStatus = 'published'; return json(route, mlModel('published')); }
    if (p === '/ml/models') return json(route, fx('aegis_nexus__routers__ml__ModelPage', { items: [mlModel(mlStatus)], total: 1 }));
    if (p === `/ml/models/${ML}/predictions`) {
      return json(route, fx('PredictionRead', { id: '12121212-1212-4212-8212-121212121212', model_id: ML, run_id: body.run_id, predicted_impact_score: 71.3, risk_band: 'high', validation_status: 'valid', feature_checksum: 'f1', prediction_checksum: 'p1', created_at: T0 }), 201);
    }
    return json(route, { status: 404, title: 'Not Found' }, 404);
  });
  return { violations, seen };
}

test('чек-лист приёмки: от входа до выхода', async ({ page: pg }) => {
  const { violations, seen } = await mockApi(pg);

  // login
  await pg.goto('/runs');
  await expect(pg).toHaveURL(/\/login\?next=/);
  await pg.getByLabel('Логин').fill('admin');
  await pg.getByLabel('Пароль').fill('wrong');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect(pg.getByText('Неверный логин или пароль')).toBeVisible();
  await pg.getByLabel('Пароль').fill('secret');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect(pg.getByRole('heading', { name: 'Запуски симуляции' })).toBeVisible();

  // health
  await pg.getByRole('link', { name: 'Обзор' }).click();
  await expect(pg.getByText('API: ready')).toBeVisible();

  // модели и их состав
  await pg.goto(`/models/${M}`);
  await expect(pg.getByRole('heading', { name: 'Core Banking' })).toBeVisible();
  await expect(pg.getByRole('cell', { name: 'core-db' })).toBeVisible();
  await pg.getByRole('tab', { name: /Зависимости/ }).click();
  await expect(pg.getByRole('cell', { name: 'hard' })).toBeVisible();

  // справочники
  await pg.goto('/scenarios');
  await expect(pg.getByRole('cell', { name: 'Ransomware core' })).toBeVisible();
  await pg.goto('/parameters');
  await expect(pg.getByRole('cell', { name: 'MC 200' })).toBeVisible();
  await pg.goto('/controls');
  await expect(pg.getByRole('cell', { name: 'EDR + backups' })).toBeVisible();

  // создание запуска (treated)
  await pg.goto('/runs/new');
  await pg.getByLabel('Версия сценария (published)').selectOption(SV);
  await pg.getByLabel(/Parameter set/).selectOption(PV);
  await pg.getByLabel('Защитные контроли').selectOption(CS);
  await pg.getByLabel(/Итерации/).fill('200');
  await pg.getByRole('button', { name: 'Запустить' }).click();
  await expect(pg).toHaveURL(new RegExp(`/runs/${NEW_RUN}`));
  await expect(pg.getByText('phase: simulating')).toBeVisible();

  // результат + экспорт через backend
  await pg.goto(`/runs/${B}`);
  await expect(pg.getByText('Impact score').first()).toBeVisible();
  const dl = pg.waitForEvent('download');
  await pg.getByRole('button', { name: 'Экспорт CSV' }).click();
  expect((await dl).suggestedFilename()).toBe(`run-${B}.csv`);

  // baseline/treated
  await pg.goto(`/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByText('Относительное снижение')).toBeVisible();
  await expect(pg.getByText('25,0 %').first()).toBeVisible();
  await expect(pg.getByText(/Paired-сравнение/)).toBeVisible();
  const dl2 = pg.waitForEvent('download');
  await pg.getByRole('button', { name: 'Экспорт JSON' }).click();
  expect((await dl2).suggestedFilename()).toBe('comparison.json');

  // ML: dataset → training → publish → inference
  await pg.goto('/ml');
  await expect(pg.getByText('NOT FOR PRODUCTION DECISIONS').first()).toBeVisible();
  await expect(pg.getByText('ridge-regression-local-1.0').first()).toBeVisible();
  await pg.getByRole('button', { name: 'Создать датасет' }).click();
  await pg.getByLabel(/Максимум запусков/).fill('100');
  await pg.getByRole('dialog').getByRole('button', { name: 'Создать датасет' }).click();
  await expect(pg.getByText(/Датасет создан/)).toBeVisible();
  await pg.getByRole('button', { name: 'Обучить модель' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Обучить локально' }).click();
  await expect(pg.getByText('Модель обучена')).toBeVisible();
  await pg.getByRole('button', { name: 'Publish' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Publish' }).click();
  await expect(pg.getByText('Модель опубликована')).toBeVisible();
  await pg.getByLabel('Опубликованная ML-модель').selectOption(ML);
  await pg.getByLabel(/Simulation run/).selectOption(B);
  await pg.getByRole('button', { name: 'Получить prediction' }).click();
  await expect(pg.getByText(/high · Высокий/)).toBeVisible();

  // logout
  await pg.getByRole('button', { name: 'Выйти' }).click();
  await expect(pg).toHaveURL(/\/login/);

  expect(violations).toEqual([]);
  for (const op of [
    'POST /api/v1/simulation-runs', 'POST /api/v1/ml/datasets', 'POST /api/v1/ml/models/train', 'POST /api/v1/ml/models/{model_id}/publish',
    'POST /api/v1/ml/models/{model_id}/predictions', 'POST /api/v1/simulation-comparisons', 'GET /api/v1/health/ready',
    'GET /api/v1/models/{model_id}/components', 'GET /api/v1/models/{model_id}/dependencies', 'POST /api/v1/auth/logout',
  ]) {
    expect(seen).toContain(op);
  }
});

test('409 показывает detail и correlation id', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/models/${M}`);
  await pg.getByRole('button', { name: 'Archive' }).click();
  await pg.getByRole('dialog').getByRole('button', { name: 'Archive' }).click();
  await expect(pg.getByText('Model was modified')).toBeVisible();
  await pg.getByText('Технические сведения').click();
  await expect(pg.getByText('correlation_id: corr-409')).toBeVisible();
});
