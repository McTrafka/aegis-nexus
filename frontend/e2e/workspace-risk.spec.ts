import { expect, test, type Page, type Route } from '@playwright/test';
import { B, M2, mockApi, RISK, UNKNOWN_ASSET, type MockOptions } from './mockApi';

// Рабочая панель, Stage 3: список рисков и read-only карточка риска для владельца.
// Обзор → карточка, оценки до/после и история, меры (просроченная, открытая, завершённая, отменённая),
// названия активов вместо UUID, честные fallback, роли, независимые ошибки источников, отсутствие
// изменяющих запросов, адаптивность. Скриншоты — test-results/ux-screens/risk-*.png (артефакт CI ux-screens).

const DIR = 'test-results/ux-screens';
const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const overflow = async (pg: Page) => Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
/** Видимый текст основной области: содержимое свёрнутых «Технических деталей» в него не входит. */
const visibleMain = async (pg: Page) => String(await pg.evaluate("document.querySelector('#main').innerText"));
const card = (pg: Page, title: string) => pg.locator('section.card', { has: pg.getByRole('heading', { level: 2, name: title, exact: true }) });

/** Открыть страницу и записывать все запросы к API (метод + путь). */
async function open(pg: Page, url: string, opts: MockOptions = {}) {
  const mock = await mockApi(pg, { loggedIn: true, ...opts });
  const requests: string[] = [];
  pg.on('request', (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith('/api/')) requests.push(`${r.method()} ${u.pathname}`);
  });
  await pg.goto(url);
  return { ...mock, requests, mutating: () => requests.filter((r) => MUTATING.has(r.split(' ')[0])) };
}

const fail = (status: number) => (r: Route) =>
  r.fulfill({ status, contentType: 'application/problem+json', body: JSON.stringify({ status, title: status === 403 ? 'Permission denied' : 'Service Unavailable', code: status === 403 ? 'auth.forbidden' : 'service.unavailable', correlation_id: `corr-${status}` }) });

