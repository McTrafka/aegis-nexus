// Рабочая панель: состояние и результат запуска (/workspace/simulations/:runId).
//
// Источники: GET /simulation-runs/{id} (состояние, прогресс), GET /simulation-runs/{id}/result и
// /cascade-trace (после завершения), GET /simulation-runs (поиск сопоставимой пары для сравнения),
// каталоги сценариев, наборов параметров и мер — только для названий. Каждое значение на странице
// берётся из этих ответов (src/lib/runOutcome.ts); отсутствующие показатели не показываются.

import { useMemo, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';
import { useCascadeTrace, useControlSets, useParameterSets, useRun, useRunResult, useRuns, useScenarios } from '../api/queries';
import { isApiError } from '../api/problem';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed } from '../auth/rbac';
import { CascadeChart } from '../components/Charts';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, ProgressBar, Spinner, Stat } from '../components/ui';
import { formatNumber, formatPercent } from '../lib/format';
import { label, roleLabel, RUN_STATUS_LABEL } from '../lib/labels';
import { TO_CONSOLE } from '../lib/overview';
import { normalizeCascade, normalizeResult } from '../lib/result';
import {
  affectedComponents,
  availableMetrics,
  counterpartFor,
  isStageActive,
  outcomeSummary,
  runErrorText,
  runProgress,
  runStage,
  servicesWithData,
  STAGE_TEXT,
} from '../lib/runOutcome';
import { draftParamsFromRun } from '../lib/simulationLaunch';
import { consoleUrl, ROUTES, workspaceUrl } from '../routes';

const ToConsole = () => <span className="to-console">{TO_CONSOLE}</span>;
const fmt = (v: number) => formatNumber(v);

export function SimulationRunPage() {
  const { runId = '' } = useParams();
  const { can } = useAuth();
  if (!can('GET /api/v1/simulation-runs/{run_id}')) {
    const roles = rolesAllowed('GET /api/v1/simulation-runs/{run_id}').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title="Запуск моделирования" />
        <Card>
          <Notice tone="warn">У вашей роли нет права просматривать запуски моделирования. Просмотр доступен: {roles || '—'}.</Notice>
          <Link to={ROUTES.workspace} className="btn">Вернуться к обзору</Link>
        </Card>
      </>
    );
  }
  return <RunView runId={runId} />;
}

