// Информационная архитектура: две независимые декларации навигации — Рабочая панель
// (WORKSPACE_NAV) и Техническая консоль (CONSOLE_NAV). Общие только типы и функции
// RBAC-фильтрации. Адреса берутся из src/routes.ts.
//
// `requires` — операции API, хотя бы одна из которых должна быть разрешена роли
// (по матрице backend, contract/permissions.json, через can(...)). Если роль не может
// прочитать данные раздела, ссылка на него не показывается; прямой URL по-прежнему
// защищён сервером (HTTP 403).

import type { Operation } from './auth/rbac';
import type { IconName } from './components/Icon';
import { contourForPath, ROUTES, type Contour } from './routes';

export interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  requires?: Operation[];
}

export interface NavSection {
  id: string;
  to: string;
  label: string;
  /** Назначение раздела одной фразой — показывается под названием. */
  description: string;
  icon: IconName;
  end?: boolean;
  requires?: Operation[];
  items?: NavItem[];
}

/** Рабочая панель: только реально работающие страницы (обзор, инфраструктура, запуск моделирования, риски). */
export const WORKSPACE_NAV: NavSection[] = [
  {
    id: 'overview',
    to: ROUTES.workspace,
    label: 'Обзор',
    description: 'Состояние и приоритеты',
    icon: 'home',
    end: true,
  },
  {
    id: 'infrastructure',
    to: ROUTES.workspaceInfrastructure,
    label: 'Инфраструктура',
    description: 'Цифровая модель и связи',
    icon: 'layers',
    // список моделей доступен любой роли; состав опубликованной модели — по объектным правилам backend
    requires: ['GET /api/v1/models'],
  },
  {
    id: 'new-run',
    to: ROUTES.workspaceNewRun,
    label: 'Новый запуск',
    description: 'Безопасное моделирование атаки',
    icon: 'play',
    end: true,
    // раздел — мастер запуска; без права на запуск ссылка не показывается (страница объясняет почему)
    requires: ['POST /api/v1/simulation-runs'],
  },
  {
    id: 'risks',
    to: ROUTES.workspaceRisks,
    label: 'Риски',
    description: 'Оценки и меры реагирования',
    icon: 'shield',
    // список и карточка читают реестр рисков; без права чтения ссылка не показывается
    requires: ['GET /api/v1/risks'],
  },
];

/** Техническая консоль: существующие технические страницы. */
export const CONSOLE_NAV: NavSection[] = [
  {
    id: 'home',
    to: ROUTES.console,
    label: 'Модули',
    description: 'Каталог консоли',
    icon: 'building',
    end: true,
  },
  {
    id: 'assets',
    to: ROUTES.infrastructure,
    label: 'Инфраструктура и модели',
    description: 'Карта, модели, импорт',
    icon: 'layers',
    requires: ['GET /api/v1/models'],
    items: [
      { to: ROUTES.infrastructure, label: 'Карта активов', end: true, requires: ['GET /api/v1/models'] },
      { to: ROUTES.models, label: 'Модели инфраструктуры', requires: ['GET /api/v1/models'] },
      { to: ROUTES.import, label: 'Импорт', requires: ['POST /api/v1/imports'] },
    ],
  },
  {
    id: 'simulation',
    to: ROUTES.simulation,
    label: 'Моделирование',
    description: 'Сценарии, запуски, сравнение',
    icon: 'target',
    requires: ['GET /api/v1/scenarios', 'GET /api/v1/simulation-runs'],
    items: [
      { to: ROUTES.simulation, label: 'Новый запуск', end: true, requires: ['GET /api/v1/scenarios'] },
      { to: ROUTES.runs, label: 'Запуски', requires: ['GET /api/v1/simulation-runs'] },
      { to: ROUTES.compare, label: 'Сравнение с мерами защиты', requires: ['POST /api/v1/simulation-comparisons'] },
      { to: ROUTES.scenarios, label: 'Сценарии', requires: ['GET /api/v1/scenarios'] },
      { to: ROUTES.parameters, label: 'Параметры моделирования', requires: ['GET /api/v1/parameter-sets'] },
      { to: ROUTES.controls, label: 'Меры защиты', requires: ['GET /api/v1/control-sets'] },
    ],
  },
  {
    id: 'risks',
    to: ROUTES.risks,
    label: 'Риски и реагирование',
    description: 'Реестр рисков, данные для ML',
    icon: 'shield',
    requires: ['GET /api/v1/risks', 'GET /api/v1/ml/external-datasets/uploads'],
    items: [
      { to: ROUTES.risks, label: 'Реестр рисков', end: true, requires: ['GET /api/v1/risks'] },
      { to: ROUTES.datasets, label: 'Внешние данные', requires: ['GET /api/v1/ml/external-datasets/uploads'] },
    ],
  },
  {
    id: 'settings',
    to: ROUTES.settings,
    label: 'Система',
    description: 'Состояние, версии, доступ',
    icon: 'settings',
    requires: ['GET /api/v1/simulation-capabilities'],
  },
];

export interface ConsoleModule {
  id: 'assets' | 'simulation' | 'risks' | 'data' | 'system';
  title: string;
  description: string;
  icon: IconName;
  items: NavItem[];
}

/** Пункт консоли по адресу — модули каталога ссылаются только на существующие пункты CONSOLE_NAV. */
function consoleItem(to: string, label?: string): NavItem {
  for (const s of CONSOLE_NAV) {
    const hit = s.items?.find((i) => i.to === to) ?? (s.to === to && !s.items ? { to: s.to, label: s.label, requires: s.requires } : undefined);
    if (hit) return label ? { ...hit, label } : hit;
  }
  throw new Error(`console nav item not found: ${to}`);
}