test('1. Обзор → риск из «Требует внимания» → карточка риска', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { violations, mutating } = await open(pg, '/workspace');
  const row = pg.locator('section.card', { hasText: 'Требует внимания' }).locator('.attention__row').first();
  await expect(row).toContainText('RSK-001 · Остановка платежей при шифровании ERP');
  await row.click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/risks/${RISK.critical}$`));
  await expect(pg.getByRole('heading', { level: 1, name: 'RSK-001 · Остановка платежей при шифровании ERP' })).toBeVisible();
  await expect(pg.getByRole('navigation', { name: 'Расположение' }).getByRole('listitem')).toHaveText(['Рабочая панель', 'Риски']);
  await expect(pg.getByText(/Шифрование ERP и связанных баз данных/)).toBeVisible();
  const brief = card(pg, 'Кратко');
  await expect(brief).toContainText('Доступность');
  await expect(brief).toContainText('Оценён');
  await expect(pg.getByTestId('risk-owner')).toHaveText('Вы');
  await expect(pg.getByTestId('risk-next')).toContainText('Назначить меры реагирования: уровень риска критический.');
  // назад — к списку рисков
  await pg.getByRole('link', { name: 'Ко всем рискам' }).first().click();
  await expect(pg).toHaveURL(/\/workspace\/risks$/);
  expect(mutating()).toEqual([]);
  expect(violations).toEqual([]);
});

test('2. оценка до и после мер и история оценок', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { violations } = await open(pg, `/workspace/risks/${RISK.high}`);
  await expect(pg.getByRole('heading', { level: 1, name: 'RSK-002 · Компрометация учётных записей AD' })).toBeVisible();
  const before = pg.getByTestId('score-before');
  const after = pg.getByTestId('score-after');
  await expect(before).toContainText('16');
  await expect(before).toContainText('Высокий');
  await expect(before).toContainText('Вероятность 4 × влияние 4 = 16');
  await expect(after).toContainText('12');
  await expect(after).toContainText('Вероятность 3 × влияние 4 = 12');
  await expect(pg.getByTestId('risk-trend')).toHaveText('После мер оценка снизилась: 16 → 12');
  await expect(pg.getByText(/Балл риска = вероятность × влияние/)).toBeVisible();
  const history = pg.getByRole('list', { name: 'История оценок' }).getByRole('listitem');
  await expect(history).toHaveCount(2);
  await expect(history.first()).toContainText('Основание: Переоценка после частичного внедрения MFA');
  await expect(history.nth(1)).toContainText('Основание: Первичная оценка до внедрения MFA');
  // владелец — без UUID и без придуманного имени
  await expect(pg.getByTestId('risk-owner')).toHaveText('Назначен другой пользователь');
  const text = await visibleMain(pg);
  expect(text).not.toContain('00000000-0000-4000-8000-0000000000bb');
  expect(text).not.toContain('risk-5x5-1.0');
  expect(text).not.toMatch(/\b(cyber|treatment_planned|mitigate|in_progress)\b/);
  // служебные поля — в свёрнутых «Технических деталях»
  await pg.getByText('Технические детали').click();
  await expect(pg.getByTestId('tech-details')).toContainText('method_version risk-5x5-1.0');
  await expect(pg.getByTestId('tech-details')).toContainText('00000000-0000-4000-8000-0000000000bb');
  expect(violations).toEqual([]);
});

test('3. риск без оценки', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await open(pg, `/workspace/risks/${RISK.unassessed}`);
  await expect(pg.getByTestId('score-before')).toContainText('Риск пока не оценён');
  await expect(pg.getByTestId('score-after')).toContainText('Риск пока не оценён');
  await expect(pg.getByTestId('risk-trend')).toHaveText('Риск пока не оценён');
  await expect(card(pg, 'Оценка риска')).toContainText('Оценок пока нет.');
  await expect(pg.getByTestId('risk-next')).toContainText('Оценить риск: вероятность и влияние по шкале 1–5.');
  await expect(pg.getByTestId('actions-summary')).toHaveText('Меры реагирования ещё не назначены');
  await expect(pg.getByTestId('assets-headline')).toHaveText('Связанные активы не указаны');
  await expect(pg.getByTestId('risk-owner')).toHaveText('Владелец не назначен');
  await expect(pg.getByTestId('risk-source')).toContainText('источник не указан');
  await pg.screenshot({ path: `${DIR}/risk-card-unassessed-1440.png`, fullPage: true });
});

test('4. риск без остаточной оценки', async ({ page: pg }) => {
  await open(pg, `/workspace/risks/${RISK.critical}`);
  await expect(pg.getByTestId('score-before')).toContainText('20');
  await expect(pg.getByTestId('score-before')).toContainText('Критический');
  await expect(pg.getByTestId('score-before')).toContainText('Вероятность 4 × влияние 5 = 20');
  await expect(pg.getByTestId('score-after')).toContainText('После мер ещё не оценено');
  await expect(pg.getByText('После мер ещё не оценено')).toHaveCount(1);
  await expect(pg.getByTestId('risk-trend')).toHaveCount(0);
});

test('5. меры: просроченная, открытая, завершённая и отменённая', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await open(pg, `/workspace/risks/${RISK.high}`);
  const items = pg.getByTestId('action-item');
  await expect(items).toHaveCount(4);
  await expect(items.nth(0)).toHaveAttribute('data-group', 'overdue');
  await expect(items.nth(0)).toContainText('Отключить устаревшие протоколы NTLMv1');
  await expect(items.nth(0)).toContainText('Просрочена');
  await expect(items.nth(0)).toContainText('Запланирована');
  await expect(items.nth(0)).toContainText('15.01.2020');
  await expect(items.nth(1)).toHaveAttribute('data-group', 'open');
  await expect(items.nth(1)).toContainText('Выполняется');
  await expect(items.nth(1)).toContainText('Снизить');
  await expect(items.nth(1)).toContainText('Вы');
  await expect(items.nth(2)).toHaveAttribute('data-group', 'completed');
  await expect(items.nth(2)).toContainText('Передать');
  await expect(items.nth(2)).toContainText('Доказательство');
  await expect(items.nth(2)).toContainText('Договор № КС-2026/14 от 28.09.2026');
  await expect(items.nth(3)).toHaveAttribute('data-group', 'cancelled');
  await expect(items.nth(3)).toContainText('Отменена');
  await expect(items.nth(3)).toContainText('Избежать');
  // просрочена только открытая мера; завершённая со старым сроком — нет
  await expect(items.nth(2)).not.toContainText('Просрочена');
  await expect(pg.getByTestId('actions-summary')).toHaveText('Просрочена 1 мера: срок выполнения прошёл, а мера не завершена.');
  await expect(pg.getByTestId('risk-next')).toContainText('Завершить просроченные меры');
  await pg.screenshot({ path: `${DIR}/risk-card-overdue-1440.png`, fullPage: true });

  // завершённая мера без evidence не называется подтверждённой
  await pg.goto(`/workspace/risks/${RISK.lowered}`);
  const done = pg.getByTestId('action-item').filter({ hasText: 'Настроить копирование в отдельный контур' });
  await expect(done).toContainText('Доказательство выполнения не приложено');
  await expect(done).not.toContainText('подтвержден');
  await expect(pg.getByTestId('risk-trend')).toHaveText('После мер оценка снизилась: 9 → 4');
});

test('6–7. названия активов вместо UUID и честный fallback для неизвестного ID', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { requests } = await open(pg, `/workspace/risks/${RISK.critical}`);
  const assets = card(pg, 'Затронутые активы');
  await expect(pg.getByTestId('assets-headline')).toHaveText('Риск связан с 2 активами');
  await expect(assets.getByRole('list', { name: 'Затронутые активы' }).getByRole('listitem')).toHaveCount(1);
  await expect(assets).toContainText('ERP');
  await expect(assets).toContainText('критичность: критический');
  await expect(pg.getByTestId('assets-unknown')).toContainText('Название одного актива недоступно');
  expect(await visibleMain(pg)).not.toContain(UNKNOWN_ASSET);
  await pg.getByText('Технические детали').click();
  await expect(pg.getByTestId('tech-details')).toContainText(UNKNOWN_ASSET);
  expect(requests.some((r) => r.endsWith('/components'))).toBe(true);
  await expect(pg.getByTestId('risk-model')).toContainText('Core Banking · v3');
});

test('8. нет доступа к составу модели — запрос компонентов не выполняется', async ({ page: pg }) => {
  const { requests, violations } = await open(pg, `/workspace/risks/${RISK.lowered}`, { as: 'analyst-only' });
  await expect(pg.getByTestId('assets-headline')).toHaveText('Риск связан с 2 активами. Названия недоступны вашей роли');
  await expect(pg.getByTestId('risk-model')).toContainText('Филиальная сеть · v1');
  await pg.waitForLoadState('networkidle');
  expect(requests).toContain(`GET /api/v1/models/${M2}`);
  expect(requests).not.toContain(`GET /api/v1/models/${M2}/components`);
  expect(violations).toEqual([]);

  // наблюдатель не может читать модель на проверке: сервер отвечает 403, состав не запрашивается
  const page2 = await pg.context().newPage();
  const v = await open(page2, `/workspace/risks/${RISK.lowered}`, { as: 'viewer-only' });
  await expect(page2.getByTestId('assets-headline')).toHaveText('Риск связан с 2 активами. Названия недоступны вашей роли');
  await expect(page2.getByTestId('risk-model')).toContainText('название недоступно вашей роли');
  await page2.waitForLoadState('networkidle');
  expect(v.requests).not.toContain(`GET /api/v1/models/${M2}/components`);
  // остальная карточка работает
  await expect(page2.getByTestId('risk-trend')).toHaveText('После мер оценка снизилась: 9 → 4');
});

test('9. ошибка истории оценок: остальные блоки работают, «Повторить» восстанавливает', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await mockApi(pg, { loggedIn: true });
  let broken = true;
  await pg.route((u) => u.pathname === `/api/v1/risks/${RISK.high}/assessments`, (r) => (broken ? fail(503)(r) : r.fallback()));
  await pg.goto(`/workspace/risks/${RISK.high}`);
  const assess = card(pg, 'Оценка риска');
  // запрос повторяется дважды с паузой (src/main.tsx) — ждём окончательной ошибки
  await expect(assess).toContainText('Не удалось загрузить: история оценок.', { timeout: 15_000 });
  await expect(assess).not.toContainText('Загрузка истории оценок');
  // баллы — из самого риска; меры, активы и происхождение работают
  await expect(pg.getByTestId('score-before')).toContainText('16');
  await expect(pg.getByTestId('action-item')).toHaveCount(4);
  await expect(pg.getByTestId('assets-headline')).toHaveText('Риск связан с 2 активами');
  await pg.screenshot({ path: `${DIR}/risk-card-partial-error-1440.png`, fullPage: true });
  broken = false;
  await assess.getByRole('button', { name: 'Повторить' }).first().click();
  await expect(pg.getByRole('list', { name: 'История оценок' }).getByRole('listitem')).toHaveCount(2);
  await expect(assess).not.toContainText('Не удалось загрузить');
});

test('10. ошибка мер реагирования', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.route((u) => u.pathname === `/api/v1/risks/${RISK.high}/actions`, fail(503));
  await pg.goto(`/workspace/risks/${RISK.high}`);
  const actions = card(pg, 'Меры реагирования');
  await expect(actions).toContainText('Не удалось загрузить: меры реагирования.', { timeout: 15_000 });
  await expect(actions.getByRole('button', { name: 'Повторить' })).toBeVisible();
  // без данных мер просрочка не утверждается; оценка и история работают
  await expect(pg.getByTestId('risk-next')).not.toContainText('просроченные');
  await expect(pg.getByTestId('risk-trend')).toHaveText('После мер оценка снизилась: 16 → 12');
  await expect(pg.getByRole('list', { name: 'История оценок' }).getByRole('listitem')).toHaveCount(2);
});

test('11. 403 и 404 основного риска', async ({ page: pg }) => {
  await mockApi(pg, { loggedIn: true });
  await pg.route((u) => u.pathname === `/api/v1/risks/${RISK.critical}`, fail(403));
  await pg.goto(`/workspace/risks/${RISK.critical}`);
  await expect(pg.getByText('Нет доступа к этому риску.', { exact: false })).toBeVisible();
  await expect(pg.getByRole('button', { name: 'Повторить' })).toHaveCount(0);
  await expect(pg.getByText('Загрузка риска…')).toHaveCount(0);

  await pg.goto('/workspace/risks/e1e1e1e1-e1e1-4e1e-8e1e-e1e1e1e1e199');
  await expect(pg.getByText('Риск не найден или больше недоступен.')).toBeVisible();
  await expect(pg.getByRole('link', { name: 'Ко всем рискам' })).toHaveAttribute('href', '/workspace/risks');

  // прочие ошибки — полноценная панель с «Повторить»
  await pg.route((u) => u.pathname === `/api/v1/risks/${RISK.high}`, fail(503));
  await pg.goto(`/workspace/risks/${RISK.high}`);
  await expect(pg.getByRole('button', { name: 'Повторить' })).toBeVisible({ timeout: 15_000 });
});

test('12. наблюдатель видит read-only карточку без действий изменения', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { mutating, violations } = await open(pg, `/workspace/risks/${RISK.high}`, { as: 'viewer-only' });
  await expect(pg.getByRole('heading', { level: 1, name: 'RSK-002 · Компрометация учётных записей AD' })).toBeVisible();
  await expect(pg.getByTestId('action-item')).toHaveCount(4);
  await expect(pg.getByTestId('risk-to-console')).toHaveCount(0);
  await expect(pg.getByText(/Карточка доступна только для просмотра/)).toBeVisible();
  await expect(pg.locator('#main form, #main input, #main select, #main textarea')).toHaveCount(0);
  await expect(pg.getByRole('navigation', { name: 'Разделы рабочей панели' }).getByRole('link', { name: /^Риски/ })).toBeVisible();
  await pg.waitForLoadState('networkidle');
  await pg.screenshot({ path: `${DIR}/risk-card-viewer-1440.png`, fullPage: true });
  expect(mutating()).toEqual([]);
  expect(violations).toEqual([]);

  // администратор может управлять — ссылка в Техническую консоль
  const page2 = await pg.context().newPage();
  await open(page2, `/workspace/risks/${RISK.high}`);
  await expect(page2.getByTestId('risk-to-console')).toHaveAttribute('href', '/console/risks');
  // подпись кнопки уже говорит о консоли — без дублирующей пометки «Открыть в консоли»
  await expect(page2.getByTestId('risk-to-console')).toHaveText('Открыть в Технической консоли');
});

test('13. переход к запуску-источнику — только при праве чтения запуска', async ({ page: pg }) => {
  await open(pg, `/workspace/risks/${RISK.critical}`);
  await expect(pg.getByTestId('risk-source')).toContainText('Создан по результату моделирования');
  await expect(pg.getByTestId('risk-source').getByRole('link', { name: 'Открыть результат' })).toHaveAttribute('href', `/workspace/simulations/${B}`);

  // роль моделирования читает риски, но не запуски: текст без ссылки
  const page2 = await pg.context().newPage();
  const m = await open(page2, `/workspace/risks/${RISK.critical}`, { as: 'modeler-only' });
  await expect(page2.getByTestId('risk-source')).toHaveText('Создан по результату моделирования');
  await expect(page2.getByTestId('risk-source').getByRole('link')).toHaveCount(0);
  await page2.waitForLoadState('networkidle');
  expect(m.requests.some((r) => r.includes('/simulation-runs'))).toBe(false);
});

test('14. открытие карточки и списка не выполняет POST, PUT, PATCH и DELETE', async ({ page: pg }) => {
  const { mutating } = await open(pg, '/workspace/risks');
  await expect(pg.getByTestId('risk-row').first()).toBeVisible();
  for (const id of Object.values(RISK)) {
    await pg.goto(`/workspace/risks/${id}`);
    await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
    await pg.waitForLoadState('networkidle');
  }
  expect(mutating()).toEqual([]);
});

test('список: приоритет, русские подписи, фильтры и переход в карточку', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  const { violations } = await open(pg, '/workspace/risks');
  await expect(pg.getByRole('heading', { level: 1, name: 'Риски' })).toBeVisible();
  const rows = pg.getByTestId('risk-row');
  // активные: критический, высокий, без оценки, остальные; принятый скрыт
  await expect(rows).toHaveCount(4);
  await expect(rows.nth(0)).toContainText('RSK-001');
  await expect(rows.nth(1)).toContainText('RSK-002');
  await expect(rows.nth(2)).toContainText('RSK-003');
  await expect(rows.nth(3)).toContainText('RSK-004');
  await expect(rows.nth(0)).toContainText('Доступность');
  await expect(rows.nth(0)).toContainText('Оценён');
  await expect(rows.nth(0)).toContainText('Требует внимания: Уровень критический, открытых мер реагирования нет');
  await expect(rows.nth(1)).toContainText('Запланировано реагирование');
  await expect(rows.nth(1)).toContainText('открытых мер: 2');
  await expect(rows.nth(2)).toContainText('Требует внимания: Риск не оценён');
  await expect(rows.nth(2)).toContainText('нет оценки');
  await expect(pg.getByTestId('risks-coverage')).toHaveCount(0);
  await pg.screenshot({ path: `${DIR}/risk-list-1440.png`, fullPage: true });

  await pg.getByRole('button', { name: /^Требуют внимания/ }).click();
  await expect(pg).toHaveURL(/view=attention$/);
  await expect(rows).toHaveCount(2);
  await pg.getByRole('button', { name: /^Принятые и закрытые/ }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('RSK-005');
  await expect(rows.first()).toContainText('Принят');
  await expect(rows.first()).not.toContainText('Требует внимания');
  await pg.getByRole('button', { name: /^Все доступные/ }).click();
  await expect(rows).toHaveCount(5);
  await expect(rows.last()).toContainText('RSK-005');

  await rows.nth(1).click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/risks/${RISK.high}$`));
  expect(violations).toEqual([]);
});

