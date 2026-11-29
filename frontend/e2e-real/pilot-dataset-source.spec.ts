import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';

// Issue #83 in a real browser against the real backend (scripts/run_pilot_chain_real_stack.sh): the model
// comes from scripts/pilot_dataset_chain_e2e.py (pilot-dataset.json), built from a synthetic CSV by the account granted
// the use for infrastructure_model; nothing is mocked.
//  - Workspace asset passport: «Источник» = the approved external dataset, with the file sha256;
//  - console dataset page: the six server checks pass; the import button is offered to the granted account
//    (pilot-admin, right bound to its id) and not to an ordinary Admin (pilot-admin2).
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

test('asset passport shows the dataset version and the file sha256 as its source', async ({ browser }) => {
  const page = await login(browser, 'pilot-analyst');
  await page.goto(`/workspace/infrastructure?${new URLSearchParams({ model: ids!.model_id, asset: ids!.db_component_id })}`);
  await expect(page.getByTestId('asset-name')).toHaveText('Synthetic dataset payment DB', { timeout: 30_000 });
  const source = page.getByTestId('asset-source');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('Внешний набор данных, проверенный для модели инфраструктуры');
  await expect(source.getByTestId('asset-source-dataset')).toContainText('проверено');
  const sha = ids!.source_sha256;
  await expect(source.getByTestId('asset-source-sha')).toHaveText(`${sha.slice(0, 8)}…${sha.slice(-4)}`);
  await expect(source.getByTestId('asset-source-sha')).toHaveAttribute('title', sha);
  await expect(source.getByTestId('asset-source-other')).toHaveCount(0);
  await page.screenshot({ path: 'test-results/pilot-dataset-asset-source.png', fullPage: true });
});

test('dataset page: readiness checks; the import is offered only to the granted account', async ({ browser }) => {
  const url = `/console/risks/datasets?${new URLSearchParams({ asset: ids!.dataset_asset_id, version: ids!.dataset_version_id })}`;
  const granted = await login(browser, 'pilot-admin');
  await granted.goto(url);
  const card = granted.getByTestId('infra-readiness');
  await expect(card).toBeVisible({ timeout: 30_000 });
  for (const code of ['schema', 'file_sha256', 'provenance', 'usage_rights', 'privacy_findings', 'organization']) {
    await expect(card.getByTestId(`infra-check-${code}`)).toHaveAttribute('data-passed', 'true');
  }
  await expect(card.getByTestId('infra-import')).toBeVisible();

  const ordinary = await login(browser, 'pilot-admin2');
  await ordinary.goto(url);
  const other = ordinary.getByTestId('infra-readiness');
  await expect(other).toBeVisible({ timeout: 30_000 });
  await expect(other.getByTestId('infra-readiness-not-granted')).toBeVisible();
  await expect(other.getByTestId('infra-import')).toHaveCount(0);
  await ordinary.screenshot({ path: 'test-results/pilot-dataset-readiness-ordinary-admin.png', fullPage: true });
});
