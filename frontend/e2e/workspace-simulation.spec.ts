import { expect, test, type Page } from '@playwright/test';
import { B, CS, M, mockApi, NEW_RUN, PV, SV, T, type MockOptions } from './mockApi';

// Рабочая панель: «Новый запуск моделирования → понятный результат».
// Полный путь выбор → подтверждение → создание → выполнение → результат, ошибки запуска,
// роли, прямые адреса, переход в консоль без потери сессии, адаптивность. Скриншоты —
// test-results/ux-screens/ws-*.png (артефакт CI ux-screens).

const DIR = 'test-results/ux-screens';
const wizardTitle = (pg: Page) => pg.locator('.wizard .card__title');
const choice = (pg: Page, name: RegExp | string) => pg.locator('.wizard').getByRole('button', { name });
const next = (pg: Page) => pg.getByRole('button', { name: /^Далее/ });
const count = (seen: string[], op: string) => seen.filter((s) => s === op).length;
const overflow = async (pg: Page) => Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));

async function start(pg: Page, opts: MockOptions = {}) {
  const mock = await mockApi(pg, { loggedIn: true, ...opts });
  await pg.goto('/workspace');
  await pg.getByRole('link', { name: /Новый запуск/ }).first().click();
  await expect(pg).toHaveURL(/\/workspace\/simulations\/new$/);
  await expect(pg.getByRole('heading', { level: 1, name: 'Новый запуск моделирования' })).toBeVisible();
  return mock;
}

async function fillToConfirm(pg: Page, kind: 'baseline' | 'treated') {
  await expect(wizardTitle(pg)).toHaveText('Шаг 1 из 5. Модель инфраструктуры');
  // неопубликованная модель недоступна и объясняет почему
  await expect(choice(pg, /^Филиальная сеть · v1/)).toBeDisabled();
  await expect(choice(pg, /^Филиальная сеть · v1/)).toContainText('не опубликована');
  await choice(pg, /^Core Banking · v3/).click();
  await next(pg).click();
  await expect(wizardTitle(pg)).toHaveText('Шаг 2 из 5. Сценарий атаки');
  await choice(pg, /^Фишинг и компрометация · v2/).click();
  await next(pg).click();
  await expect(wizardTitle(pg)).toHaveText('Шаг 3 из 5. Параметры расчёта');
  // единственный совместимый набор выбран; seed и повторы объяснены
  await expect(choice(pg, /^MC 200 · v1/)).toHaveAttribute('aria-pressed', 'true');
  await expect(pg.getByText(/Одинаковый seed при тех же входах даёт тот же результат/)).toBeVisible();
  await expect(pg.getByText(/От 1 до 200; пусто — как в наборе параметров/)).toBeVisible();
  await pg.getByLabel('Число повторов (iterations)').fill('500');
  await next(pg).click();
  await expect(pg.getByText('Целое число от 1 до 200 (лимит опубликованного набора параметров)')).toBeVisible();
  await expect(wizardTitle(pg)).toHaveText('Шаг 3 из 5. Параметры расчёта');
  await pg.getByLabel('Число повторов (iterations)').fill('');
  await next(pg).click();
  await expect(wizardTitle(pg)).toHaveText('Шаг 4 из 5. Меры защиты');
  await expect(pg.getByText(/без мер.*\(baseline — исходный уровень\)/)).toBeVisible();
  if (kind === 'treated') {
    await pg.getByTestId('kind-treated').click();
    await expect(choice(pg, /^EDR \+ резервирование · v1/)).toHaveAttribute('aria-pressed', 'true');
  }
  await next(pg).click();
  await expect(wizardTitle(pg)).toHaveText('Шаг 5 из 5. Проверка и запуск');
}

