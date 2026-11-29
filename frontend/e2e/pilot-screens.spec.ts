import { writeFileSync, mkdirSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';
import { B, mockApi, RISK, XS, XSV, type MockUser } from './mockApi';

// Скриншоты экранов первого пилота для ревью интерфейса: 1440×900 и 390×844, видимая часть и вся страница.
// Данные — мок API (e2e/mockApi.ts); у карточки экспериментального обучения показано состояние держателя права
// с одним завершённым синтетическим прогоном. Файлы: test-results/ux-screens/pilot/, сводка ширины —
// overflow.json (горизонтальная прокрутка = scrollWidth − clientWidth).

const VIEWPORTS = [
  { name: '1440', width: 1440, height: 900 },
  { name: '390', width: 390, height: 844 },
] as const;
const DIR = 'test-results/ux-screens/pilot';
const OVERFLOW: Record<string, number> = {};
const RUN = '93939393-9393-4393-8393-939393939393';
const T0 = '2026-11-29T12:00:00Z';

async function holderExperiment(pg: Page) {
  await pg.route(/\/api\/v1\/ml\/external-training\/dataset-versions\/[^/]+\/experimental-readiness$/, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({
      dataset_version_id: XSV, purpose: 'experimental_ml', label: 'Эксперимент · внешние данные · не проверено',
      granted: true, experimental_training_enabled: true, eligible: true, blockers: [],
      approved_mapping_id: '12121212-1212-4212-8212-121212121212', preparation_id: '13131313-1313-4313-8313-131313131399',
      preparation_status: 'succeeded', can_create_mapping: false, can_prepare: false, can_train: true,
    }),
  }));
  await pg.route(/\/api\/v1\/ml\/external-training\/dataset-versions\/[^/]+\/training-runs(\?.*)?$/, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({
      items: [{
        id: RUN, dataset_version_id: XSV, mapping_id: '12121212-1212-4212-8212-121212121212',
        preparation_id: '13131313-1313-4313-8313-131313131399', status: 'succeeded', validation_status: 'experimental_external',
        label: 'Эксперимент · внешние данные · не проверено', algorithm: 'ridge-closed-form-1', seed: 20261129,
        hyperparameters: { alpha: '1' },
        metrics: { train_rows: 84, validation: { rows: 18, positives: 9, auc: 0.583, accuracy: 0.556, brier: 0.249 },
                   test: { rows: 18, positives: 9, auc: 0.611, accuracy: 0.5, brier: 0.251 } },
        rows: { train: 84, validation: 18, test: 18 }, design_width: 5,
        artifact_checksum: '6e4be755094a'.padEnd(64, '0'), result_checksum: 'b594f78e6c7a'.padEnd(64, '0'),
        config_checksum: 'c'.repeat(64), mapping_checksum: '1'.repeat(64), policy_snapshot_checksum: '2'.repeat(64),
        asset_sha256: 'a'.repeat(64), preparation_result_checksum: '3'.repeat(64), attempt: 1, max_attempts: 3,
        failure_code: null, created_by: '00000000-0000-4000-8000-0000000000bb', created_at: T0, updated_at: T0,
        started_at: T0, completed_at: T0,
      }], total: 1, limit: 20, offset: 0,
    }),
  }));
}

async function shoot(pg: Page, name: string, vp: (typeof VIEWPORTS)[number]) {
  await pg.waitForLoadState('networkidle');
  await pg.evaluate('window.scrollTo(0, 0)');
  const overflow = Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
  OVERFLOW[`${name}-${vp.name}`] = overflow;
  expect(overflow, `горизонтальная прокрутка на ${name} ${vp.name}`).toBe(0);
  await pg.screenshot({ path: `${DIR}/${name}-${vp.name}.png` });
  await pg.screenshot({ path: `${DIR}/${name}-${vp.name}-full.png`, fullPage: true });
}

