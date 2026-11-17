import { expect, test } from '@playwright/test';
import { mockApi, type MockUser } from './mockApi';

// Скриншоты обзора и навигации для UX-ревью (Presentation & UX Readiness).
// Ничего не проверяют сверх того, что страница отрисовалась; файлы сохраняются в
// test-results/ux-screens/ и выгружаются в CI отдельным артефактом.

const VIEWPORTS = [
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1366x768', width: 1366, height: 768 },
  { name: '1024x768', width: 1024, height: 768 },
  { name: '390x844', width: 390, height: 844 },
] as const;

const DIR = 'test-results/ux-screens';

for (const vp of VIEWPORTS) {
  test(`скриншоты: обзор ${vp.name}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: vp.width, height: vp.height });
    await mockApi(pg, { loggedIn: true });
    await pg.goto('/');
    await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
    await pg.waitForLoadState('networkidle');
    await pg.screenshot({ path: `${DIR}/overview-${vp.name}-viewport.png` });
    await pg.screenshot({ path: `${DIR}/overview-${vp.name}-full.png`, fullPage: true });
  });
}

for (const who of ['viewer-only', 'modeler-only'] as MockUser[]) {
  test(`скриншоты: обзор для роли ${who}`, async ({ page: pg }) => {
    await pg.setViewportSize({ width: 1366, height: 768 });
    await mockApi(pg, { loggedIn: true, as: who });
    await pg.goto('/');
    await expect(pg.getByRole('heading', { level: 1 })).toBeVisible();
    await pg.waitForLoadState('networkidle');
    await pg.screenshot({ path: `${DIR}/overview-role-${who}-full.png`, fullPage: true });
  });
}