function RunView({ runId }: { runId: string }) {
  const { can } = useAuth();
  const canResult = can('GET /api/v1/simulation-runs/{run_id}/result');
  const canCreate = can('POST /api/v1/simulation-runs');
  const canCompare = can('POST /api/v1/simulation-comparisons');
  const canList = can('GET /api/v1/simulation-runs');

  const run = useRun(runId, { backoff: true });
  const stage = runStage(run.data?.status);
  const completed = stage === 'completed';
  const result = useRunResult(runId, completed && canResult);
  const trace = useCascadeTrace(runId, completed && canResult);
  const runs = useRuns(0, completed && canList);
  // только названия; без права чтения каталога показываются короткие ID
  const scenarios = useScenarios(can('GET /api/v1/scenarios'));
  const parameterSets = useParameterSets(can('GET /api/v1/parameter-sets'));
  const controlSets = useControlSets(can('GET /api/v1/control-sets'));

  const normalized = useMemo(() => (result.data ? normalizeResult(result.data) : null), [result.data]);
  const steps = useMemo(() => (trace.data ? normalizeCascade(trace.data) : []), [trace.data]);

  if (run.isLoading) return <Spinner label="Загрузка запуска…" />;
  if (run.error || !run.data) {
    const notFound = isApiError(run.error) && run.error.status === 404;
    return (
      <>
        <PageHeader title="Запуск моделирования" />
        {notFound ? (
          <Notice tone="warn">Запуск не найден. Возможно, ссылка устарела или запуск принадлежит другой организации.</Notice>
        ) : (
          <ErrorPanel error={run.error} onRetry={() => run.refetch()} />
        )}
        <Link to={ROUTES.workspace} className="btn">Вернуться к обзору</Link>
      </>
    );
  }

  const r = run.data;
  const st = STAGE_TEXT[stage];
  const active = isStageActive(stage);
  const progress = runProgress(r);
  const scenario = scenarios.data?.items.find((s) => s.version_id === r.scenario_version_id);
  const ps = parameterSets.data?.items.find((p) => p.id === r.parameter_set_version_id);
  const cs = r.control_set_id ? controlSets.data?.items.find((c) => c.id === r.control_set_id) : undefined;
  const scenarioName = scenario ? `${scenario.name} · v${scenario.version_no}` : `сценарий ${r.scenario_version_id.slice(0, 8)}`;
  const csName = r.control_set_id ? (cs ? `${cs.name} · v${cs.version_no}` : `набор ${r.control_set_id.slice(0, 8)}`) : null;
  const treated = r.control_set_id !== null;
  const pair = completed && runs.data ? counterpartFor(r, runs.data.items) : null;
  const errorText = stage === 'failed' ? runErrorText(r) : null;

  const actions: ReactNode[] = [];
  if (completed && pair && canCompare) {
    actions.push(
      <Link key="cmp" className="btn btn--accent" to={consoleUrl.compare({ baseline: pair.baseline.id, treated: pair.treated.id })}>
        Сравнить без мер и с мерами <ToConsole />
      </Link>,
    );
  }
  if (completed && canCreate) {
    const opposite = treated ? 'baseline' : 'treated';
    actions.push(
      <Link key="pair" className="btn" to={workspaceUrl.newRun(draftParamsFromRun(r, opposite))}>
        {treated ? 'Сопоставимый запуск без мер' : 'Сопоставимый запуск с мерами защиты'}
      </Link>,
    );
  }
  if (!active && canCreate) {
    actions.push(
      <Link key="again" className="btn" to={workspaceUrl.newRun(draftParamsFromRun(r, treated ? 'treated' : 'baseline'))}>
        Повторить запуск
      </Link>,
    );
  }
  actions.push(
    <Link key="console" className="btn btn--ghost" to={consoleUrl.run(r.id)}>
      Технические детали <ToConsole />
    </Link>,
  );

  return (
    <>
      <PageHeader
        title={completed ? 'Результат моделирования' : 'Запуск моделирования'}
        subtitle={<>{scenarioName} · {treated ? `с мерами защиты (${csName})` : 'без мер защиты'}</>}
      />
      <Notice tone="info">
        Расчёт на цифровой модели инфраструктуры. Реальные атаки не выполнялись, рабочие системы не затрагивались; показатели — расчётные, а не данные реального инцидента.
      </Notice>

      <Card title="Состояние">
        <div className={`run-stage run-stage--${st.tone}`} data-stage={stage} role="status" aria-live="polite">
          <span className="run-stage__title">{st.title}</span>
          <span className="run-stage__text">{st.text}</span>
        </div>
        {active && progress.percent !== null && <ProgressBar value={progress.percent} label="Прогресс расчёта" />}
        <KeyValue
          items={[
            ['Статус сервера', label(RUN_STATUS_LABEL, r.status)],
            ...(progress.percent !== null ? [['Прогресс', `${progress.percent} %`] as [ReactNode, ReactNode]] : []),
            ...(progress.iterations ? [['Выполнено повторов', progress.iterations] as [ReactNode, ReactNode]] : []),
            ['Создан', <DateTime value={r.created_at} />],
            ...(r.finished_at ? [['Завершён', <DateTime value={r.finished_at} />] as [ReactNode, ReactNode]] : []),
          ]}
        />
        {active && <p className="small muted">Состояние обновляется автоматически; страницу можно закрыть и вернуться по этой ссылке позже.</p>}
        {stage === 'failed' && (
          <Notice tone="error">
            Запуск завершился ошибкой{errorText ? `: ${errorText}` : '.'} Результат не сформирован. Проверьте входные данные и повторите запуск или откройте технические детали.
          </Notice>
        )}
        {stage === 'cancelled' && <Notice tone="warn">Запуск отменён — результат не сформирован.</Notice>}
      </Card>

      <Card title="Что моделировалось">
        <KeyValue
          items={[
            ['Сценарий атаки', scenarioName],
            ['Набор параметров', ps ? `${ps.name} · v${ps.version_no}` : r.parameter_set_version_id.slice(0, 8)],
            ['Режим расчёта', r.mode === 'monte_carlo' ? 'Monte Carlo (многократный расчёт)' : r.mode === 'deterministic' ? 'Детерминированный расчёт' : r.mode],
            ['Меры защиты', treated ? `Применялись: ${csName}` : 'Не применялись (baseline)'],
            ['Master seed', <span className="mono">{r.master_seed}</span>],
          ]}
        />
      </Card>

      {completed && <Outcome canResult={canResult} result={result} normalized={normalized} trace={trace} steps={steps} scenarioName={scenarioName} csName={csName} run={r} />}

      {completed && treated && !pair && (
        <Notice tone="info">
          Эффективность мер ещё не оценена: для сравнения нужен завершённый запуск того же сценария без мер, с тем же набором параметров, seed и числом повторов.
        </Notice>
      )}
      {completed && !treated && !pair && (
        <Notice tone="info">Чтобы оценить пользу мер защиты, выполните сопоставимый запуск с опубликованным набором мер.</Notice>
      )}

      <Card title="Действия">
        <div className="actions-row">{actions}</div>
      </Card>
    </>
  );
}

