import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Browser, type Page } from '@playwright/test';

// V14.6 acceptance: external dataset approval workflow in a real browser against the real backend.
// Upload -> validate -> provenance -> submit -> first approval -> second approval -> training eligibility.
// Synthetic CSV only. No page.route / mockApi: every request reaches uvicorn + PostgreSQL 17.

const WORK = process.env.AEGIS_E2E_WORK ?? '';
const password = (user: string) => readFileSync(join(WORK, `${user}.password`), 'utf-8').trim();

const CSV = ['component_ref,zone,load_ratio,latency_ms,patch_lag_days,incident']
  .concat(Array.from({ length: 60 }, (_, i) => `cmp-${String(i % 20).padStart(2, '0')},${['core', 'edge', 'dmz', 'backup'][i % 4]},${(0.1 + (i % 9) / 10).toFixed(2)},${20 + i * 3},${i % 40},${((i * 2654435761) >>> 7) % 5 === 0 ? 1 : 0}`))
  .join('\n') + '\n';

async function login(browser: Browser, username: string): Promise<Page> {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto('/login');
  await page.getByLabel('Логин').fill(username);
  await page.getByLabel('Пароль').fill(password(username));
  await page.getByRole('button', { name: 'Войти' }).click();
  await expect(page).not.toHaveURL(/\/login/);
  return page;
}

async function decide(page: Page, rationale: string, expectedToast: RegExp) {
  await page.getByRole('button', { name: 'Одобрить', exact: true }).click();
  await page.locator('#review-rationale').fill(rationale);
  await page.getByRole('button', { name: 'Одобрить', exact: true }).last().click();
  await expect(page.getByText(expectedToast).first()).toBeVisible();
}

test('approval workflow with two independent admins on the real backend', async ({ browser }) => {
  const uploader = await login(browser, 'e2e-uploader');
  const stamp = Date.now();
  const name = `e2e-synthetic-${stamp}`;

  // 1. upload -> quarantine
  await uploader.goto('/console/risks/datasets');
  await uploader.getByLabel('Файл датасета').setInputFiles({ name: `${name}.csv`, mimeType: 'text/csv', buffer: Buffer.from(CSV, 'utf-8') });
  await uploader.getByRole('button', { name: 'Загрузить в карантин' }).click();
  await expect(uploader).toHaveURL(/asset=/);
  await expect(uploader.getByText(`${name}.csv`).first()).toBeVisible();

  // 2. validate + profile (async job on the backend)
  await uploader.getByLabel('Название датасета').fill(name);
  await uploader.getByLabel('Целевая колонка (target)').fill('incident');
  await uploader.getByRole('button', { name: 'Запустить проверку' }).click();
  const versionRow = uploader.getByRole('row').filter({ has: uploader.locator('strong', { hasText: /^v1$/ }) }).first();
  await expect(versionRow).toBeVisible({ timeout: 90_000 });
  await versionRow.click();
  await expect(uploader).toHaveURL(/version=/);
  const versionUrl = uploader.url();

  // 3. provenance (purpose includes model_training so that eligibility can become true)
  await uploader.getByLabel('Владелец источника').fill('Synthetic E2E generator');
  await uploader.getByLabel('Лицензия или условия использования').fill('Synthetic data, internal E2E use only');
  await uploader.getByLabel('Обучение моделей').check();
  await uploader.getByLabel('Хранить до (необязательно)').fill('2027-12-31'); // policy.retention_missing otherwise
  await uploader.getByRole('button', { name: 'Записать provenance' }).click();
  await expect(uploader.getByText('Provenance записан').first()).toBeVisible();

  // 3b. open findings block submission (policy); only an Admin may resolve them (RBAC)
  await expect(uploader.getByRole('button', { name: 'Решение' })).toHaveCount(0); // Analyst cannot resolve
  const r0 = await login(browser, 'e2e-reviewer-1');
  await r0.goto(versionUrl);
  await expect(r0.getByRole('heading', { name: 'Находки приватности' })).toBeVisible();
  for (let guard = 0; guard < 10 && (await r0.getByRole('button', { name: 'Решение' }).count()) > 0; guard++) {
    await r0.getByRole('button', { name: 'Решение' }).first().click();
    await r0.locator('#res-rationale').fill('Synthetic E2E data: finding reviewed, accepted by admin');
    await r0.getByRole('button', { name: 'Записать решение' }).click();
    await expect(r0.getByText('Решение записано').first()).toBeVisible();
  }
  await uploader.reload();

  // 4. submit for review; uploader must NOT be able to approve own submission
  await uploader.getByRole('button', { name: 'Отправить на рассмотрение' }).click();
  await uploader.getByRole('button', { name: 'Отправить', exact: true }).click();
  await expect(uploader.getByText('Версия отправлена на рассмотрение').first()).toBeVisible();
  await expect(uploader.getByRole('button', { name: 'Одобрить', exact: true })).toHaveCount(0); // Analyst has no approve permission

  // 5. first approval (Admin 1)
  const r1 = await login(browser, 'e2e-reviewer-1');
  await r1.goto(versionUrl);
  await expect(r1.getByText('Одобрений').first()).toBeVisible();
  await decide(r1, 'First independent reviewer: synthetic data verified', /Одобрение записано/);
  await expect(r1.getByText('Получено первое одобрение')).toBeVisible();
  // the same admin cannot vote twice
  await expect(r1.getByRole('button', { name: 'Одобрить', exact: true })).toBeDisabled();

  // 6. second approval (Admin 2) -> approved, immutable
  const r2 = await login(browser, 'e2e-reviewer-2');
  await r2.goto(versionUrl);
  await decide(r2, 'Second independent reviewer: synthetic data verified', /Версия утверждена/);
  await expect(r2.getByText('Версия утверждена двумя независимыми рецензентами')).toBeVisible();

  // 7. training eligibility: UI field + the dedicated backend endpoint (real policy in PostgreSQL)
  await uploader.reload();
  await expect(uploader.getByText('Пригодность для обучения').first()).toBeVisible();
  const versionId = new URL(versionUrl).searchParams.get('version');
  const res = await r2.request.get(`/api/v1/ml/external-training/dataset-versions/${versionId}/training-eligibility`);
  expect(res.status()).toBe(200);
  const elig = await res.json();
  console.log('training-eligibility:', JSON.stringify({ eligible: elig.eligible, blockers: elig.blockers, rule_version: elig.rule_version, training_enabled: elig.training_enabled }));
  expect(elig.training_enabled).toBe(false); // external training stays disabled regardless of approval
  expect(elig.blockers).toEqual([]);
  expect(elig.eligible).toBe(true); // approved + model_training purpose + retention + profiled target
  const ver = await (await r2.request.get(`/api/v1/ml/external-datasets/versions/${versionId}`)).json();
  expect(ver.status).toBe('approved');
  expect(ver.training_eligible).toBe(elig.eligible); // UI/versions field agrees with the eligibility endpoint

  // approved version no longer offers decisions
  await expect(r2.getByRole('button', { name: 'Одобрить', exact: true })).toBeDisabled();
});