test('полный путь: выбор → подтверждение → создание → выполнение → результат', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { violations, runBodies, seen } = await start(pg);
  await expect(pg.getByText(/Реальные атаки не выполняются/).first()).toBeVisible();
  await pg.screenshot({ path: `${DIR}/ws-new-run-start-1440.png`, fullPage: true });
  await fillToConfirm(pg, 'treated');

  const summary = pg.locator('.wizard .kv');
  await expect(summary).toContainText('Core Banking · v3');
  await expect(summary).toContainText('Фишинг и компрометация · v2');
  await expect(summary).toContainText('С мерами (treated): EDR + резервирование · v1');
  await expect(summary).toContainText('9090');
  await pg.getByText('Что будет отправлено на сервер').click();
  await pg.screenshot({ path: `${DIR}/ws-new-run-confirm-1440.png`, fullPage: true });

  await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/simulations/${NEW_RUN}$`));
  expect(runBodies).toEqual([{ scenario_version_id: SV, parameter_set_version_id: PV, master_seed: 9090, include_trace: true, control_set_id: CS }]);

  // выполнение: состояние и прогресс из RunRead
  const stage = pg.locator('.run-stage');
  await expect(stage).toHaveAttribute('data-stage', 'running');
  await expect(stage).toContainText('Выполняется');
  await expect(pg.getByRole('progressbar', { name: 'Прогресс расчёта' })).toBeVisible();
  await expect(pg.getByText('80 из 200')).toBeVisible();
  await pg.screenshot({ path: `${DIR}/ws-run-running-1440.png`, fullPage: true });

  // завершение без перезагрузки страницы
  await expect(stage).toHaveAttribute('data-stage', 'completed', { timeout: 20_000 });
  await expect(pg.getByRole('heading', { level: 1, name: 'Результат моделирования' })).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Краткий вывод' })).toBeVisible();
  await expect(pg.locator('.summary-list')).toContainText('показатель последствий 70');
  await expect(pg.locator('.summary-list')).toContainText('Применялся набор мер защиты «EDR + резервирование · v1»');
  await expect(pg.locator('.summary-list')).toContainText('только сравнение');
  await expect(pg.getByText('Показатель последствий (impact score)')).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Затронутые активы' })).toBeVisible();
  await expect(pg.locator('.affected-list').first().getByText('Межсетевой экран', { exact: true })).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Цепочка распространения атаки' })).toBeVisible();
  await expect(pg.locator('#main')).toContainText('не реальный инцидент');
  // сравнение — только сопоставимая пара, подтверждённая данными (baseline B: те же входы, seed и повторы)
  const cmp = pg.getByRole('link', { name: /Сравнить без мер и с мерами/ });
  await expect(cmp).toHaveAttribute('href', `/console/simulation/compare?baseline=${B}&treated=${NEW_RUN}`);
  await expect(cmp).toContainText('Открыть в консоли');
  await pg.screenshot({ path: `${DIR}/ws-run-result-1440.png`, fullPage: true });

  // технические детали в консоли — та же сессия, без повторного входа
  const meBefore = count(seen, 'GET /api/v1/auth/me');
  await pg.getByRole('link', { name: /Технические детали/ }).click();
  await expect(pg).toHaveURL(new RegExp(`/console/simulation/runs/${NEW_RUN}$`));
  await expect(pg.locator('.shell[data-contour="console"]')).toBeVisible();
  await expect(pg.getByLabel('Пользователь a.kim')).toBeVisible();
  expect(count(seen, 'GET /api/v1/auth/me')).toBe(meBefore);
  // и обратно: кэш запроса сохраняется (запуск уже загружен)
  await pg.goBack();
  await expect(pg.getByRole('heading', { level: 1, name: 'Результат моделирования' })).toBeVisible();
  expect(violations).toEqual([]);
});

test('ошибка создания запуска (409): понятное сообщение, обновление данных, повтор', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { violations, runBodies } = await start(pg, {
    launchError: { status: 409, code: 'simulation.input_not_published', detail: 'Model, scenario and parameter set must be published and compatible' },
  });
  await fillToConfirm(pg, 'baseline');
  await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
  await expect(pg.locator('.launch-error')).toContainText('Входные данные изменились');
  await expect(pg.locator('.launch-error')).toContainText('должны быть опубликованы и относиться к одной модели');
  await expect(pg).toHaveURL(/\/workspace\/simulations\/new$/);
  await expect(pg.getByRole('button', { name: 'Обновить данные' })).toBeVisible();
  await pg.screenshot({ path: `${DIR}/ws-new-run-error-1440.png`, fullPage: true });
  expect(runBodies).toHaveLength(1);
  expect(violations).toEqual([]);
});

for (const [status, code, text] of [
  [422, 'simulation.workload_limit_exceeded', 'уменьшите число итераций'],
  [503, 'service.not_ready', 'Ошибка сервера'],
  [403, 'auth.forbidden', 'Недостаточно прав'],
] as const) {
  test(`ошибка создания запуска ${status}: сообщение без перехода`, async ({ page: pg }) => {
    await start(pg, { launchError: { status, code, detail: 'rejected' } });
    await fillToConfirm(pg, 'baseline');
    await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
    await expect(pg.locator('.launch-error')).toContainText(text);
    await expect(pg).toHaveURL(/\/workspace\/simulations\/new$/);
  });
}

test('запуск завершился ошибкой: состояние «Ошибка» и текст из RunRead', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await start(pg, { newRun: 'fail' });
  await fillToConfirm(pg, 'baseline');
  await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
  const stage = pg.locator('.run-stage');
  await expect(stage).toHaveAttribute('data-stage', 'failed', { timeout: 20_000 });
  await expect(stage).toContainText('Ошибка');
  await expect(pg.getByText(/Расчёт прерван: превышено время выполнения/)).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Краткий вывод' })).toHaveCount(0);
  await expect(pg.getByRole('link', { name: 'Повторить запуск' })).toBeVisible();
  await pg.screenshot({ path: `${DIR}/ws-run-failed-1440.png`, fullPage: true });
});

test('ошибка источника каталога: названа и повторяется', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  let fail = true;
  await pg.route((u) => u.pathname === '/api/v1/control-sets', (r) =>
    fail ? r.fulfill({ status: 500, contentType: 'application/problem+json', body: JSON.stringify({ status: 500, title: 'Internal error', correlation_id: 'c-500' }) }) : r.fallback(),
  );
  await pg.goto('/workspace/simulations/new');
  // 5xx повторяется клиентом дважды, затем ошибка показывается с названием источника
  await expect(pg.getByText('Не удалось загрузить: наборы мер защиты.')).toBeVisible({ timeout: 15_000 });
  await expect(pg.getByRole('button', { name: /^Далее/ })).toHaveCount(0);
  fail = false;
  await pg.locator('.source-error').getByRole('button', { name: 'Повторить' }).click();
  await expect(pg.getByText('Не удалось загрузить: наборы мер защиты.')).toHaveCount(0);
  await expect(choice(pg, /^Core Banking · v3/)).toBeEnabled();
});

test('прямые адреса и обновление страницы; повтор и сопоставимый запуск', async ({ page: pg }) => {
  const { violations } = await mockApi(pg, { loggedIn: true });
  await pg.goto(`/workspace/simulations/${B}`);
  await expect(pg.getByRole('heading', { level: 1, name: 'Результат моделирования' })).toBeVisible();
  await pg.reload();
  await expect(pg.getByRole('heading', { level: 1, name: 'Результат моделирования' })).toBeVisible();
  await expect(pg.locator('.summary-list')).toContainText('Меры защиты не применялись');
  // B — baseline, T — сопоставимый treated: сравнение доступно
  await expect(pg.getByRole('link', { name: /Сравнить без мер и с мерами/ })).toHaveAttribute('href', `/console/simulation/compare?baseline=${B}&treated=${T}`);

  const pair = pg.getByRole('link', { name: 'Сопоставимый запуск с мерами защиты' });
  const href = await pair.getAttribute('href');
  const q = new URL(href!, 'http://x').searchParams;
  expect(Object.fromEntries(q)).toEqual({ model: M, scenario: SV, parameters: PV, kind: 'treated', seed: '9090', iterations: '200' });
  await pair.click();
  // набор мер выбирает пользователь — мастер открывается на шаге «Меры защиты»
  await expect(wizardTitle(pg)).toHaveText('Шаг 4 из 5. Меры защиты');
  await expect(pg.getByTestId('kind-treated')).toHaveAttribute('aria-pressed', 'true');

  // прямой адрес с полным предзаполнением — сразу проверка
  await pg.goto(`/workspace/simulations/new?model=${M}&scenario=${SV}&parameters=${PV}&kind=baseline&seed=7`);
  await expect(wizardTitle(pg)).toHaveText('Шаг 5 из 5. Проверка и запуск');
  await pg.reload();
  await expect(wizardTitle(pg)).toHaveText('Шаг 5 из 5. Проверка и запуск');

  // несуществующий запуск
  await pg.goto('/workspace/simulations/00000000-0000-4000-8000-000000000999');
  await expect(pg.getByText('Запуск не найден')).toBeVisible();
  expect(violations.filter((v) => !v.includes('000000000999'))).toEqual([]);
});

test('техническая консоль и старые адреса не изменились', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/simulation');
  await expect(pg.getByRole('heading', { level: 1, name: 'Стимуляция кибератак' })).toBeVisible();
  await pg.goto('/runs/new');
  await expect(pg).toHaveURL(/\/console\/simulation$/);
  await pg.goto(`/runs/${B}`);
  await expect(pg).toHaveURL(new RegExp(`/console/simulation/runs/${B}$`));
  await expect(pg.getByText('Impact score').first()).toBeVisible();
});

test.describe('роли', () => {
  test('аналитик: запускает и видит сравнение', async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1440, height: 900 });
    const { seen } = await mockApi(pg, { loggedIn: true, as: 'analyst-only' });
    await pg.goto('/workspace');
    await expect(pg.getByRole('navigation', { name: 'Разделы рабочей панели' }).getByRole('link', { name: /^Новый запуск/ })).toBeVisible();
    await pg.goto('/workspace/simulations/new');
    await expect(wizardTitle(pg)).toHaveText('Шаг 1 из 5. Модель инфраструктуры');
    await pg.screenshot({ path: `${DIR}/ws-role-analyst-new-run-1440.png`, fullPage: true });
    await pg.goto(`/workspace/simulations/${B}`);
    await expect(pg.getByRole('link', { name: /Сравнить без мер и с мерами/ })).toBeVisible();
    await expect(pg.getByRole('link', { name: 'Повторить запуск' })).toBeVisible();
    expect(seen).toContain('GET /api/v1/simulation-runs/{run_id}/result');
  });

  test('наблюдатель: видит результат, но не запускает и не сравнивает', async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1440, height: 900 });
    const { seen, runBodies } = await mockApi(pg, { loggedIn: true, as: 'viewer-only' });
    await pg.goto('/workspace');
    await expect(pg.getByRole('navigation', { name: 'Разделы рабочей панели' }).getByRole('link', { name: /^Новый запуск/ })).toHaveCount(0);
    await expect(pg.locator('#main').getByRole('link', { name: /Новый запуск/ })).toHaveCount(0);
    await pg.goto('/workspace/simulations/new');
    await expect(pg.getByText(/нет права запускать моделирование. Запуск выполняют: Администратор, Аналитик рисков/)).toBeVisible();
    await pg.screenshot({ path: `${DIR}/ws-role-viewer-new-run-1440.png`, fullPage: true });
    await pg.goto(`/workspace/simulations/${B}`);
    await expect(pg.getByRole('heading', { name: 'Краткий вывод' })).toBeVisible();
    await expect(pg.getByRole('link', { name: 'Повторить запуск' })).toHaveCount(0);
    await expect(pg.getByRole('link', { name: /Сопоставимый запуск/ })).toHaveCount(0);
    await expect(pg.getByRole('link', { name: /Сравнить без мер и с мерами/ })).toHaveCount(0);
    await expect(pg.getByRole('link', { name: /Технические детали/ })).toBeVisible();
    await pg.screenshot({ path: `${DIR}/ws-role-viewer-result-1440.png`, fullPage: true });
    expect(runBodies).toEqual([]);
    expect(seen).not.toContain('POST /api/v1/simulation-runs');
  });

  test('роль моделирования: без доступа к запускам и без запрещённых запросов', async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1440, height: 900 });
    const { seen } = await mockApi(pg, { loggedIn: true, as: 'modeler-only' });
    await pg.goto('/workspace/simulations/new');
    await expect(pg.getByText(/нет права запускать моделирование/)).toBeVisible();
    await pg.goto(`/workspace/simulations/${B}`);
    await expect(pg.getByText(/нет права просматривать запуски моделирования/)).toBeVisible();
    await pg.screenshot({ path: `${DIR}/ws-role-modeler-run-1440.png`, fullPage: true });
    await pg.waitForLoadState('networkidle');
    for (const op of ['GET /api/v1/simulation-runs/{run_id}', 'GET /api/v1/scenarios', 'GET /api/v1/parameter-sets', 'GET /api/v1/control-sets']) {
      expect(seen, op).not.toContain(op);
    }
  });
});

for (const vp of [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 1024, height: 768 },
  { width: 390, height: 844 },
]) {
  test(`без горизонтальной прокрутки на ${vp.width}×${vp.height}: мастер и результат`, async ({ page: pg }) => {
    await pg.setViewportSize(vp);
    await mockApi(pg, { loggedIn: true, newRun: 'running' });
    await pg.goto('/workspace/simulations/new');
    await expect(choice(pg, /^Core Banking · v3/)).toBeVisible();
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
    if (vp.width === 390) await pg.screenshot({ path: `${DIR}/ws-new-run-start-390.png`, fullPage: true });

    await pg.goto(`/workspace/simulations/new?model=${M}&scenario=${SV}&parameters=${PV}&kind=treated&controls=${CS}&seed=9090`);
    await expect(wizardTitle(pg)).toHaveText('Шаг 5 из 5. Проверка и запуск');
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
    if (vp.width === 390) await pg.screenshot({ path: `${DIR}/ws-new-run-confirm-390.png`, fullPage: true });

    await pg.getByRole('button', { name: 'Запустить моделирование' }).click();
    await expect(pg.locator('.run-stage')).toHaveAttribute('data-stage', 'running');
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
    if (vp.width === 390) await pg.screenshot({ path: `${DIR}/ws-run-running-390.png`, fullPage: true });

    await pg.goto(`/workspace/simulations/${T}`);
    await expect(pg.getByRole('heading', { name: 'Краткий вывод' })).toBeVisible();
    await pg.waitForLoadState('networkidle');
    expect(await overflow(pg)).toBeLessThanOrEqual(0);
    if (vp.width === 390) await pg.screenshot({ path: `${DIR}/ws-run-result-390.png`, fullPage: true });
  });
}
