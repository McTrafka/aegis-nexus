// Экран «Риски и реагирование»: коды в одну строку, ландшафт сходится с общим числом, без служебных заглушек.
import { expect, test } from '@playwright/test';
import { mockApi } from './mockApi';

test('консоль: реестр, ландшафт и возможности отображаются без дефектов', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 900 });
  await mockApi(page, { loggedIn: true });
  await page.goto('/console/risks');
  await page.waitForLoadState('networkidle');

  // код риска не переносится: высота ячейки не больше одной строки текста
  const code = page.getByTestId('risk-code').first();
  await expect(code).toBeVisible();
  const box = await code.boundingBox();
  const lineH = Number(await code.evaluate((el) => (el as unknown as { ownerDocument: { defaultView: { getComputedStyle(e: unknown): { lineHeight: string } } } }).ownerDocument.defaultView.getComputedStyle(el).lineHeight.replace('px', ''))) || 24;
  expect(box!.height).toBeLessThanOrEqual(lineH * 1.5);

  // сумма строк ландшафта равна «Всего рисков»
  const total = Number((await page.locator('.kpi', { hasText: 'Всего рисков' }).locator('.kpi__value').innerText()).trim());
  const counts = await page.getByTestId('risk-landscape').locator('.kv__row strong').allInnerTexts();
  expect(counts.reduce((a, c) => a + Number(c), 0)).toBe(total);
  await expect(page.getByTestId('risk-landscape')).toContainText('не оценены');

  // служебной заглушки нет, возможности по-русски
  await expect(page.getByText('Нет данных в API')).toHaveCount(0);
  await expect(page.getByText('Блок появится после добавления в контракт')).toHaveCount(0);
  await expect(page.getByText('Только синтетические данные', { exact: true })).toBeVisible();
  await expect(page.getByText('Локальный расчёт', { exact: true })).toBeVisible();
  await expect(page.getByText('local_execution', { exact: true })).toHaveCount(0);
});