test('список: неполная выборка и пустой реестр', async ({ page: pg }) => {
  await open(pg, '/workspace/risks?view=all', { risksTotal: 340 });
  await expect(pg.getByTestId('risks-coverage')).toContainText('Показаны последние 5 из 340 рисков');
  await expect(pg.getByTestId('risk-row')).toHaveCount(5);

  const page2 = await pg.context().newPage();
  await open(page2, '/workspace/risks', { risksEmpty: true });
  await expect(page2.getByText('Риски пока не зарегистрированы.')).toBeVisible();
  await expect(page2.locator('.empty').getByRole('link', { name: /Технической консоли/ })).toHaveAttribute('href', '/console/risks');
});

test('без права чтения рисков: пункта нет, прямой адрес не выполняет запрос', async ({ page: pg }) => {
  const { requests } = await open(pg, '/workspace', { as: 'roleless-user' });
  await expect(pg.getByRole('navigation', { name: 'Разделы рабочей панели' }).getByRole('link', { name: /^Риски/ })).toHaveCount(0);
  await pg.goto(`/workspace/risks/${RISK.critical}`);
  await expect(pg.getByText(/нет права просматривать риски/)).toBeVisible();
  await pg.goto('/workspace/risks');
  await expect(pg.getByText(/нет права просматривать реестр рисков/)).toBeVisible();
  await pg.waitForLoadState('networkidle');
  expect(requests.some((r) => r.includes('/api/v1/risks'))).toBe(false);
});

