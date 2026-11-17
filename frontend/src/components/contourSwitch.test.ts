// Переключатель контуров и главная консоли для пользователя, которому недоступен ни один раздел
// консоли. С текущей матрицей backend такой роли нет (модели и возможности системы читает любой
// вошедший пользователь), поэтому состояние проверяется здесь: can(...) всегда ложно.

import { createElement as h, type ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const auth = vi.hoisted(() => ({ allow: false }));
vi.mock('../auth/AuthProvider', () => ({ useAuth: () => ({ can: () => auth.allow }) }));

import { ConsoleHomePage } from '../pages/ConsoleHomePage';
import { ContourSwitch } from './Shell';

const render = (el: ReactElement, at: string) => renderToStaticMarkup(h(MemoryRouter, { initialEntries: [at] }, el));

describe('контуры без доступа к консоли', () => {
  beforeEach(() => {
    auth.allow = false;
  });

  it('в рабочей панели — только текущий пункт «Рабочая панель», ссылки в консоль нет', () => {
    const html = render(h(ContourSwitch, { current: 'workspace' }), '/workspace');
    expect(html).toContain('href="/workspace"');
    expect(html).toContain('Рабочая панель');
    expect(html).not.toContain('Техническая консоль');
    expect(html).not.toContain('href="/console"');
  });

  it('на /console (закладка, старый или прямой адрес) остаётся видимая ссылка «Рабочая панель»', () => {
    const html = render(h(ContourSwitch, { current: 'console' }), '/console');
    expect(html).toMatch(/<a[^>]*href="\/workspace"[^>]*>.*Рабочая панель/);
    // текущий контур отмечен, но не ссылкой в недоступную консоль
    expect(html).toContain('Техническая консоль');
    expect(html).not.toContain('href="/console"');
  });

  it('пустая главная консоли предлагает вернуться в рабочую панель', () => {
    const html = render(h(ConsoleHomePage), '/console');
    expect(html).toContain('Вашей роли не доступен ни один модуль консоли.');
    expect(html).toMatch(/<a[^>]*href="\/workspace"[^>]*>Вернуться в рабочую панель<\/a>/);
  });

  it('при доступной консоли — обе ссылки, как раньше', () => {
    auth.allow = true;
    const html = render(h(ContourSwitch, { current: 'workspace' }), '/workspace');
    expect(html).toContain('href="/workspace"');
    expect(html).toContain('href="/console"');
  });
});
