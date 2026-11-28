import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';

// Issue #83 in a real browser against the real backend (scripts/run_pilot_chain_real_stack.sh): the model
// comes from scripts/pilot_dataset_chain_e2e.py (pilot-dataset.json), built from a synthetic CSV approved for
// infrastructure_model by two Admins; nothing is mocked.
//  - Workspace asset passport: «Источник» = the approved external dataset, with the file sha256;
//  - console dataset page: the infrastructure_model approval is shown apart from the ML review, revoked;
//    the ML-only version shows no infrastructure approval and no import action.
// Skipped where the dataset chain did not run.

const WORK = process.env.AEGIS_E2E_WORK ?? '';
const FILE = join(WORK, 'pilot-dataset.json');
const ids = existsSync(FILE) ? JSON.parse(readFileSync(FILE, 'utf-8')) as Record<string, string> : null;

test.skip(!ids, 'pilot-dataset.json is written by scripts/pilot_dataset_chain_e2e.py (job "E2E · pilot chain on real backend")');

async function login(browser: Browser, username: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto('/login');
  await page.getByLabel('Логин').fill(username);
  await page.getByLabel('Пароль').fill(readFileSync(join(WORK, `${username}.password`), 'utf-8').trim());
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).not.toHaveURL(/\/login/);
  return page;
}

test('asset passport shows the approved dataset version and the file sha256 as its source', async ({ browser }) => {
  const page = await login(browser, 'pilot-analyst');
  await page.goto(`/workspace/infrastructure?${new URLSearchParams({ model: ids!.model_id, asset: ids!.db_component_id })}`);
  await expect(page.getByTestId('asset-name')).toHaveText('Synthetic dataset payment DB', { timeout: 30_000 });
  const source = page.getByTestId('asset-source');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('Внешний набор данных, одобренный для модели инфраструктуры');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('проверено');
  const sha = ids!.source_sha256;
  await expect(source.getByTestId('asset-source-sha')).toHaveText(`${sha.slice(0, 8)}…${sha.slice(-4)}`);
  await expect(source.getByTestId('asset-source-sha')).toHaveAttribute('title', sha);
  await expect(source.getByTestId('asset-source-other')).toHaveCount(0);
  await page.screenshot({ path: 'test-results/pilot-dataset-asset-source.png', fullPage: true });
});

test('dataset page: infrastructure_model approval apart from ML; revoked; ML-only version has none', async ({ browser }) => {
  const page = await login(browser, 'pilot-admin');
  await page.goto(`/console/risks/datasets?${new URLSearchParams({ asset: ids!.dataset_asset_id, version: ids!.dataset_version_id })}`);
  const card = page.getByTestId('infra-approval');
  await expect(card).toBeVisible({ timeout: 30_000 });
  await expect(card.getByTestId('infra-approval-stage')).toHaveText('Одобрение отозвано — новые импорты запрещены');
  await expect(card.getByTestId('infra-approval-active')).toHaveText('нет');
  await expect(card.getByTestId('infra-import')).toHaveCount(0);

  await page.goto(`/console/risks/datasets?${new URLSearchParams({ asset: ids!.ml_only_asset_id, version: ids!.ml_only_version_id })}`);
  const mlCard = page.getByTestId('infra-approval');
  await expect(mlCard).toBeVisible({ timeout: 30_000 });
  await expect(mlCard.getByTestId('infra-approval-stage')).toHaveText('Не отправлена на одобрение');
  await expect(mlCard.getByTestId('infra-approval-active')).toHaveText('нет');
  await expect(mlCard.getByTestId('infra-import')).toHaveCount(0);
  await expect(page.getByText('Утверждена двумя рецензентами').first()).toBeVisible(); // the ML review, unchanged
});
