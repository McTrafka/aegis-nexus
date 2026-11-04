import { expect, test, type Page, type Route } from '@playwright/test';

// Минимальный smoke: вход → dashboard → запуск → результат → сравнение → ML → выход,
// плюс проверка CSRF-заголовка и обработки 401/409.
// Ответы API подменяются здесь; production-сборка mock-данных не содержит.

const USER = { id: 'u-1', username: 'analyst', roles: ['Admin'] };
const B = 'aaaaaaaa-0000-4000-8000-000000000001';
const T = 'bbbbbbbb-0000-4000-8000-000000000002';
const runBase = { model_id: 'm-1', scenario_id: 's-1', parameter_set_id: 'p-1', mode: 'monte_carlo', master_seed: 42, iterations: 1000, status: 'completed', created_at: '2026-11-01T10:00:00Z' };
const result = (id: string, impact: number, cs: string | null) => ({
  run_id: id,
  impact_score: impact,
  quantiles: { p50: impact - 5, p90: impact + 10, p95: impact + 15 },
  confidence_interval: { level: 0.95, lower: impact - 1, upper: impact + 1 },
  components: [{ id: 'db', name: 'Core DB', state: 'failed', risk_contribution: impact / 100 }],
  business_services: [{ id: 'pay', name: 'Payments', availability: 0.99, impact: impact / 2 }],
  samples: Array.from({ length: 200 }, (_, i) => impact - 20 + (i % 40)),
  trace_event_count: 321,
  warnings: ['synthetic warning'],
  provenance: { model_id: 'm-1', scenario_id: 's-1', parameter_set_id: 'p-1', master_seed: 42, iterations: 1000, control_set_id: cs },
  checksum: 'sha256:' + 'f'.repeat(64),
  synthetic: true,
});

const json = (route: Route, body: unknown, status = 200, headers: Record<string, string> = {}) =>
  route.fulfill({ status, contentType: status >= 400 ? 'application/problem+json' : 'application/json', body: JSON.stringify(body), headers });

async function mockApi(page: Page, opts: { loggedIn?: boolean } = {}) {
  let loggedIn = !!opts.loggedIn;
  const csrfSeen: string[] = [];

  await page.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const p = url.pathname.replace('/api/v1', '');
    const m = req.method();
    if (m !== 'GET') csrfSeen.push(req.headers()['x-csrf-token'] ?? '');

    if (p === '/auth/me') return loggedIn ? json(route, USER) : json(route, { status: 401, title: 'Unauthorized' }, 401);
    if (p === '/auth/login') {
      const body = req.postDataJSON() as { password: string };
      if (body.password !== 'secret') return json(route, { status: 401, title: 'Unauthorized', code: 'auth.invalid' }, 401);
      loggedIn = true;
      // Эмуляция cookie, которую backend выставляет при входе
      await page.context().addCookies([{ name: 'aegis_csrf', value: 'csrf-token-1', url: new URL(req.url()).origin }]);
      return route.fulfill({ status: 204 });
    }
    if (p === '/auth/logout') {
      loggedIn = false;
      return route.fulfill({ status: 204 });
    }
    if (p === '/health') return json(route, { status: 'ok', version: '1.0.0' });
    if (p === '/infrastructure-models') return json(route, { items: [{ id: 'm-1', name: 'Core Banking', status: 'published', version: 3, published_at: '2026-10-30T09:00:00Z' }], total: 1 });
    if (p === '/infrastructure-models/m-1/archive') return json(route, { status: 409, title: 'Conflict', code: 'model.etag_mismatch', detail: 'Model was modified', correlation_id: 'corr-409' }, 409);
    if (p === '/infrastructure-models/m-1') return json(route, { id: 'm-1', name: 'Core Banking', status: 'published', version: 3, components: [{ id: 'db', name: 'Core DB' }], dependencies: [] }, 200, { ETag: '"v3"' });
    if (p === '/simulation-runs') return json(route, { items: [{ id: B, ...runBase, control_set_id: null, impact_score: 80 }, { id: T, ...runBase, control_set_id: 'cs-1', impact_score: 60 }], total: 2 });
    if (p === `/simulation-runs/${B}`) return json(route, { id: B, ...runBase, control_set_id: null });
    if (p === `/simulation-runs/${B}/result`) return json(route, result(B, 80, null));
    if (p === `/simulation-runs/${T}/result`) return json(route, result(T, 60, 'cs-1'));
    if (p === '/ml-capabilities') return json(route, { enabled: true, synthetic_only: true, local_execution: true, algorithms: ['ridge'], feature_schema_version: 'fs-1' });
    if (p === '/ml/datasets') return json(route, { items: [{ id: 'd-1', name: 'ds', row_count: 2000, feature_schema_version: 'fs-1', checksum: 'abc' }] });
    if (p === '/ml/models') return json(route, { items: [{ id: 'ml-1', name: 'ridge-1', algorithm: 'ridge', status: 'published', metrics: { mae: 1.2, rmse: 1.8, r2: 0.91 } }] });
    if (p === '/ml/models/ml-1/predictions') return json(route, { predicted_impact_score: 71.3, risk_band: 'high' });
    return json(route, { status: 404, title: 'Not Found' }, 404);
  });
  return { csrfSeen };
}