function Outcome({ canResult, result, normalized, trace, steps, scenarioName, csName, run }: {
  canResult: boolean;
  result: ReturnType<typeof useRunResult>;
  normalized: ReturnType<typeof normalizeResult> | null;
  trace: ReturnType<typeof useCascadeTrace>;
  steps: ReturnType<typeof normalizeCascade>;
  scenarioName: string;
  csName: string | null;
  run: { control_set_id: string | null };
}) {
  if (!canResult) {
    return (
      <Card title="Результат">
        <Notice tone="warn">У вашей роли нет права просматривать результаты моделирования.</Notice>
      </Card>
    );
  }
  if (result.isLoading) return <Spinner label="Загрузка результата…" />;
  if (result.error || !normalized) {
    return (
      <Card title="Результат">
        <p>Не удалось загрузить результат.</p>
        <ErrorPanel error={result.error} onRetry={() => result.refetch()} compact />
      </Card>
    );
  }
  const summary = outcomeSummary(normalized, run, { scenario: scenarioName, controlSet: csName }, fmt);
  const metrics = availableMetrics(normalized);
  const affected = affectedComponents(normalized);
  const services = servicesWithData(normalized);

  return (
    <>
      <Card title="Краткий вывод">
        <ul className="summary-list">
          {summary.lines.map((l, i) => <li key={i}>{l}</li>)}
          <li>{summary.measures}</li>
        </ul>
        <p className="small muted">{summary.synthetic}</p>
      </Card>

      {metrics.length > 0 && (
        <div className="stats-grid" aria-label="Показатели результата">
          {metrics.map((m) => (
            <Stat key={m.key} label={m.label} value={m.key === 'rto' || m.key === 'rpo' ? `${fmt(m.value)} ${normalized.timeUnit}` : fmt(m.value)} hint={m.hint} tone={m.key === 'impact' ? 'accent' : undefined} />
          ))}
        </div>
      )}

      <div className="grid-2">
        <Card title="Затронутые активы">
          {affected.length ? (
            <ul className="affected-list">
              {affected.map((a) => (
                <li key={a.id}>
                  <Icon name="alert" size={16} /> <span>{a.name}</span> <span className="muted small">состояние: {a.state}</span>
                </li>
              ))}
            </ul>
          ) : normalized.components.length ? (
            <EmptyState>По результату расчёта ни один актив не перешёл в нерабочее состояние.</EmptyState>
          ) : (
            <EmptyState>Сервер не передал состояния активов.</EmptyState>
          )}
        </Card>
        <Card title="Бизнес-сервисы">
          {services.length ? (
            <ul className="affected-list">
              {services.map((s) => (
                <li key={s.id}>
                  <span>{s.name}</span>
                  <span className="muted small">
                    {s.availability !== null && `доступность ${formatPercent(s.availability, 2, true)}`}
                    {s.availability !== null && s.impact !== null && ' · '}
                    {s.impact !== null && `последствия ${fmt(s.impact)}`}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState>Сервер не передал показателей по бизнес-сервисам.</EmptyState>
          )}
        </Card>
      </div>

      <Card title="Цепочка распространения атаки">
        {trace.isLoading ? (
          <Spinner />
        ) : steps.length ? (
          <>
            <CascadeChart steps={steps} />
            <p className="small muted">Число событий и отказов на каждом шаге расчёта — по сохранённой трассе запуска.</p>
          </>
        ) : (
          <EmptyState>Трасса каскада для этого запуска недоступна.</EmptyState>
        )}
      </Card>

      {normalized.warnings.length > 0 && (
        <Notice tone="warn">
          <strong>Предупреждения расчёта</strong>
          <ul>{normalized.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Notice>
      )}
    </>
  );
}
