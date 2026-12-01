// Обзор: что такое AEGIS, что требует внимания и какой следующий шаг.
// Только подтверждённые серверные данные; запросы, запрещённые роли, не выполняются.

import { Link } from 'react-router';
import { ROUTES, workspaceUrl } from '../routes';
import { useControlSets, useModels, useRiskDashboard, useRisks, useRuns, useScenarios } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed, type Operation } from '../auth/rbac';
import { Kpi } from '../components/blocks';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon, type IconName } from '../components/Icon';
import { Card, DateTime, EmptyState, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { label, roleLabel, RUN_STATUS_LABEL } from '../lib/labels';
import { activeBandBreakdown, attentionItems, bandBreakdown, count, SOURCE_LABEL, TO_CONSOLE, workflowSteps, type Severity, type SourceId, type StepState, type WorkflowStep } from '../lib/overview';

const ATTENTION_LIMIT = 6;

const ToConsole = () => <span className="to-console">{TO_CONSOLE}</span>;

const SEVERITY: Record<Severity, { icon: IconName; tone: string; text: string }> = {
  critical: { icon: 'alert', tone: 'coral', text: 'Критично' },
  high: { icon: 'alert', tone: 'amber', text: 'Важно' },
  medium: { icon: 'clock', tone: 'steel', text: 'К сведению' },
};

const STEP_STATE: Record<StepState, string> = {
  done: 'Выполнено',
  next: 'Следующий шаг',
  open: 'Не начато',
  locked: 'Недоступно вашей роли',
  unknown: 'Загрузка…',
  error: 'Нет данных',
};

/** Операции, по которым определяется, может ли роль выполнять шаг рабочего пути. */
const STEP_OPERATION: Record<WorkflowStep['id'], Operation> = {
  contour: 'GET /api/v1/models',
  scenario: 'GET /api/v1/scenarios',
  run: 'GET /api/v1/simulation-runs',
  compare: 'POST /api/v1/simulation-comparisons',
  risk: 'GET /api/v1/risks',
};

function Workflow({ steps, onRetry }: { steps: WorkflowStep[]; onRetry: (sources: SourceId[]) => void }) {
  return (
    <ol className="workflow">
      {steps.map((s, i) => (
        <li key={s.id} className={`workflow__step workflow__step--${s.state}`} aria-current={s.state === 'next' ? 'step' : undefined}>
          <span className="workflow__num" aria-hidden="true">{s.state === 'done' ? <Icon name="check" size={18} /> : i + 1}</span>
          <div className="workflow__body">
            <div className="workflow__head">
              <h3 className="workflow__title">{s.title}</h3>
              <span className="workflow__state">{STEP_STATE[s.state]}</span>
            </div>
            <p className="workflow__purpose">{s.purpose}</p>
            {s.state === 'locked' ? (
              <p className="workflow__fact">Выполняют: {rolesAllowed(STEP_OPERATION[s.id]).map(roleLabel).join(', ') || '—'}</p>
            ) : (
              <div className="workflow__foot">
                {s.fact ? <span className="workflow__fact">{s.fact}</span> : s.state === 'unknown' ? <Spinner inline label="" /> : null}
                {s.failed.length > 0 && (
                  <span className="workflow__error" role="status">
                    Не удалось загрузить: {s.failed.map((src) => SOURCE_LABEL[src]).join(', ')}
                    <button type="button" className="btn btn--sm btn--ghost" onClick={() => onRetry(s.failed)}>
                      Повторить
                    </button>
                  </span>
                )}
                <Link to={s.to} className={`btn btn--sm ${s.state === 'next' ? 'btn--accent' : 'btn--ghost'}`}>
                  {s.cta} {s.console && <ToConsole />} <Icon name="chevronRight" size={16} />
                </Link>
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

export function OverviewPage() {
  const { can } = useAuth();
  const canRuns = can('GET /api/v1/simulation-runs');
  const canScenarios = can('GET /api/v1/scenarios');
  const canControls = can('GET /api/v1/control-sets');
  const canRisks = can('GET /api/v1/risks');
  const canDashboard = can('GET /api/v1/risk-dashboard');

  const models = useModels();
  const runs = useRuns(0, canRuns);
  const scenarios = useScenarios(canScenarios);
  const controls = useControlSets(canControls);
  const risks = useRisks(canRisks);
  const dashboard = useRiskDashboard(canDashboard);
  // уровни активных рисков из списка (как на странице «Риски»); без списка — сводка сервера
  const bands = risks.data ? activeBandBreakdown(risks.data.items) : dashboard.data ? { rows: bandBreakdown(dashboard.data), total: dashboard.data.total } : null;

  const scenarioById = new Map((scenarios.data?.items ?? []).map((s) => [s.version_id, s] as const));
  const scenarioName = (id: string) => {
    const s = scenarioById.get(id);
    return s ? `${s.name} · v${s.version_no}` : 'сценарий';
  };

  const data = {
    models: models.data?.items,
    scenarios: scenarios.data?.items,
    controlSets: controls.data?.items,
    runs: runs.data?.items,
    runsTotal: runs.data?.total,
    risks: risks.data?.items,
    dashboard: dashboard.data,
  };
  const attention = attentionItems(data, scenarioName, { riskCard: can('GET /api/v1/risks/{risk_id}') });

  const modelItems = models.data?.items ?? [];
  const publishedModels = modelItems.filter((m) => m.status === 'published').length;
  const validatingModels = modelItems.filter((m) => m.status === 'validating').length;
  const runItems = runs.data?.items ?? [];
  const activeRuns = runItems.filter((r) => r.status === 'queued' || r.status === 'running' || r.status === 'cancel_requested').length;
  const failedRuns = runItems.filter((r) => r.status === 'failed').length;
  const recentRuns = [...runItems].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5);

  // Все источники обзора, которые роль действительно запрашивает
  const allSources = [
    { id: 'risks', enabled: canRisks, q: risks },
    { id: 'dashboard', enabled: canDashboard, q: dashboard },
    { id: 'runs', enabled: canRuns, q: runs },
    { id: 'models', enabled: true, q: models },
    { id: 'scenarios', enabled: canScenarios, q: scenarios },
    { id: 'controlSets', enabled: canControls, q: controls },
  ].filter((s) => s.enabled) as Array<{ id: SourceId; enabled: boolean; q: { error: unknown; data: unknown; isLoading: boolean; refetch: () => unknown } }>;
  const retry = (ids: SourceId[]) => allSources.filter((s) => ids.includes(s.id)).forEach((s) => s.q.refetch());
  // Источники списка «Требует внимания» — для честного пустого состояния
  const sources = allSources
    .filter((s) => s.id === 'risks' || s.id === 'dashboard' || s.id === 'runs' || s.id === 'models')
    .map((s) => ({ ...s, name: SOURCE_LABEL[s.id] }));
  const sourceErrors: Partial<Record<SourceId, boolean>> = Object.fromEntries(allSources.filter((x) => x.q.error && !x.q.data).map((x) => [x.id, true]));
  const steps = workflowSteps({ ...data, errors: sourceErrors }, {
    contour: can('GET /api/v1/models'),
    scenario: canScenarios,
    run: canRuns,
    runCreate: can('POST /api/v1/simulation-runs'),
    compare: can('POST /api/v1/simulation-comparisons'),
    risk: canRisks,
  });
  const failed = sources.filter((s) => s.q.error);
  const checked = sources.filter((s) => s.q.data);
  const attentionLoading = sources.some((s) => s.q.isLoading);
  const retryAll = () => failed.forEach((s) => s.q.refetch());

  return (
    <>
      <PageHeader
        title="Обзор"
        actions={
          <>
            {can('POST /api/v1/simulation-runs') && (
              <Link to={ROUTES.workspaceNewRun} className="btn btn--ghost">
                <Icon name="play" size={16} /> Новый запуск
              </Link>
            )}
            {can('GET /api/v1/models') && (
              <Link to={ROUTES.workspaceInfrastructure} className="btn btn--accent" data-testid="overview-open-model">
                <Icon name="layers" size={16} /> Открыть цифровую модель
              </Link>
            )}
          </>
        }
        subtitle="AEGIS NEXUS моделирует кибератаки на цифровой модели инфраструктуры и показывает, какие меры защиты снижают риск. Рабочие системы не затрагиваются."
      />

      <div className="kpis kpis--fit">
        {canDashboard && (
          <Kpi
            icon="alert"
            label="Критические риски"
            tone="coral"
            value={dashboard.data?.by_band.critical ?? (dashboard.data ? 0 : undefined)}
            hint={dashboard.data ? `высоких: ${dashboard.data.by_band.high ?? 0} · всего в реестре: ${dashboard.data.total}` : undefined}
            loading={dashboard.isLoading}
            to={ROUTES.risks}
            linkNote={TO_CONSOLE}
          />
        )}
        {canDashboard && (
          <Kpi
            icon="shield"
            label="Открытые меры реагирования"
            tone={dashboard.data && dashboard.data.overdue_actions > 0 ? 'amber' : 'teal'}
            value={dashboard.data?.open_actions}
            hint={dashboard.data ? `просрочено: ${dashboard.data.overdue_actions}` : undefined}
            loading={dashboard.isLoading}
            to={ROUTES.risks}
            linkNote={TO_CONSOLE}
          />
        )}
        {canRuns && (
          <Kpi
            icon="play"
            label="Запуски моделирования"
            tone="steel"
            value={runs.data?.total}
            hint={runs.data ? `выполняется: ${activeRuns} · с ошибкой: ${failedRuns}${runs.data.total > runItems.length ? ` (из последних ${runItems.length})` : ''}` : undefined}
            loading={runs.isLoading}
            to={ROUTES.runs}
            linkNote={TO_CONSOLE}
          />
        )}
        <Kpi
          icon="layers"
          label="Опубликованные модели"
          tone="steel"
          value={models.data ? publishedModels : undefined}
          hint={models.data ? `всего версий: ${models.data.total} · на проверке: ${validatingModels}` : undefined}
          loading={models.isLoading}
          to={ROUTES.models}
          linkNote={TO_CONSOLE}
        />
      </div>

      <div className="grid-main overview-top">
        <div className="overview-col">
          <Card title="Требует внимания">
            {failed.length > 0 && (
              <ErrorPanel error={failed[0].q.error} compact onRetry={retryAll} />
            )}
            {attentionLoading && !attention.length ? (
              <Spinner />
            ) : attention.length ? (
              <ul className="attention">
                {attention.slice(0, ATTENTION_LIMIT).map((a) => {
                  const sev = SEVERITY[a.severity];
                  return (
                    <li key={a.key}>
                      <Link className="attention__row" to={a.to}>
                        <span className={`attention__icon attention__icon--${sev.tone}`} aria-hidden="true"><Icon name={sev.icon} /></span>
                        <span className="attention__text">
                          <span className="attention__title">{a.title}</span>
                          <span className="attention__meta">
                            <span className={`attention__sev attention__sev--${sev.tone}`}>{sev.text}</span> · {a.meta}
                          </span>
                        </span>
                        {a.console && <ToConsole />}
                        <Icon name="chevronRight" />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            ) : failed.length ? (
              <EmptyState>Не удалось проверить: {failed.map((s) => s.name).join(', ')}.</EmptyState>
            ) : (
              <EmptyState>Срочных вопросов нет.</EmptyState>
            )}
            {attention.length > ATTENTION_LIMIT && (
              <p className="small muted">Ещё {count(attention.length - ATTENTION_LIMIT, 'объект', 'объекта', 'объектов')} — в соответствующих разделах.</p>
            )}
            {checked.length > 0 && <p className="small muted">Проверено: {checked.map((s) => s.name).join(', ')}.</p>}
          </Card>

          {canDashboard && (
            <Card
              title="Риски по уровню"
              actions={
                canRisks ? (
                  <Link to={ROUTES.workspaceRisks} className="btn btn--sm btn--ghost">Все риски</Link>
                ) : (
                  <Link to={ROUTES.risks} className="btn btn--sm btn--ghost">Реестр рисков <ToConsole /></Link>
                )
              }
            >
              {dashboard.error ? (
                <ErrorPanel error={dashboard.error} compact onRetry={() => dashboard.refetch()} />
              ) : dashboard.isLoading ? (
                <Spinner />
              ) : bands && bands.total > 0 ? (
                <ul className="bands" aria-label="Распределение рисков по текущему уровню">
                  {bands.rows.map((b) => (
                    <li key={b.band} className={`bands__row bands__row--${b.band}`}>
                      <span className="bands__label">{b.label}</span>
                      <span className="bands__bar" aria-hidden="true">
                        <span style={{ width: `${(b.count / bands.total) * 100}%` }} />
                      </span>
                      <strong className="bands__count">{b.count}</strong>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState>
                  Риски ещё не зарегистрированы. Результат моделирования можно перенести в <Link to={ROUTES.risks}>реестр рисков <ToConsole /></Link>.
                </EmptyState>
              )}
              <p className="small muted">
                Уровень — после мер защиты, если остаточный риск оценён, иначе до мер.
                {risks.data ? ' Принятые и закрытые риски не учитываются.' : ''}
              </p>
            </Card>
          )}

        </div>
        <Card title="Рабочий путь">
          <Workflow steps={steps} onRetry={retry} />
        </Card>
      </div>

      {canRuns && (
        <Card title="Последние запуски" actions={<Link to={ROUTES.runs} className="btn btn--sm btn--ghost">Все запуски <ToConsole /></Link>}>
          {runs.error ? (
            <ErrorPanel error={runs.error} compact onRetry={() => runs.refetch()} />
          ) : runs.isLoading ? (
            <Spinner />
          ) : recentRuns.length ? (
            <ul className="runs-mini">
              {recentRuns.map((r) => (
                <li key={r.id}>
                  <Link to={workspaceUrl.run(r.id)} className="runs-mini__row">
                    <span className="runs-mini__main">
                      <span>{scenarioName(r.scenario_version_id)}</span>
                      <span className="muted small">
                        <DateTime value={r.created_at} /> · {r.mode === 'deterministic' ? 'пошаговый расчёт' : 'вероятностный расчёт'} · {r.control_set_id ? 'с мерами защиты' : 'без мер защиты'}
                      </span>
                    </span>
                    <StatusBadge status={r.status} label={label(RUN_STATUS_LABEL, r.status)} />
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState>
              Запусков пока нет. {can('POST /api/v1/simulation-runs') && <Link to={ROUTES.workspaceNewRun}>Запустить первое моделирование</Link>}
            </EmptyState>
          )}
        </Card>
      )}

      <details className="sources-note">
        <summary>Какие данные показаны на этой странице</summary>
        <p>
          Показатели взяты с сервера AEGIS: {allSources.map((s) => SOURCE_LABEL[s.id]).join(', ')}. Расчётных «индексов» на этой
          странице нет.
        </p>
        <p>
          Пока не показываются: общий индекс защищённости, инциденты и сигналы мониторинга, состояние отдельных направлений защиты.
          Сервер эти данные не передаёт; блоки появятся, когда источник будет подключён.
        </p>
      </details>
    </>
  );
}
