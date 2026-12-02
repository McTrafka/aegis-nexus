// Ни один из ключевых экранов не прокручивает всю страницу по горизонтали на 320, 390, 768 и 1366 px
// (таблицы прокручиваются внутри своих блоков). Проверка добавлена после аудита стенда 01.12.2026.
import { test, expect } from '@playwright/test';
import { mockApi, M, B, RISK } from './mockApi';
for (const w of [320, 390, 768, 1366]) test(`без горизонтальной прокрутки страницы на ${w} px`, async ({ page }) => {
  await page.setViewportSize({ width: w, height: 800 });
  await mockApi(page, { loggedIn: true });
  for (const r of ['/workspace', '/workspace/infrastructure/dependencies', '/console', `/console/infrastructure/models/${M}`, `/console/simulation/runs/${B}`, '/console/simulation/compare', '/console/settings', '/console/risks', `/workspace/risks/${RISK.critical}`]) {
    await page.goto(r); await page.waitForLoadState('networkidle');
    const o = await page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth');
    expect(o, `${w} ${r}`).toBe(0);
  }
});
