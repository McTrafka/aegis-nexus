// Информационная архитектура приложения: разделы верхнего уровня и их подразделы.
// Единственный источник подписей навигации для боковой панели, верхней строки и
// навигации внутри разделов. URL не меняются — старые ссылки продолжают работать.
//
// `requires` — операции API, хотя бы одна из которых должна быть разрешена роли
// (по матрице backend, contract/permissions.json). Если роль не может прочитать данные
// раздела, ссылка на него не показывается; прямой URL по-прежнему защищён сервером.

import type { Operation } from './auth/rbac';
import type { IconName } from './components/Icon';

export interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  requires?: Operation[];
}

export interface NavSection {
  id: 'overview' | 'assets' | 'simulation' | 'risks' | 'settings';
  to: string;
  label: string;
  /** Назначение раздела одной фразой — показывается под названием. */
  description: string;
  icon: IconName;
  end?: boolean;
  requires?: Operation[];
  items?: NavItem[];
}

export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'overview',
    to: '/',
    label: 'Обзор',
    description: 'Состояние и приоритеты',
    icon: 'home',
    end: true,
  },
  {
    id: 'assets',
    to: '/infrastructure',
    label: 'Активы и модели',
    description: 'Карта, модели, импорт',
    icon: 'layers',
    items: [
      { to: '/infrastructure', label: 'Карта активов', end: true },
      { to: '/infrastructure/models', label: 'Модели инфраструктуры' },
      { to: '/infrastructure/import', label: 'Импорт', requires: ['POST /api/v1/imports'] },
    ],
  },
  {
    id: 'simulation',
    to: '/simulation',
    label: 'Моделирование атак',
    description: 'Сценарии, запуски, сравнение',
    icon: 'target',
    requires: ['GET /api/v1/scenarios', 'GET /api/v1/simulation-runs'],
    items: [
      { to: '/simulation', label: 'Новый запуск', end: true, requires: ['GET /api/v1/scenarios'] },
      { to: '/simulation/runs', label: 'Запуски', requires: ['GET /api/v1/simulation-runs'] },
      { to: '/simulation/compare', label: 'Сравнение с мерами защиты', requires: ['POST /api/v1/simulation-comparisons'] },
      { to: '/simulation/scenarios', label: 'Сценарии', requires: ['GET /api/v1/scenarios'] },
      { to: '/simulation/parameters', label: 'Параметры моделирования', requires: ['GET /api/v1/parameter-sets'] },
      { to: '/simulation/controls', label: 'Меры защиты', requires: ['GET /api/v1/control-sets'] },
    ],
  },
  {
    id: 'risks',
    to: '/risks',
    label: 'Риски и реагирование',
    description: 'Оценки и меры защиты',
    icon: 'shield',
    requires: ['GET /api/v1/risks'],
    items: [
      { to: '/risks', label: 'Реестр рисков', end: true, requires: ['GET /api/v1/risks'] },
      { to: '/risks/datasets', label: 'Внешние данные', requires: ['GET /api/v1/ml/external-datasets/uploads'] },
    ],
  },
  {
    id: 'settings',
    to: '/settings',
    label: 'Настройки',
    description: 'Система и доступ',
    icon: 'settings',
  },
];

type Can = (op: Operation) => boolean;

/** Доступно ли роли: без `requires` — всем аутентифицированным, иначе хотя бы одна операция. */
export function allowed(item: { requires?: Operation[] }, can: Can): boolean {
  return !item.requires?.length || item.requires.some((op) => can(op));
}

export function visibleSections(can: Can): NavSection[] {
  return NAV_SECTIONS.filter((s) => allowed(s, can));
}

export function visibleItems(section: NavSection, can: Can): NavItem[] {
  return (section.items ?? []).filter((i) => allowed(i, can));
}

/** Раздел для текущего пути (самый длинный совпадающий префикс); неизвестный путь — без раздела. */
export function sectionForPath(pathname: string): NavSection | undefined {
  if (pathname === '/' || pathname === '') return NAV_SECTIONS[0];
  const hit = NAV_SECTIONS.filter((s) => s.to !== '/' && (pathname === s.to || pathname.startsWith(`${s.to}/`)));
  return hit.sort((a, b) => b.to.length - a.to.length)[0];
}

export function section(id: NavSection['id']): NavSection {
  return NAV_SECTIONS.find((s) => s.id === id)!;
}
