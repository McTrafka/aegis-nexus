import { expect, test, type Page } from '@playwright/test';
import { M, mockApi } from './mockApi';

// Рабочая панель → Инфраструктура → «Зависимости»: список критичных активов, выбор актива,
// «от чего зависит» / «что зависит от него» по уровням, бизнес-сервисы, адрес с ?model= и ?asset=.

const URL_ = '/workspace/infrastructure/dependencies';
const rows = (pg: Page) => pg.getByTestId('dep-row');
const row = (pg: Page, name: string) => pg.getByTestId('dep-row').filter({ hasText: name }).first();
const rowNames = async (pg: Page) => (await pg.locator('.dep-row__name').allTextContents()).map((s) => s.trim());

async function open(pg: Page, url = URL_) {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await mockApi(pg, { loggedIn: true });
  await pg.goto(url);
  await expect(pg.getByTestId(url === URL_ || url.includes('dependencies') ? 'dep-explorer' : 'asset-passport')).toBeVisible();
}

test('1. вход через переключатель «Карта | Зависимости» и обратно с выбранным активом', async ({ page: pg }) => {
  await open(pg, '/workspace/infrastructure');
  const switcher = pg.getByRole('navigation', { name: 'Режим просмотра инфраструктуры' });
  await expect(switcher.getByRole('link')).toHaveText(['Карта', 'Зависимости']);
  await expect(switcher.getByRole('link', { name: 'Карта' })).toHaveAttribute('aria-current', 'page');
  await switcher.getByRole('link', { name: 'Зависимости' }).click();
  await expect(pg.getByTestId('dep-explorer')).toBeVisible();
  await expect(pg).toHaveURL(/\/workspace\/infrastructure\/dependencies/);
  await expect(pg).toHaveTitle(/^Зависимости · Инфраструктура · AEGIS NEXUS$/);
  await expect(pg.getByRole('navigation', { name: 'Разделы рабочей панели' }).getByRole('link', { name: /^Инфраструктура/ })).toHaveClass(/nav-link--active/);
  await expect(pg.getByRole('navigation', { name: 'Режим просмотра инфраструктуры' }).getByRole('link', { name: 'Зависимости' })).toHaveAttribute('aria-current', 'page');
});

test('2. по умолчанию показаны критичные и высокие, порядок: критичность, затем число зависящих', async ({ page: pg }) => {
  await open(pg);
  await expect(pg.getByTestId('dep-filter-critical_high')).toHaveAttribute('aria-pressed', 'true');
  // средний «Рабочие места филиалов» скрыт
  const names = await rowNames(pg);
  expect(names).not.toContain('Рабочие места филиалов');
  expect(names).toHaveLength(7);
  // критичные первыми; у «Межсетевого экрана» больше всего зависящих (5)
  expect(names[0]).toBe('Межсетевой экран');
  expect(names.slice(0, 4).sort()).toEqual(['Active Directory', 'ERP', 'База данных', 'Межсетевой экран'].sort());
  await expect(row(pg, 'Межсетевой экран').getByTestId('dep-row-counts')).toHaveText('зависит от 0 · от него зависят 5');
  await expect(row(pg, 'ERP').getByTestId('dep-row-counts')).toHaveText('зависит от 3 · от него зависят 0');
  // пока актив не выбран, справа подсказка
  await expect(pg.getByTestId('dep-detail')).toContainText('Выберите актив в списке');

  // фильтры и поиск
  await pg.getByTestId('dep-filter-all').click();
  expect(await rowNames(pg)).toHaveLength(8);
  await pg.getByTestId('dep-filter-medium').click();
  expect(await rowNames(pg)).toEqual(['Рабочие места филиалов']);
  await pg.getByTestId('dep-filter-critical_high').click();
  await pg.getByLabel('Поиск по названию или ключу').fill('vpn');
  expect(await rowNames(pg)).toEqual(['VPN-шлюз']);
  await pg.getByLabel('Поиск по названию или ключу').fill('нет такого');
  await expect(pg.getByText('Ничего не найдено.')).toBeVisible();
});

