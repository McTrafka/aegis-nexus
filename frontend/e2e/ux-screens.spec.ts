import { expect, test, type Page } from '@playwright/test';
import { mockApi, type MockUser } from './mockApi';

// Скриншоты для UX-ревью: Рабочая панель, главная Технической консоли, переключатель контуров,
// консоль по ролям. Ничего не проверяют сверх того, что страница отрисовалась; файлы сохраняются
// в test-results/ux-screens/ и выгружаются в CI отдельным артефактом.

const VIEWPORTS = [
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1366x768', width: 1366, height: 768 },
  { name: '1024x768', width: 1024, height: 768 },
  { name: '390x844', width: 390, height: 844 },
] as const;

const DIR = 'test-results/ux-screens';

async function open(pg: Page, url: string, as?: MockUser) {
  await mockApi(pg, { loggedIn: true, as });
  await pg.goto(url);
  await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
  await pg.waitForLoadState('networkidle');
}

for (const vp of VIEWPORTS) {
  test(`скриншоты: рабочая панель ${vp.name}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: vp.width, height: vp.height });
    await open(pg, '/workspace');
    await pg.screenshot({ path: `${DIR}/workspace-${vp.name}-viewport.png` });
    await pg.screenshot({ path: `${DIR}/workspace-${vp.name}-full.png`, fullPage: true });
  });

  test(`скриншоты: главная консоли ${vp.name}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: vp.width, height: vp.height });
    await open(pg, '/console');
    await pg.screenshot({ path: `${DIR}/console-home-${vp.name}-viewport.png` });
    await pg.screenshot({ path: `${DIR}/console-home-${vp.name}-full.png`, fullPage: true });
  });
}

for (const vp of [VIEWPORTS[1], VIEWPORTS[3]]) {
  test(`скриншоты: переключатель контуров ${vp.name}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: vp.width, height: vp.height });
    for (const [contour, url] of [['workspace', '/workspace'], ['console', '/console']] as const) {
      await open(pg, url);
      await pg.locator('.sidebar').screenshot({ path: `${DIR}/switcher-${contour}-${vp.name}.png` });
    }
  });
}

for (const who of ['a.kim', 'modeler-only', 'viewer-only'] as MockUser[]) {
  const role = who === 'a.kim' ? 'admin' : who === 'modeler-only' ? 'modeler' : 'viewer';
  test(`скриншоты: консоль для роли ${role}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1366, height: 768 });
    await open(pg, '/console', who);
    await pg.screenshot({ path: `${DIR}/console-role-${role}-full.png`, fullPage: true });
    await pg.setViewportSize({ width: 390, height: 844 });
    await pg.screenshot({ path: `${DIR}/console-role-${role}-390.png`, fullPage: true });
  });

  test(`скриншоты: рабочая панель для роли ${role}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1366, height: 768 });
    await open(pg, '/workspace', who);
    await pg.screenshot({ path: `${DIR}/workspace-role-${role}-full.png`, fullPage: true });
  });
}
