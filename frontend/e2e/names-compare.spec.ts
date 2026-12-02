import { expect, test, type Page } from '@playwright/test';
import { B, M, mockApi, T } from './mockApi';

// Проверка стенда 0.10.0: названия вместо UUID в сравнении и карточке запуска консоли, заголовок
// вкладки рабочей панели, фокус в реестре датасетов, перевод служебных значений (issue #104).

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const SVC = (n: number) => `5a5a5a5a-5a5a-45a5-85a5-5a5a5a5a5a${String(n).padStart(2, '0')}`;

/** Результат, в котором сервисы названы только UUID — как отдаёт движок без каталога. */
async function uuidOnlyResults(pg: Page) {
  const result = (impact: number) => ({
    impact_score: impact,
    quantiles: { p50: impact - 5, p90: impact + 10, p95: impact + 15 },
    components: [{ id: M, name: M, state: 'operational', risk_contribution: 0.4 }],
    business_services: [1, 2, 3].map((n) => ({ id: SVC(n), name: SVC(n), availability: 0.9 + n / 100, impact: n / 10 })),
    assumptions: ['synthetic deterministic execution', 'propagation threshold=0.5', 'brand new engine text'],
    synthetic: true,
    publication_status: 'not_approved',
  });
  for (const [id, impact] of [[B, 80], [T, 60]] as const) {
    await pg.route((u) => u.pathname === `/api/v1/simulation-runs/${id}/result`, (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(result(impact)) }),
    );
  }
}

const bodyText = (pg: Page) => pg.evaluate<string>('document.body.innerText');

test('сравнение: в видимом тексте нет полных UUID, технические значения свёрнуты', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await uuidOnlyResults(pg);
  await pg.goto(`/console/simulation/compare?baseline=${B}&treated=${T}`);
  await expect(pg.getByText('Относительное снижение')).toBeVisible();
  await expect(pg.getByRole('heading', { name: 'Вклад компонентов: без мер и с мерами защиты' })).toBeVisible();
  await expect(pg.getByText(/baseline vs treated|RunRead/)).toHaveCount(0);
  await expect(pg.getByText('Бизнес-сервис 5a5a5a5a…').first()).toBeVisible();
  const details = pg.locator('details', { hasText: 'Технические значения' }).or(pg.locator('section', { hasText: 'Технические значения' }).locator('details'));
  await expect(details.first()).not.toHaveAttribute('open', '');
  expect(await bodyText(pg)).not.toMatch(UUID);
});

test('карточка запуска консоли: ось сервисов без UUID, служебные значения и допущения переведены', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await uuidOnlyResults(pg);
  await pg.goto(`/console/simulation/runs/${B}`);
  await expect(pg.getByText('Допущения')).toBeVisible();
  await expect(pg.getByText('Пошаговый расчёт на синтетических данных.')).toBeVisible();
  await expect(pg.getByText('Порог распространения отказа по зависимостям: 0,5.')).toBeVisible();
  await expect(pg.getByText('brand new engine text')).toBeVisible();
  await expect(pg.getByText('(исходный текст)')).toBeVisible();
  const text = await bodyText(pg);
  expect(text).not.toMatch(UUID);
  expect(text).not.toMatch(/not_approved|synthetic_only|\boperational\b/);
  expect(text).not.toMatch(/этап: terminal/);
});

test('рабочая панель: заголовок вкладки содержит запуск', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto(`/workspace/simulations/${B}`);
  await expect(pg).toHaveTitle(`Запуск ${B.slice(0, 8)} · Рабочая панель · AEGIS NEXUS`);
});

test('датасеты: фокус на заголовке карточки и возврат на кнопку строки', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.goto('/console/risks/datasets');
  const row = pg.locator('button[data-asset-id]').first();
  await expect(row).toBeVisible();
  await row.focus();
  await pg.keyboard.press('Enter');
  await expect(pg).toHaveURL(/asset=/);
  const heading = pg.locator('h2.card__title', { hasText: 'Карантин' });
  await expect(heading).toBeFocused();
  await pg.getByRole('link', { name: 'Все датасеты' }).click();
  await expect(pg.locator('button[data-asset-id]').first()).toBeFocused();
});
