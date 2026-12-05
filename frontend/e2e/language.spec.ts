import { expect, test, type Page } from '@playwright/test';
import { mockApi } from './mockApi';

// Переключатель языка RU / EN / KK в верхней панели: смена без перезагрузки, выбор
// сохраняется в браузере, сессия не теряется.

const CYRILLIC = /[А-Яа-яЁё]/;

async function login(pg: Page) {
  await pg.goto('/workspace');
  await expect(pg).toHaveURL(/\/login\?next=/);
  await pg.getByLabel('Логин').fill('a.kim');
  await pg.getByLabel('Пароль').fill('secret');
  await pg.getByRole('button', { name: 'Войти' }).click();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
}

test('язык интерфейса переключается и запоминается', async ({ page: pg }) => {
  await mockApi(pg);
  await login(pg);
  const sw = pg.getByRole('group', { name: 'Язык интерфейса' });
  await expect(sw.getByRole('button', { name: 'RU' })).toHaveAttribute('aria-pressed', 'true');
  await expect(pg.locator('html')).toHaveAttribute('lang', 'ru');

  // английский: каркас и навигация без кириллицы
  await sw.getByRole('button', { name: 'EN' }).click();
  await expect(pg.getByText('Server: available')).toBeVisible();
  await expect(pg.locator('html')).toHaveAttribute('lang', 'en');
  await expect(pg.getByRole('group', { name: 'Interface language' }).getByRole('button', { name: 'EN' })).toHaveAttribute('aria-pressed', 'true');
  expect(await pg.locator('aside.sidebar').innerText()).not.toMatch(CYRILLIC);

  // выбор переживает перезагрузку, сессия сохраняется
  await pg.reload();
  await expect(pg.getByText('Server: available')).toBeVisible();

  // казахский
  await pg.getByRole('group', { name: 'Interface language' }).getByRole('button', { name: 'KK' }).click();
  await expect(pg.getByText('Сервер: қолжетімді')).toBeVisible();
  await expect(pg.locator('html')).toHaveAttribute('lang', 'kk');

  // обратно на русский
  await pg.getByRole('group', { name: 'Интерфейс тілі' }).getByRole('button', { name: 'RU' }).click();
  await expect(pg.getByText('Сервер: доступен')).toBeVisible();
});

test('язык выбирается на экране входа и сохраняется после входа', async ({ page: pg }) => {
  await mockApi(pg);
  await pg.goto('/workspace');
  await expect(pg).toHaveURL(/\/login\?next=/);
  await pg.getByRole('group', { name: 'Язык интерфейса' }).getByRole('button', { name: 'EN' }).click();
  await expect(pg.locator('html')).toHaveAttribute('lang', 'en');
  await pg.getByLabel('Username').fill('a.kim');
  await pg.getByLabel('Password').fill('secret');
  await pg.getByRole('button', { name: 'Sign in' }).click();
  await expect(pg.getByText('Server: available')).toBeVisible();
  await expect(pg.getByRole('group', { name: 'Interface language' }).getByRole('button', { name: 'EN' })).toHaveAttribute('aria-pressed', 'true');
});

test('подписи подразделов консоли следуют за языком без перезагрузки', async ({ page: pg }) => {
  await mockApi(pg);
  await login(pg);
  await pg.goto('/console/infrastructure/models');
  await expect(pg.getByRole('navigation', { name: 'Подразделы: активы и модели' })).toBeVisible();
  await pg.getByRole('group', { name: 'Язык интерфейса' }).getByRole('button', { name: 'EN' }).click();
  await expect(pg.getByRole('navigation', { name: 'Subsections: assets and models' })).toBeVisible();
});