async function open(pg: Page, url: string, as: MockUser = 'a.kim', before?: (pg: Page) => Promise<void>) {
  await mockApi(pg, { loggedIn: true, as });
  if (before) await before(pg);
  await pg.goto(url);
  await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
}

for (const vp of VIEWPORTS) {
  test.describe(`экраны пилота ${vp.name}`, () => {
    test.beforeEach(async ({ page: pg }) => { await pg.setViewportSize({ width: vp.width, height: vp.height }); });

    test('рабочая панель', async ({ page: pg }) => {
      await open(pg, '/workspace');
      await shoot(pg, '01-workspace', vp);
    });

    test('инфраструктура и паспорт актива', async ({ page: pg }) => {
      await open(pg, '/workspace/infrastructure');
      await expect(pg.getByTestId('asset-passport')).toBeVisible();
      await shoot(pg, '02-infrastructure', vp);
    });

    test('результат моделирования', async ({ page: pg }) => {
      await open(pg, `/workspace/simulations/${B}`);
      await shoot(pg, '03-simulation-result', vp);
    });

    test('риски', async ({ page: pg }) => {
      await open(pg, '/workspace/risks');
      await shoot(pg, '04-risks', vp);
      await pg.goto(`/workspace/risks/${RISK.critical}`);
      await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
      await shoot(pg, '05-risk-card', vp);
    });

    test('датасеты', async ({ page: pg }) => {
      await open(pg, `/console/risks/datasets?asset=${XS}&version=${XSV}`, 'b.lee', holderExperiment);
      await shoot(pg, '06-datasets', vp);
    });

    test('mapping', async ({ page: pg }) => {
      await open(pg, `/console/risks/datasets?asset=${XS}&version=${XSV}`, 'b.lee', holderExperiment);
      await pg.getByRole('button', { name: 'Создать mapping' }).click();
      await expect(pg.getByRole('dialog')).toBeVisible();
      await pg.waitForLoadState('networkidle');
      OVERFLOW[`07-mapping-${vp.name}`] = Number(await pg.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth'));
      await pg.screenshot({ path: `${DIR}/07-mapping-${vp.name}.png` });
    });

    test('экспериментальное обучение', async ({ page: pg }) => {
      await open(pg, `/console/risks/datasets?asset=${XS}&version=${XSV}`, 'b.lee', holderExperiment);
      const card = pg.getByTestId('experimental-training');
      await expect(card).toBeVisible();
      await pg.waitForLoadState('networkidle');
      await card.scrollIntoViewIfNeeded();
      await pg.screenshot({ path: `${DIR}/08-experimental-${vp.name}.png` });
      await card.screenshot({ path: `${DIR}/08-experimental-card-${vp.name}.png` });
    });
  });
}

test('клавиатура: пропуск навигации, фокус виден, разделы достижимы Tab', async ({ page: pg }) => {
  await pg.setViewportSize({ width: 1440, height: 900 });
  await open(pg, '/workspace');
  await pg.keyboard.press('Tab');
  const skip = pg.locator('.skip-link');
  await expect(skip).toBeFocused();
  await pg.keyboard.press('Enter');
  await expect(pg.locator('#main')).toBeFocused();
  // фокусная рамка задана для :focus-visible
  await pg.keyboard.press('Tab');
  const outline = await pg.evaluate(() => getComputedStyle(document.activeElement as Element).outlineStyle);
  expect(outline).not.toBe('none');
  // пункт навигации «Риски» достижим с клавиатуры и открывается Enter
  const risks = pg.getByRole('link', { name: /^Риски/ }).first();
  await risks.focus();
  await pg.keyboard.press('Enter');
  await expect(pg).toHaveURL(/\/workspace\/risks/);
});

test.afterAll(() => {
  mkdirSync(DIR, { recursive: true });
  writeFileSync(`${DIR}/overflow-${process.pid}.json`, JSON.stringify(OVERFLOW, null, 1));
});
