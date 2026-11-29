import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';

// Issue #93 in a real browser against the real backend and worker (scripts/run_experimental_training_real_stack.sh):
// the runs come from scripts/experimental_training_e2e.py (experimental-training.json), trained in the worker on a
// synthetic CSV by the holder of experimental_ml; nothing is mocked.
//  - the dataset page shows the card «Экспериментальное обучение» with the label «Эксперимент · внешние данные ·
//    не проверено», the readiness of the holder and the succeeded runs with their metrics;
//  - the start button is offered to the holder (pilot-admin, right bound to its id) and not to an ordinary Admin.
// That the result is no model of the registry is checked through the API and the database by the runner.
// Skipped where the experimental chain did not run.

const WORK = process.env.AEGIS_E2E_WORK ?? '';
const FILE = join(WORK, 'experimental-training.json');
const ids = existsSync(FILE) ? JSON.parse(readFileSync(FILE, 'utf-8')) as { version_id: string; asset_id: string; runs: string[] } : null;
const LABEL = 'Эксперимент · внешние данные · не проверено';

test.skip(!ids, 'experimental-training.json is written by scripts/experimental_training_e2e.py (job "E2E · experimental training on real stack")');

async function login(browser: Browser, username: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto('/login');
  await page.getByLabel('Логин').fill(username);
  await page.getByLabel('Пароль').fill(readFileSync(join(WORK, `${username}.password`), 'utf-8').trim());
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).not.toHaveURL(/\/login/);
  return page;
}

test('dataset page: experimental runs are labelled; only the holder may start one', async ({ browser }) => {
  const url = `/console/risks/datasets?${new URLSearchParams({ asset: ids!.asset_id, version: ids!.version_id })}`;
  const holder = await login(browser, 'pilot-admin');
  await holder.goto(url);
  const card = holder.getByTestId('experimental-training');
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(holder.getByTestId('experiment-label').first()).toHaveText(LABEL);
  await expect(card.getByTestId('experimental-granted')).toHaveAttribute('data-passed', 'true');
  await expect(card.getByTestId('experimental-eligible')).toHaveAttribute('data-passed', 'true');
  await expect(card.getByTestId('experimental-train')).toBeVisible();
  const table = card.getByRole('table', { name: 'Экспериментальные прогоны обучения' });
  await expect(table.getByRole('row')).toHaveCount(ids!.runs.length + 1, { timeout: 30_000 });
  await expect(table).toContainText('Готово');
  await expect(table).toContainText('AUC');
  await expect(table.getByTestId('experiment-label')).toHaveCount(ids!.runs.length);
  await holder.screenshot({ path: 'test-results/experimental-training-holder.png', fullPage: true });

  const ordinary = await login(browser, 'pilot-admin2');
  await ordinary.goto(url);
  const other = ordinary.getByTestId('experimental-training');
  await expect(other).toBeVisible({ timeout: 30_000 });
  await expect(other.getByTestId('experimental-not-granted')).toBeVisible();
  await expect(other.getByTestId('experimental-train')).toHaveCount(0);
  await expect(other.getByTestId('experimental-mapping')).toHaveCount(0);
  await ordinary.screenshot({ path: 'test-results/experimental-training-ordinary-admin.png', fullPage: true });
});