const VIEWPORTS = [
  { name: '1440', width: 1440, height: 900 },
  { name: '1366', width: 1366, height: 768 },
  { name: '1024', width: 1024, height: 768 },
  { name: '390', width: 390, height: 844 },
] as const;

const LONG = 'Очень длинное название риска, которое должно переноситься на несколько строк и не ломать раскладку карточки и списка рисков на узком экране';

for (const vp of VIEWPORTS) {
  test(`15. адаптивность ${vp.width}×${vp.height}: без горизонтальной прокрутки и перекрытий`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: vp.width, height: vp.height });
    // длинные названия риска и мер — переносятся
    await mockApi(pg, { loggedIn: true, longTitles: LONG });

    await pg.goto('/workspace/risks');
    await expect(pg.getByTestId('risk-row').first()).toBeVisible();
    expect(await overflow(pg), 'список').toBeLessThanOrEqual(0);
    if (vp.name === '390') await pg.screenshot({ path: `${DIR}/risk-list-390.png`, fullPage: true });

    await pg.goto(`/workspace/risks/${RISK.high}`);
    await expect(pg.getByTestId('action-item')).toHaveCount(4);
    await expect(pg.getByRole('list', { name: 'История оценок' }).getByRole('listitem')).toHaveCount(2);
    expect(await overflow(pg), 'карточка').toBeLessThanOrEqual(0);
    // оценки и меры не перекрываются
    const boxes = async (sel: string) => Promise.all((await pg.locator(sel).all()).map((l) => l.boundingBox()));
    const scores = await boxes('.score-card');
    expect(scores).toHaveLength(2);
    const [a, b] = scores.map((x) => x!);
    const apart = a.x + a.width <= b.x + 0.5 || a.y + a.height <= b.y + 0.5;
    expect(apart, 'карточки «До мер» и «После мер» не перекрываются').toBe(true);
    const acts = (await boxes('[data-testid="action-item"]')).map((x) => x!);
    for (let i = 1; i < acts.length; i++) expect(acts[i - 1].y + acts[i - 1].height, `мера ${i}`).toBeLessThanOrEqual(acts[i].y + 0.5);
    // UUID в «Технических деталях» не разрывают раскладку
    await pg.getByText('Технические детали').click();
    await expect(pg.getByTestId('tech-details')).toContainText('asset_ids');
    expect(await overflow(pg), 'технические детали').toBeLessThanOrEqual(0);

    await pg.goto(`/workspace/risks/${RISK.critical}`);
    await expect(pg.getByTestId('score-before')).toContainText('20');
    expect(await overflow(pg), 'критический риск').toBeLessThanOrEqual(0);
    if (vp.name === '1440' || vp.name === '390') await pg.screenshot({ path: `${DIR}/risk-card-critical-${vp.name}.png`, fullPage: true });
  });
}