test('3. выбор актива: обе стороны зависимостей, уровни, переход к другому активу, сервисы', async ({ page: pg }) => {
  await open(pg);
  await row(pg, 'ERP').click();
  await expect(row(pg, 'ERP')).toHaveAttribute('aria-pressed', 'true');
  await expect(pg).toHaveURL(/asset=/);
  await expect(pg).toHaveURL(/model=/);
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('ERP');
  await expect(pg.getByTestId('dep-note')).toContainText('без учёта вероятностей и сценария');

  const up = pg.getByTestId('dep-upstream');
  await expect(up.getByTestId('dep-upstream-level-1').locator('h3')).toHaveText('Напрямую');
  await expect(up.getByTestId('dep-upstream-level-1').getByTestId('dep-item')).toHaveCount(2); // Active Directory, База данных
  await expect(up.getByTestId('dep-upstream-level-2').locator('h3')).toHaveText('Через 1 звено');
  const fw = up.getByTestId('dep-upstream-level-2').getByTestId('dep-item');
  await expect(fw).toHaveCount(1);
  await expect(fw).toContainText('Межсетевой экран');
  await expect(fw).toContainText('Через «Active Directory»');
  await expect(fw).toContainText('вес 0,8');
  await expect(fw).toContainText('вероятность распространения 50 %');
  await expect(fw).toContainText('задержка 1 шаг');
  await expect(up.getByTestId('dep-upstream-level-1')).toContainText('Управление и доступ');
  await expect(pg.getByTestId('dep-downstream')).toContainText('Другие активы от него не зависят.');

  // сервисы: ERP входит в «Учёт и расчёты (ERP)» (обязательный), RTO 1 ч, RPO 15 мин
  const direct = pg.getByTestId('dep-services-direct');
  await expect(direct).toContainText('Учёт и расчёты (ERP)');
  await expect(direct).toContainText('обязательный актив');
  await expect(direct).toContainText('RTO 1 ч');
  await expect(direct).toContainText('RPO 15 мин');
  await expect(pg.getByTestId('dep-services')).toContainText('Через зависимые активы бизнес-сервисы не затрагиваются.');

  // переход: клик по «Active Directory» выбирает его
  await up.getByRole('button', { name: 'Active Directory' }).click();
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('Active Directory');
  await expect(pg).toHaveURL(/asset=/);
  const down = pg.getByTestId('dep-downstream');
  await expect(down.getByTestId('dep-downstream-level-1').getByTestId('dep-item')).toHaveCount(2); // ERP, Почтовый шлюз
  // «Active Directory» → ERP входит в сервис: «затронуты через зависимости»
  await expect(pg.getByTestId('dep-services-indirect')).toContainText('Учёт и расчёты (ERP)');
  await expect(pg.getByTestId('dep-services-indirect')).toContainText('Корпоративная почта');
  await expect(pg.getByTestId('dep-services-direct')).toHaveCount(0);
  await expect(pg.getByTestId('dep-services')).toContainText('Актив напрямую не входит');

  // назад — к ERP
  await pg.goBack();
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('ERP');
});

test('4. выбор сохраняется в адресе: перезагрузка и «Показать на карте»', async ({ page: pg }) => {
  await open(pg);
  await row(pg, 'Межсетевой экран').click();
  const url = pg.url();
  await pg.reload();
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('Межсетевой экран');
  await expect(pg.url()).toBe(url);
  await expect(row(pg, 'Межсетевой экран')).toHaveAttribute('aria-pressed', 'true');
  // глубина вниз: фильтр → ... Рабочие места филиалов через VPN-шлюз (2 звена от фильтра: vpn → branch)
  const down = pg.getByTestId('dep-downstream');
  await expect(down.getByTestId('dep-downstream-level-2').getByTestId('dep-item')).toHaveCount(2); // Рабочие места, ERP
  await expect(down.getByTestId('dep-downstream-level-2')).toContainText('Через «VPN-шлюз»');
  await expect(pg.getByTestId('dep-upstream')).toContainText('Не зависит от других активов модели.');
  // сервисы через зависимости
  await expect(pg.getByTestId('dep-services-indirect')).toContainText('Учёт и расчёты (ERP)');

  await pg.getByTestId('dep-show-on-map').click();
  await expect(pg).toHaveURL(new RegExp(`/workspace/infrastructure\\?model=${M}&asset=`));
  await expect(pg.getByTestId('asset-passport')).toContainText('Межсетевой экран');
  // и обратно через переключатель с сохранением актива
  await pg.getByRole('navigation', { name: 'Режим просмотра инфраструктуры' }).getByRole('link', { name: 'Зависимости' }).click();
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('Межсетевой экран');
});

test('5. клавиатура: строки списка — кнопки, выбор по Enter', async ({ page: pg }) => {
  await open(pg);
  await row(pg, 'База данных').focus();
  await pg.keyboard.press('Enter');
  await expect(pg.getByTestId('dep-asset-name')).toHaveText('База данных');
  await expect(row(pg, 'База данных')).toHaveAttribute('aria-pressed', 'true');
});

test('6. неизвестный актив в адресе игнорируется', async ({ page: pg }) => {
  await open(pg, `${URL_}?model=${M}&asset=00000000-0000-4000-8000-00000000dead`);
  await expect(pg.getByTestId('dep-detail')).toContainText('Выберите актив в списке');
});
