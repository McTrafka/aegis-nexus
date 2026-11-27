// Рабочая панель: состояние и результат запуска (/workspace/simulations/:runId).
//
// Источники: GET /simulation-runs/{id} (состояние, прогресс), GET /simulation-runs/{id}/result и
// /cascade-trace (после завершения), GET /simulation-runs (поиск сопоставимой пары для сравнения),
// каталоги сценариев, наборов параметров, мер, модели и её компонентов — только для названий.
// Каждое значение на странице берётся из этих ответов (src/lib/runOutcome.ts); отсутствующие
// показатели не показываются.

import { useMemo, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';
import { useAllComponents, useCascadeTrace, useControlSets, useModelInfo, useParameterSets, useRun, useRunResult, useRuns, useScenarios } from '../api/queries';
import { isApiError } from '../api/problem';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { CascadeChart } from '../components/Charts';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, ProgressBar, Spinner, Stat } from '../components/ui';
import { formatNumber, formatPercent } from '../lib/format';
import { COMPONENT_STATE_LABEL, label, roleLabel, RUN_STATUS_LABEL } from '../lib/labels';
import { TO_CONSOLE } from '../lib/overview';
import { normalizeCascade, normalizeResult } from '../lib/result';
import {
  availableMetrics,
  componentStates,
  isStageActive,
  outcomeSummary,
  pairCheck,
  runErrorText,
  runProgress,
  runStage,
  servicesWithData,
  STAGE_TEXT,
  withComponentNames,
  type PairCheck,
} from '../lib/runOutcome';
import { draftParamsFromRun } from '../lib/simulationLaunch';
import { consoleUrl, ROUTES, workspaceUrl } from '../routes';
import { DETERMINISTIC_NOTE, DETERMINISTIC_TITLE, isDeterministic, isMonteCarlo, modeLabel, monteCarloShape } from '../lib/executionSemantics';
import { ExplanationPanel } from '../components/ExplanationPanel';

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
  const { can, user } = useAuth();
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

  const modelAllowed = canReadAnyModel(user);
  const model = useModelInfo(run.data?.model_id, completed && canResult && modelAllowed);
  const modelForbidden = isApiError(model.error) && model.error.status === 403;
  const componentAccess: 'yes' | 'no' | 'unknown' = !modelAllowed || modelForbidden
    ? 'no'
    : model.data
      ? canReadModelContent(user, model.data.status) ? 'yes' : 'no'
      : 'unknown';
  const components = useAllComponents(run.data?.model_id, completed && canResult && componentAccess === 'yes');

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
  const check = completed ? pairCheck(r, { allowed: canList, isLoading: runs.isLoading, error: runs.error, data: runs.data }) : null;
  const errorText = stage === 'failed' ? runErrorText(r) : null;

  const actions: ReactNode[] = [];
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
            ['Режим расчёта', modeLabel(r.mode)],
            ['Меры защиты', treated ? `Применялись: ${csName}` : 'Не применялись (baseline)'],
            ['Master seed', <span className="mono">{r.master_seed}</span>],
          ]}
        />
        {r.mode === 'deterministic' && (
          <div data-testid="deterministic-semantics"><Notice tone="info"><strong>{DETERMINISTIC_TITLE}.</strong> {DETERMINISTIC_NOTE}</Notice></div>
        )}
      </Card>

      {completed && (
        <Outcome
          canResult={canResult}
          result={result}
          normalized={normalized}
          trace={trace}
          steps={steps}
          scenarioName={scenarioName}
          csName={csName}
          run={r}
          model={model}
          components={components}
          componentAccess={componentAccess}
        />
      )}

      {check && <PairSection check={check} treated={treated} canCompare={canCompare} onRetry={() => runs.refetch()} />}

      <Card title="Действия">
        <div className="actions-row">{actions}</div>
      </Card>
    </>
  );
}

