// Обзор: производные только из подтверждённых серверных данных (реестр рисков, сводка рисков,
// модели инфраструктуры, сценарии, наборы мер защиты, запуски моделирования).
// Никаких вычисленных «индексов» и оценок: только счётчики и фильтры по полям API.

import type { ControlSetRead, ModelRead, RiskDashboard, RiskRead, RunRead, ScenarioVersionRead } from '../api/types';
import { BAND_LABEL, label, RISK_STATUS_LABEL } from './labels';

/** Источник данных: `undefined` — роль не может его читать или он ещё не загружен. */
export interface OverviewData {
  models?: ModelRead[];
  scenarios?: ScenarioVersionRead[];
  controlSets?: ControlSetRead[];
  runs?: RunRead[];
  runsTotal?: number;
  risks?: RiskRead[];
  dashboard?: RiskDashboard;
}

export type Severity = 'critical' | 'high' | 'medium';

export interface AttentionItem {
  key: string;
  severity: Severity;
  title: string;
  meta: string;
  to: string;
  /** Для сортировки внутри одного уровня: новее — выше. */
  at: string;
}

const SEVERITY_ORDER: Record<Severity, number> = { critical: 0, high: 1, medium: 2 };

/** Текущий уровень риска: после мер, если оценён остаточный риск, иначе до мер (как в сводке API). */
export function currentBand(r: RiskRead): string | null {
  return r.latest_residual_band ?? r.latest_inherent_band;
}

export function attentionItems(d: OverviewData, scenarioName: (id: string) => string): AttentionItem[] {
  const out: AttentionItem[] = [];

  if (d.dashboard && d.dashboard.overdue_actions > 0) {
    out.push({
      key: 'overdue-actions',
      severity: 'high',
      title: `Просрочены меры реагирования: ${d.dashboard.overdue_actions}`,
      meta: 'Срок выполнения прошёл, мера не завершена',
      to: '/risks',
      at: '9999',
    });
  }

  for (const r of d.risks ?? []) {
    const band = currentBand(r);
    if ((band === 'critical' || band === 'high') && r.open_action_count === 0) {
      out.push({
        key: `risk-noaction-${r.id}`,
        severity: band === 'critical' ? 'critical' : 'high',
        title: `${r.code} · ${r.title}`,
        meta: `Уровень ${label(BAND_LABEL, band)}, открытых мер реагирования нет`,
        to: '/risks',
        at: r.updated_at,
      });
    } else if (r.assessment_count === 0 && r.status !== 'closed') {
      out.push({
        key: `risk-unassessed-${r.id}`,
        severity: 'medium',
        title: `${r.code} · ${r.title}`,
        meta: `Риск не оценён · статус: ${label(RISK_STATUS_LABEL, r.status)}`,
        to: '/risks',
        at: r.updated_at,
      });
    }
  }

  for (const r of d.runs ?? []) {
    if (r.status !== 'failed') continue;
    out.push({
      key: `run-${r.id}`,
      severity: 'high',
      title: `Моделирование завершилось ошибкой: ${scenarioName(r.scenario_version_id)}`,
      meta: r.control_set_id ? 'Запуск с мерами защиты' : 'Запуск без мер защиты',
      to: `/simulation/runs/${r.id}`,
      at: r.updated_at,
    });
  }

  for (const m of d.models ?? []) {
    if (m.status !== 'validating') continue;
    out.push({
      key: `model-${m.id}`,
      severity: 'medium',
      title: `Модель ждёт решения о публикации: ${m.name} · v${m.version_no}`,
      meta: 'Проверка завершена, требуется решение администратора',
      to: `/infrastructure/models/${m.id}`,
      at: m.updated_at,
    });
  }

  return out.sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] || b.at.localeCompare(a.at));
}

export type StepState = 'done' | 'next' | 'open' | 'locked' | 'unknown';

export interface WorkflowStep {
  id: 'contour' | 'scenario' | 'run' | 'compare' | 'risk';
  title: string;
  purpose: string;
  /** Фактическое состояние по данным сервера; пусто, если данных нет. */
  fact: string | null;
  state: StepState;
  to: string;
  cta: string;
}

export interface StepAccess {
  contour: boolean;
  scenario: boolean;
  run: boolean;
  compare: boolean;
  risk: boolean;
}

const plural = (n: number, one: string, few: string, many: string) => {
  const n10 = n % 10;
  const n100 = n % 100;
  if (n10 === 1 && n100 !== 11) return one;
  if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return few;
  return many;
};
export const count = (n: number, one: string, few: string, many: string) => `${n} ${plural(n, one, few, many)}`;