test('вход, dashboard, результат, сравнение, ML, выход', async ({ page }) => {
  const { csrfSeen } = await mockApi(page);

  await page.goto('/runs');
  await expect(page).toHaveURL(/\/login\?next=/);

  // неверный пароль → понятное сообщение
  await page.getByLabel('Логин').fill('analyst');
  await page.getByLabel('Пароль').fill('wrong');
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page.getByText('Неверный логин или пароль')).toBeVisible();

  await page.getByLabel('Пароль').fill('secret');
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(page.getByRole('heading', { name: 'Запуски симуляции' })).toBeVisible();

  await page.getByRole('link', { name: 'Обзор' }).click();
  await expect(page.getByText('Инфраструктурные модели').first()).toBeVisible();
  await expect(page.getByText('API: ok')).toBeVisible();

  // Результат
  await page.goto(`/runs/${B}`);
  await expect(page.getByText('Impact score').first()).toBeVisible();
  await expect(page.getByText('p95').first()).toBeVisible();
  const dl = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Экспорт CSV' }).click();
  expect((await dl).suggestedFilename()).toMatch(/\.csv$/);

  // Сравнение
  await page.goto(`/compare?baseline=${B}&treated=${T}`);
  await expect(page.getByText('Относительное снижение')).toBeVisible();
  await expect(page.getByText('25,0 %').first()).toBeVisible();
  await expect(page.getByText('Paired-сравнение')).toBeVisible();

  // ML
  await page.goto('/ml');
  await expect(page.getByText('NOT FOR PRODUCTION DECISIONS').first()).toBeVisible();
  await page.getByLabel('Опубликованная ML-модель').selectOption('ml-1');
  await page.getByLabel('Simulation run').selectOption(B);
  await page.getByRole('button', { name: 'Получить prediction' }).click();
  await expect(page.getByText(/high · Высокий/)).toBeVisible();

  // CSRF-заголовок передаётся в изменяющих запросах после входа
  expect(csrfSeen.filter(Boolean)).toContain('csrf-token-1');

  await page.getByRole('button', { name: 'Выйти' }).click();
  await expect(page).toHaveURL(/\/login/);
});

test('409 показывает detail и correlation id', async ({ page }) => {
  await mockApi(page, { loggedIn: true });
  await page.goto('/models/m-1');
  await page.getByRole('button', { name: 'Archive' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Archive' }).click();
  await expect(page.getByText('Model was modified')).toBeVisible();
  await page.getByText('Технические сведения').click();
  await expect(page.getByText('correlation_id: corr-409')).toBeVisible();
});