function Outcome({ canResult, result, normalized, trace, steps, scenarioName, csName, run, model, components, componentAccess }: {
  canResult: boolean;
  result: ReturnType<typeof useRunResult>;
  normalized: ReturnType<typeof normalizeResult> | null;
  trace: ReturnType<typeof useCascadeTrace>;
  steps: ReturnType<typeof normalizeCascade>;
  scenarioName: string;
  csName: string | null;
  run: { id: string; control_set_id: string | null; mode?: string | null };
  model: ReturnType<typeof useModelInfo>;
  components: ReturnType<typeof useAllComponents>;
  componentAccess: 'yes' | 'no' | 'unknown';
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
  const namedResult = withComponentNames(normalized, components.data?.items);
  const summary = outcomeSummary(namedResult, run, { scenario: scenarioName, controlSet: csName }, fmt);
  const metrics = availableMetrics(namedResult);
  const states = componentStates(namedResult);
  const affected = states.affected;
  const services = servicesWithData(namedResult);
  const modelError = model.error && (!isApiError(model.error) || model.error.status !== 403) ? model.error : null;
  const componentError = components.error ?? modelError;
  const componentLoading = !componentError && (componentAccess === 'unknown' || (componentAccess === 'yes' && components.isLoading));

  return (
    <>
      <Card title="Краткий вывод">
        <ul className="summary-list">
          {summary.lines.map((l, i) => <li key={i}>{l}</li>)}
          <li>{summary.measures}</li>
        </ul>
        <p className="small muted">{summary.synthetic}</p>
      </Card>

      <ExplanationPanel runId={run.id} />

      {metrics.length > 0 && (
        <div className="stats-grid" aria-label="Показатели результата">
          {metrics.map((m) => (
            <Stat key={m.key} label={m.label} value={m.key === 'rto' || m.key === 'rpo' ? `${fmt(m.value)} ${normalized.timeUnit}` : fmt(m.value)} hint={m.hint} tone={m.key === 'impact' ? 'accent' : undefined} />
          ))}
        </div>
      )}

      {isMonteCarlo(namedResult, run.mode) && !isDeterministic(namedResult, run.mode) && (
        <Card title="Форма распределения Monte Carlo">
          <div className="stats-grid" aria-label="Форма распределения Monte Carlo" data-testid="mc-shape">
            {monteCarloShape(namedResult, fmt, (v) => formatPercent(v, 1, true)).map((row) => (
              <Stat key={row.key} label={row.label} value={row.text} hint={row.hint} tone={row.hasData ? undefined : 'warn'} />
            ))}
          </div>
          <p className="small muted">«Без влияния» — итерации, в которых показатель последствий (impact score, та же величина, что у квантилей) равен 0.</p>
        </Card>
      )}

      <div className="grid-2">
        <Card title="Затронутые активы">
          {componentLoading && <Spinner inline label="Загрузка названий активов…" />}
          {componentError && (
            <div className="source-error" role="alert">
              <strong>Не удалось загрузить названия активов.</strong>
              <span className="small muted">Остальные показатели результата это не затрагивает.</span>
              <ErrorPanel error={componentError} compact />
              <button type="button" className="btn btn--sm" onClick={() => (model.error ? model.refetch() : components.refetch())}>Повторить</button>
            </div>
          )}
          {componentAccess === 'no' && <p className="small muted">Названия активов недоступны вашей роли.</p>}
          {affected.length ? (
            <ul className="affected-list">
              {affected.map((a) => (
                <li key={a.id}>
                  <Icon name="alert" size={16} /> <span>{a.name}</span> <span className="muted small">состояние: {label(COMPONENT_STATE_LABEL, a.state)}</span>
                </li>
              ))}
            </ul>
          ) : states.total === 0 || states.unknown === states.total ? (
            <EmptyState>Сервер не передал состояния активов.</EmptyState>
          ) : states.unknown === 0 ? (
            <EmptyState>По результату расчёта ни один актив не перешёл в нерабочее состояние.</EmptyState>
          ) : (
            <EmptyState>Среди активов с переданным состоянием затронутых нет.</EmptyState>
          )}
          {states.unknown > 0 && states.unknown < states.total && (
            <p className="small muted" data-testid="unknown-states">
              Состояние {states.unknown} из {states.total} активов сервером не передано — они не считаются ни рабочими, ни затронутыми.
            </p>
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
        ) : trace.error ? (
          <div className="source-error" role="alert">
            <strong>Не удалось загрузить цепочку распространения.</strong>
            <span className="small muted">Источник: трасса каскада запуска (cascade-trace). Остальные показатели результата это не затрагивает.</span>
            <ErrorPanel error={trace.error} compact />
            <button type="button" className="btn btn--sm" onClick={() => trace.refetch()}>Повторить</button>
          </div>
        ) : steps.length ? (
          <>
            <CascadeChart steps={steps} />
            <p className="small muted">Число событий и отказов на каждом шаге расчёта — по сохранённой трассе запуска.</p>
          </>
        ) : (
          <EmptyState>Трасса каскада для этого запуска пуста: сервер не передал шагов распространения.</EmptyState>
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

function PairSection({ check, treated, canCompare, onRetry }: { check: PairCheck; treated: boolean; canCompare: boolean; onRetry: () => void }) {
  const need = treated
    ? 'завершённый запуск того же сценария без мер, с тем же набором параметров, seed и числом повторов'
    : 'завершённый запуск того же сценария с опубликованным набором мер, с тем же набором параметров, seed и числом повторов';
  let body: ReactNode;
  switch (check.state) {
    case 'unavailable':
      body = <p className="muted">Наличие сопоставимой пары проверить нельзя: вашей роли недоступен журнал запусков моделирования.</p>;
      break;
    case 'loading':
      body = <Spinner inline label="Проверяем журнал запусков…" />;
      break;
    case 'error':
      body = (
        <div className="source-error" role="alert">
          <strong>Не удалось загрузить: журнал запусков моделирования.</strong>
          <span className="small muted">Пока журнал не загружен, нельзя сказать, есть ли сопоставимая пара.</span>
          <button type="button" className="btn btn--sm" onClick={onRetry}>Повторить</button>
        </div>
      );
      break;
    case 'pair-found':
      body = (
        <>
          <p>Найдена сопоставимая пара: запуск без мер и запуск с мерами с одинаковыми моделью, сценарием, параметрами, seed и числом повторов.</p>
          {canCompare && check.pair ? (
            <Link className="btn btn--accent" to={consoleUrl.compare({ baseline: check.pair.baseline.id, treated: check.pair.treated.id })}>
              Сравнить без мер и с мерами <ToConsole />
            </Link>
          ) : (
            <p className="small muted">Сравнение выполняют: {rolesAllowed('POST /api/v1/simulation-comparisons').map(roleLabel).join(', ')}.</p>
          )}
        </>
      );
      break;
    default:
      body =
        check.coverage === 'checked-partial' ? (
          <>
            <p data-testid="pair-partial">
              Среди последних {check.checked} из {check.total} запусков сопоставимая пара не найдена. Более ранние запуски не проверялись — пара может
              существовать среди них.
            </p>
            <p className="small muted">Для оценки мер нужен {need}. Его можно создать или выбрать пару вручную в консоли.</p>
            <Link className="btn btn--sm btn--ghost" to={ROUTES.runs}>
              Все запуски <ToConsole />
            </Link>
          </>
        ) : (
          <p data-testid="pair-absent">
            Сопоставимой пары нет среди всех {check.checked} запусков. {treated ? 'Эффективность мер ещё не оценена' : 'Чтобы оценить пользу мер защиты'}: нужен {need}.
          </p>
        );
  }
  return <Card title="Сравнение без мер и с мерами">{body}</Card>;
}
