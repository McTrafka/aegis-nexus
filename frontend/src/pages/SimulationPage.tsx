// Стимуляция кибератак (ТЗ v2.0, раздел 6) поверх API 0.13.0:
// сценарии = опубликованные версии сценариев, запуск = POST /simulation-runs,
// цепочка = каскад событий последнего завершённого запуска сценария (/cascade-trace).

import { Fragment, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { newIdempotencyKey } from '../api/http';
import { useCascadeTrace, useControlSets, useCreateRun, useParameterSets, useRuns, useScenarios } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { RunCreate, RunRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { Kpi, NotInApi, SubNav } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { normalizeCascade } from '../lib/result';

export const SIM_NAV = [
  { to: '/simulation', label: 'Обзор', end: true },
  { to: '/simulation/runs', label: 'Запуски' },
  { to: '/simulation/compare', label: 'Повторный запуск и сравнение' },
  { to: '/simulation/scenarios', label: 'Сценарии' },
  { to: '/simulation/parameters', label: 'Parameter sets' },
  { to: '/simulation/controls', label: 'Защитные контроли' },
];

// RunCreate: master_seed ≥ 0 (UI — до Number.MAX_SAFE_INTEGER), iterations 1…5000
const MAX_ITER = 5000;

function Chain({ run }: { run: RunRead | undefined }) {
  const trace = useCascadeTrace(run?.id ?? '', !!run);
  const steps = useMemo(() => (trace.data ? normalizeCascade(trace.data) : []), [trace.data]);
  if (!run) return <EmptyState>Для сценария ещё нет завершённых запусков</EmptyState>;
  if (trace.isLoading) return <Spinner />;
  if (trace.error || !steps.length) {
    return <EmptyState>Каскад событий не сохранён для запуска {run.id.slice(0, 8)} (запуск без include_trace или трассировка недоступна)</EmptyState>;
  }
  const shown = steps.slice(0, 12);
  const maxFailed = Math.max(...steps.map((s) => s.failed));
  return (
    <>
      <div className="chain" aria-label="Цепочка воздействия по шагам">
        {shown.map((s, i) => (
          <Fragment key={s.step}>
            {i > 0 && <Icon name="arrowRight" className="chain__arrow" />}
            <div className="chain__step">
              <span className={`chain__dot ${s.failed > 0 && s.failed === maxFailed ? 'chain__dot--hot' : ''}`}>{s.step}</span>
              <span>Шаг {s.step}</span>
              <span className="muted small">{s.events} соб. · {s.failed} отказ.</span>
            </div>
          </Fragment>
        ))}
      </div>
      <p className="small muted">
        Запуск <Link to={`/simulation/runs/${run.id}`}>{run.id.slice(0, 8)}</Link> · <DateTime value={run.finished_at ?? run.updated_at} />
        {steps.length > shown.length && ` · показаны первые ${shown.length} шагов из ${steps.length}`}. Этапы kill chain (разведка → доступ → закрепление → распространение → воздействие) в API 0.13.0 не передаются.
      </p>
    </>
  );
}

export function SimulationPage() {
  const [params, setParams] = useSearchParams();
  const scenarios = useScenarios();
  const paramSets = useParameterSets();
  const controls = useControlSets();
  const runs = useRuns();
  const labels = useLabels();
  const create = useCreateRun();
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const idem = useRef(newIdempotencyKey());

  const published = (scenarios.data?.items ?? []).filter((s) => s.status === 'published');
  const scenarioId = params.get('scenario') ?? published[0]?.version_id ?? '';
  const scenario = published.find((s) => s.version_id === scenarioId);
  const psOptions = (paramSets.data?.items ?? []).filter((p) => p.status === 'published' && (!scenario || p.model_id === scenario.model_id));
  const csOptions = (controls.data?.items ?? []).filter((c) => c.status === 'published' && (!scenario || c.model_id === scenario.model_id));

  const [psId, setPsId] = useState('');
  const [csId, setCsId] = useState('');
  const [seed, setSeed] = useState('9090');
  const [iter, setIter] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const ps = psOptions.find((p) => p.id === psId) ?? psOptions[0];

  const runItems = runs.data?.items ?? [];
  const lastCompleted = runItems
    .filter((r) => r.status === 'completed' && r.scenario_version_id === scenarioId)
    .sort((a, b) => (b.finished_at ?? b.updated_at).localeCompare(a.finished_at ?? a.updated_at))[0];
  const recent = [...runItems].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5);

  const selectScenario = (id: string) => {
    const next = new URLSearchParams(params);
    next.set('scenario', id);
    setParams(next, { replace: true });
    setPsId('');
    setCsId('');
  };

  const launch = async () => {
    const e: Record<string, string> = {};
    const seedN = Number(seed);
    if (!scenario) e.scenario = 'Выберите опубликованный сценарий';
    if (!ps) e.ps = 'Нет опубликованного parameter set для модели сценария';
    if (seed.trim() === '' || !Number.isInteger(seedN) || seedN < 0 || seedN > Number.MAX_SAFE_INTEGER) e.seed = 'Целое число ≥ 0';
    if (iter.trim() !== '') {
      const it = Number(iter);
      if (!Number.isInteger(it) || it < 1 || it > MAX_ITER) e.iter = `Целое число от 1 до ${MAX_ITER}`;
    }
    setErrors(e);
    if (Object.keys(e).length || !scenario || !ps) return;
    const body: RunCreate = { scenario_version_id: scenario.version_id, parameter_set_version_id: ps.id, master_seed: seedN, include_trace: true };
    if (csId) body.control_set_id = csId;
    if (iter.trim() !== '') body.iterations = Number(iter);
    const accepted = await create.mutateAsync({ body, idempotencyKey: idem.current }).catch(() => null);
    if (accepted) {
      idem.current = newIdempotencyKey();
      toast(`Стимуляция поставлена в очередь: ${accepted.status}`);
      navigate(`/simulation/runs/${accepted.run_id}`);
    }
  };

  const runCols: Column<RunRead>[] = [
    { key: 'd', header: 'Дата и время', render: (r) => <DateTime value={r.created_at} /> },
    { key: 's', header: 'Сценарий', render: (r) => labels.scenario(r.scenario_version_id) },
    { key: 't', header: 'Тип', render: (r) => (r.control_set_id ? <span className="tag tag--treated">Treated</span> : <span className="tag">Baseline</span>) },
    { key: 'st', header: 'Статус', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'p', header: 'Прогресс', align: 'right', render: (r) => `${r.progress_percent} %` },
    { key: 'o', header: '', render: (r) => <Link to={`/simulation/runs/${r.id}`} className="icon-btn" aria-label={`Открыть запуск ${r.id.slice(0, 8)}`}><Icon name="chevronRight" /></Link> },
  ];

  const loadErr = scenarios.error || paramSets.error || controls.error;

  return (
    <>
      <PageHeader title="Стимуляция кибератак" subtitle="Проверка устойчивости без вреда для бизнеса" />
      <SubNav items={SIM_NAV} label="Разделы стимуляции" />

      <div className="kpis">
        <Kpi icon="target" label="Готовые сценарии" value={scenarios.data ? published.length : undefined} loading={scenarios.isLoading} to="/simulation/scenarios" />
        <Kpi icon="play" label="Запущено" tone="steel" value={runs.data?.total} loading={runs.isLoading} to="/simulation/runs" />
        <Kpi icon="chart" label="Средний результат" unavailable="процент результата запуска" />
        <Kpi icon="alert" label="Требуют улучшения" tone="amber" unavailable="выявленные пробелы защиты" />
      </div>

      {loadErr && <ErrorPanel error={loadErr} />}

      <div className="grid-main">
        <Card title="Сценарии атак" actions={<Link to="/simulation/scenarios" className="btn btn--sm btn--ghost">Все сценарии</Link>}>
          {scenarios.isLoading ? (
            <Spinner />
          ) : published.length ? (
            <div className="scenario-grid">
              {published.slice(0, 6).map((s) => (
                <button key={s.version_id} type="button" className="scenario-card" aria-pressed={s.version_id === scenarioId} onClick={() => selectScenario(s.version_id)}>
                  <Icon name="target" size={28} className="scenario-card__icon" />
                  <span>
                    <span className="scenario-card__title">{s.name}</span>
                    <br />
                    <span className="scenario-card__text">v{s.version_no} · {labels.model(s.model_id)}{s.description ? ` · ${s.description}` : ''}</span>
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <EmptyState>Опубликованных сценариев нет</EmptyState>
          )}
          <p className="small muted">Тип сценария (фишинг, ransomware, латеральное перемещение, DDoS) и его шаги в API 0.13.0 не передаются — показано название версии.</p>
        </Card>

        <Card title="Параметры стимуляции">
          <div>
            <div className="param-row">
              <Icon name="shieldCheck" />
              <span>Безопасный режим</span>
              <span className="toggle"><span className="toggle__track" aria-hidden="true" /> <span className="small">всегда включён</span></span>
            </div>
            <p className="small muted">Запуск выполняется на модели инфраструктуры, без воздействия на рабочие системы.</p>
            <div className="param-row">
              <Icon name="layers" />
              <label htmlFor="sim-ps">Parameter set</label>
              <select id="sim-ps" value={ps?.id ?? ''} onChange={(e) => setPsId(e.target.value)}>
                {!psOptions.length && <option value="">нет опубликованных</option>}
                {psOptions.map((p) => <option key={p.id} value={p.id}>{p.name} · v{p.version_no} · {p.mode}</option>)}
              </select>
            </div>
            {errors.ps && <div className="field__error">{errors.ps}</div>}
            <div className="param-row">
              <Icon name="shield" />
              <label htmlFor="sim-cs">Защитные контроли</label>
              <select id="sim-cs" value={csId} onChange={(e) => setCsId(e.target.value)}>
                <option value="">Baseline (без контролей)</option>
                {csOptions.map((c) => <option key={c.id} value={c.id}>Treated · {c.name} · v{c.version_no}</option>)}
              </select>
            </div>
            <div className="param-row">
              <Icon name="cpu" />
              <label htmlFor="sim-seed">Master seed</label>
              <input id="sim-seed" inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value)} aria-invalid={!!errors.seed} />
            </div>
            {errors.seed && <div className="field__error">{errors.seed}</div>}
            <div className="param-row">
              <Icon name="history" />
              <label htmlFor="sim-iter">Итерации (1…5000)</label>
              <input id="sim-iter" inputMode="numeric" value={iter} placeholder={ps?.monte_carlo_iterations ? `из parameter set: ${ps.monte_carlo_iterations}` : 'по умолчанию'} onChange={(e) => setIter(e.target.value)} aria-invalid={!!errors.iter} />
            </div>
            {errors.iter && <div className="field__error">{errors.iter}</div>}
          </div>
          <NotInApi title="Параметры ТЗ, которых нет в RunCreate" needs={['область охвата', 'длительность', 'выбранные активы', 'подтверждение запуска уполномоченным пользователем']} />
          {errors.scenario && <Notice tone="error">{errors.scenario}</Notice>}
          <ErrorPanel error={create.error} compact />
          {can('POST /api/v1/simulation-runs') ? (
            <button type="button" className="btn btn--primary btn--block" disabled={create.isPending || !scenario} onClick={launch}>
              {create.isPending ? <Spinner inline label="Запуск…" /> : <><Icon name="play" /> Запустить стимуляцию</>}
            </button>
          ) : (
            <Notice tone="warn">У вашей роли нет разрешения на запуск стимуляции.</Notice>
          )}
        </Card>
      </div>

      <Card title="Цепочка воздействия">
        <Chain run={lastCompleted} />
      </Card>

      <Card title="Последние запуски" actions={<Link to="/simulation/runs" className="btn btn--sm btn--ghost">Все запуски</Link>}>
        <DataTable columns={runCols} rows={runs.data ? recent : undefined} rowKey={(r) => r.id} loading={runs.isLoading} error={runs.error} onRetry={() => runs.refetch()} empty="Запусков пока нет" onRowClick={(r) => navigate(`/simulation/runs/${r.id}`)} />
        <p className="small muted">Результат в процентах и выявленные пробелы защиты в API 0.13.0 не передаются; impact score и каскад — на странице запуска.</p>
      </Card>
    </>
  );
}