/**
 * Рабочий путь из пяти шагов. «Готово» — только если сервер подтверждает наличие результата шага.
 * Первый незавершённый доступный шаг помечается как следующий.
 */
export function workflowSteps(d: OverviewData, access: StepAccess): WorkflowStep[] {
  const models = d.models;
  const published = models?.filter((m) => m.status === 'published').length;
  const scenarios = d.scenarios?.filter((s) => s.status === 'published').length;
  const completed = d.runs?.filter((r) => r.status === 'completed');
  const treated = completed?.filter((r) => r.control_set_id).length;
  const baseline = completed?.filter((r) => !r.control_set_id).length;
  const controlSets = d.controlSets?.filter((c) => c.status === 'published').length;
  const risks = d.dashboard?.total ?? d.risks?.length;

  const steps: Array<Omit<WorkflowStep, 'state'> & { done: boolean | undefined; allowed: boolean }> = [
    {
      id: 'contour',
      title: 'Описать контур',
      purpose: 'Активы, связи между ними и их критичность — цифровая модель инфраструктуры.',
      allowed: access.contour,
      done: published === undefined ? undefined : published > 0,
      fact: models === undefined ? null : models.length === 0 ? 'Моделей пока нет' : `Опубликовано: ${published} из ${count(models.length, 'версии', 'версий', 'версий')}`,
      to: '/infrastructure/models',
      cta: 'Модели инфраструктуры',
    },
    {
      id: 'scenario',
      title: 'Выбрать сценарий',
      purpose: 'Какую атаку проверяем: откуда начинается и как распространяется.',
      allowed: access.scenario,
      done: scenarios === undefined ? undefined : scenarios > 0,
      fact: scenarios === undefined ? null : scenarios ? `Готово к запуску: ${count(scenarios, 'сценарий', 'сценария', 'сценариев')}` : 'Опубликованных сценариев нет',
      to: '/simulation/scenarios',
      cta: 'Сценарии',
    },
    {
      id: 'run',
      title: 'Запустить моделирование',
      purpose: 'Расчёт последствий атаки на модели — без воздействия на рабочие системы.',
      allowed: access.run,
      done: completed === undefined ? undefined : completed.length > 0,
      fact: completed === undefined ? null : completed.length ? `Завершено: ${count(completed.length, 'запуск', 'запуска', 'запусков')}` : 'Завершённых запусков нет',
      to: '/simulation',
      cta: 'Новый запуск',
    },
    {
      id: 'compare',
      title: 'Сравнить меры защиты',
      purpose: 'Тот же сценарий без мер и с мерами защиты: насколько снижаются последствия.',
      allowed: access.compare,
      done: treated === undefined || baseline === undefined ? undefined : treated > 0 && baseline > 0,
      fact:
        treated === undefined
          ? null
          : `С мерами защиты: ${count(treated, 'запуск', 'запуска', 'запусков')}${controlSets === undefined ? '' : ` · наборов мер: ${controlSets}`}`,
      to: '/simulation/compare',
      cta: 'Сравнение',
    },
    {
      id: 'risk',
      title: 'Перевести в риск и план',
      purpose: 'Оценка риска до и после мер, ответственные и сроки реагирования.',
      allowed: access.risk,
      done: risks === undefined ? undefined : risks > 0,
      fact:
        risks === undefined
          ? null
          : risks
            ? `В реестре: ${count(risks, 'риск', 'риска', 'рисков')}${d.dashboard ? ` · открытых мер: ${d.dashboard.open_actions}` : ''}`
            : 'Реестр рисков пуст',
      to: '/risks',
      cta: 'Реестр рисков',
    },
  ];

  let nextMarked = false;
  return steps.map(({ done, allowed, ...s }) => {
    let state: StepState;
    if (!allowed) state = 'locked';
    else if (done === undefined) state = 'unknown';
    else if (done) state = 'done';
    else if (!nextMarked) {
      state = 'next';
      nextMarked = true;
    } else state = 'open';
    return { ...s, state };
  });
}

/** Распределение рисков по уровням из сводки API; «не оценены» — остаток от общего числа. */
export function bandBreakdown(dashboard: RiskDashboard): Array<{ band: string; label: string; count: number }> {
  const order = ['critical', 'high', 'medium', 'low'];
  const rows = order.map((b) => ({ band: b, label: label(BAND_LABEL, b), count: dashboard.by_band[b] ?? 0 }));
  for (const [b, n] of Object.entries(dashboard.by_band)) if (!order.includes(b)) rows.push({ band: b, label: b, count: n });
  const assessed = rows.reduce((a, r) => a + r.count, 0);
  if (dashboard.total > assessed) rows.push({ band: 'unassessed', label: 'не оценены', count: dashboard.total - assessed });
  return rows;
}