/** Каталог главной страницы консоли: модули по задачам, без пересечений, покрывает все страницы. */
export const CONSOLE_MODULES: ConsoleModule[] = [
  {
    id: 'assets',
    title: 'Инфраструктура и модели',
    description: 'Цифровая модель инфраструктуры: активы, связи, версии и публикация, импорт из файлов.',
    icon: 'layers',
    items: [consoleItem(ROUTES.infrastructure), consoleItem(ROUTES.models), consoleItem(ROUTES.import, 'Импорт инфраструктуры')],
  },
  {
    id: 'simulation',
    title: 'Моделирование',
    description: 'Сценарии атак, параметры, меры защиты, запуски и сравнение результатов.',
    icon: 'target',
    items: [ROUTES.simulation, ROUTES.runs, ROUTES.compare, ROUTES.scenarios, ROUTES.parameters, ROUTES.controls].map((to) => consoleItem(to)),
  },
  {
    id: 'risks',
    title: 'Риски и реагирование',
    description: 'Реестр рисков, оценки до и после мер, меры реагирования и сроки.',
    icon: 'shield',
    items: [consoleItem(ROUTES.risks)],
  },
  {
    id: 'data',
    title: 'Данные и ML',
    description: 'Внешние датасеты: загрузка, проверка, согласование и подготовка для локального ML.',
    icon: 'database',
    items: [consoleItem(ROUTES.datasets, 'Внешние данные')],
  },
  {
    id: 'system',
    title: 'Система',
    description: 'Состояние сервера, версии API и контракта, возможности моделирования и ML, роль пользователя.',
    icon: 'settings',
    items: [consoleItem(ROUTES.settings, 'Системные настройки')],
  },
];

type Can = (op: Operation) => boolean;

/** Доступно ли роли: без `requires` — всем аутентифицированным, иначе хотя бы одна операция. */
export function allowed(item: { requires?: Operation[] }, can: Can): boolean {
  return !item.requires?.length || item.requires.some((op) => can(op));
}

export function visibleSections(sections: NavSection[], can: Can): NavSection[] {
  return sections.filter((s) => allowed(s, can));
}

export function visibleItems(section: NavSection, can: Can): NavItem[] {
  return (section.items ?? []).filter((i) => allowed(i, can));
}

/** Модули каталога консоли с разрешёнными подразделами; модуль без доступных подразделов скрыт. */
export function visibleModules(can: Can): ConsoleModule[] {
  return CONSOLE_MODULES.map((m) => ({ ...m, items: m.items.filter((i) => allowed(i, can)) })).filter((m) => m.items.length > 0);
}

/** Переход в консоль показывается, только если роли доступен хотя бы один её раздел (кроме каталога). */
export function consoleAvailable(can: Can): boolean {
  return visibleSections(CONSOLE_NAV, can).some((s) => s.id !== 'home');
}

export const CONTOUR: Record<Contour, { title: string; label: string; home: string; nav: NavSection[] }> = {
  workspace: { title: 'AEGIS NEXUS', label: 'Рабочая панель', home: ROUTES.workspace, nav: WORKSPACE_NAV },
  console: { title: 'AEGIS Console', label: 'Техническая консоль', home: ROUTES.console, nav: CONSOLE_NAV },
};

const under = (pathname: string, to: string) => pathname === to || pathname.startsWith(`${to}/`);

/** Раздел для пути в навигации контура (самый длинный совпадающий префикс). */
export function sectionForPath(sections: NavSection[], pathname: string): NavSection | undefined {
  return sections.filter((s) => (s.end ? pathname === s.to : under(pathname, s.to))).sort((a, b) => b.to.length - a.to.length)[0];
}

export interface Crumb {
  label: string;
  to?: string;
}

/**
 * Хлебные крошки: контур → раздел → подраздел. Крошка текущей страницы — без ссылки; на
 * вложенной странице (например, карточке запуска) последняя крошка ведёт к списку.
 * Подраздел, совпадающий с адресом раздела, не повторяется.
 */
export function breadcrumbs(pathname: string): Crumb[] {
  const contour = contourForPath(pathname);
  if (!contour) return [];
  const c = CONTOUR[contour];
  const out: Crumb[] = [{ label: c.label, to: c.home }];
  const sec = sectionForPath(c.nav, pathname);
  if (sec && sec.to !== c.home) {
    out.push({ label: sec.label, to: sec.to });
    const item = (sec.items ?? [])
      .filter((i) => i.to !== sec.to && under(pathname, i.to))
      .sort((a, b) => b.to.length - a.to.length)[0];
    if (item) out.push({ label: item.label, to: item.to });
  }
  return out.map((c) => (c.to === pathname ? { label: c.label } : c));
}

/** Раздел консоли по id — источник подразделов для навигации внутри технических страниц. */
export function section(id: string): NavSection {
  const s = CONSOLE_NAV.find((x) => x.id === id);
  if (!s) throw new Error(`console section not found: ${id}`);
  return s;
}

export const APP_TITLE = 'AEGIS NEXUS';

/** Заголовок вкладки: «<Раздел> · AEGIS NEXUS»; для вложенных страниц — «<Подраздел> · <Раздел> · …». */
export function pageTitle(pathname: string, detail?: string | null): string {
  const crumbs = breadcrumbs(pathname);
  if (!crumbs.length) return APP_TITLE;
  const labels = crumbs.length > 1 ? crumbs.slice(1) : crumbs;
  const base = `${[...labels].reverse().map((c) => c.label).join(' · ')} · ${APP_TITLE}`;
  return detail ? `${detail} · ${base}` : base;
}
