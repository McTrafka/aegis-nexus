import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useRunResult, useRuns } from '../api/queries';
import type { SimulationRun } from '../api/types';
import { ReductionChart } from '../components/Charts';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Field, Notice, PageHeader, Spinner, Stat } from '../components/ui';
import { compareResults, comparisonToCsv, type Delta, type ItemDelta, type PairingCheck } from '../lib/compare';
import { downloadCsv, downloadJson } from '../lib/download';
import { formatNumber, formatPercent, shortId } from '../lib/format';
import { normalizeResult } from '../lib/result';

function reductionTone(d: Delta) {
  if (d.absolute === null) return undefined;
  return d.absolute > 0 ? 'ok' : d.absolute < 0 ? 'error' : undefined;
}

const deltaCols = (valueLabel: string, digits = 3, pct = false): Column<ItemDelta>[] => [
  { key: 'name', header: 'Объект', render: (x) => x.name },
  { key: 'b', header: `Baseline ${valueLabel}`, align: 'right', render: (x) => (pct ? formatPercent(x.baseline, 3, true) : formatNumber(x.baseline, digits)) },
  { key: 't', header: `Treated ${valueLabel}`, align: 'right', render: (x) => (pct ? formatPercent(x.treated, 3, true) : formatNumber(x.treated, digits)) },
  {
    key: 'abs',
    header: pct ? 'Изменение, п.п.' : 'Абс. снижение',
    align: 'right',
    render: (x) => {
      // Для доступности рост — улучшение, поэтому показываем treated - baseline
      const v = pct && x.absolute !== null ? -x.absolute * 100 : x.absolute;
      return <span className={v === null ? '' : v > 0 ? 'pos' : v < 0 ? 'neg' : ''}>{formatNumber(v, digits)}</span>;
    },
  },
  ...(pct ? [] : [{ key: 'rel', header: 'Отн. снижение', align: 'right' as const, render: (x: ItemDelta) => formatPercent(x.relativePct) }]),
];

const pairCols: Column<PairingCheck>[] = [
  { key: 'label', header: 'Параметр', render: (p) => p.label },
  { key: 'b', header: 'Baseline', render: (p) => <span className="mono" title={p.baseline ?? ''}>{p.baseline && p.baseline.length > 20 ? shortId(p.baseline) : p.baseline ?? '—'}</span> },
  { key: 't', header: 'Treated', render: (p) => <span className="mono" title={p.treated ?? ''}>{p.treated && p.treated.length > 20 ? shortId(p.treated) : p.treated ?? '—'}</span> },
  { key: 'm', header: 'Совпадение', render: (p) => (p.match ? <span className="pos">✓ совпадает</span> : <span className="neg">✕ различается</span>) },
];

function runLabel(r: SimulationRun) {
  return `${r.id.slice(0, 8)} · ${r.mode ?? '?'} · seed ${String(r.master_seed ?? '?')}${r.created_at ? ` · ${new Date(r.created_at).toLocaleString('ru-RU')}` : ''}`;
}

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const baselineId = params.get('baseline') ?? '';
  const treatedId = params.get('treated') ?? '';
  const runs = useRuns('completed');

  const baselines = (runs.data?.items ?? []).filter((r) => !r.control_set_id);
  const treateds = (runs.data?.items ?? []).filter((r) => !!r.control_set_id);

  const b = useRunResult(baselineId || null);
  const t = useRunResult(treatedId || null);

  const cmp = useMemo(() => {
    if (!b.data || !t.data) return null;
    const runMap = new Map<string, SimulationRun>((runs.data?.items ?? []).map((r: SimulationRun) => [r.id, r] as const));
    // Дополняем provenance данными из объекта запуска, если результат их не содержит
    const enrich = (raw: unknown, id: string) => {
      const n = normalizeResult(raw);
      const r = runMap.get(id);
      if (!r) return { ...n, runId: n.runId ?? id };
      return {
        ...n,
        runId: n.runId ?? id,
        modelId: n.modelId ?? r.model_id ?? null,
        modelVersion: n.modelVersion ?? (r.model_version !== undefined ? String(r.model_version) : null),
        scenarioId: n.scenarioId ?? r.scenario_id ?? null,
        parameterSetId: n.parameterSetId ?? r.parameter_set_id ?? null,
        controlSetId: n.controlSetId ?? r.control_set_id ?? null,
        seed: n.seed ?? (r.master_seed !== undefined ? String(r.master_seed) : null),
        iterations: n.iterations ?? r.iterations ?? null,
        mode: n.mode ?? r.mode ?? null,
      };
    };
    return compareResults(enrich(b.data, baselineId), enrich(t.data, treatedId));
  }, [b.data, t.data, runs.data, baselineId, treatedId]);

  const set = (key: 'baseline' | 'treated', v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(key, v);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const fileBase = `aegis-compare-${baselineId.slice(0, 8)}-${treatedId.slice(0, 8)}`;
  const errors = cmp?.issues.filter((i) => i.level === 'error') ?? [];
  const warnings = cmp?.issues.filter((i) => i.level === 'warning') ?? [];

  return (
    <>
      <PageHeader
        title="Сравнение Baseline / Treated"
        subtitle="Оценка эффекта защитных контролей на paired-запусках"
        actions={
          cmp && (
            <>
              <button type="button" className="btn btn--sm" onClick={() => downloadJson({ baseline_run_id: baselineId, treated_run_id: treatedId, ...cmp }, `${fileBase}.json`)}>
                Экспорт JSON
              </button>
              <button type="button" className="btn btn--sm" onClick={() => downloadCsv(comparisonToCsv(cmp, baselineId, treatedId), `${fileBase}.csv`)}>
                Экспорт CSV
              </button>
            </>
          )
        }
      />

      <Card>
        {runs.error && <ErrorPanel error={runs.error} onRetry={() => runs.refetch()} />}
        <div className="form form--grid">
          <Field label="Baseline (без Control Set)" htmlFor="baseline" hint={!runs.isLoading && !baselines.length ? 'Нет завершённых baseline-запусков' : undefined}>
            <select id="baseline" value={baselineId} onChange={(e) => set('baseline', e.target.value)}>
              <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {baselines.map((r) => <option key={r.id} value={r.id}>{runLabel(r)}</option>)}
            </select>
          </Field>
          <Field label="Treated (с Control Set)" htmlFor="treated" hint={!runs.isLoading && !treateds.length ? 'Нет завершённых treated-запусков' : undefined}>
            <select id="treated" value={treatedId} onChange={(e) => set('treated', e.target.value)}>
              <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {treateds.map((r) => <option key={r.id} value={r.id}>{runLabel(r)}</option>)}
            </select>
          </Field>
        </div>
      </Card>

      {(b.error || t.error) && <ErrorPanel error={b.error || t.error} onRetry={() => { b.refetch(); t.refetch(); }} />}
      {baselineId && treatedId && (b.isLoading || t.isLoading) && <Spinner label="Загрузка результатов…" />}
      {!baselineId || !treatedId ? <Notice tone="info">Выберите два завершённых запуска одного сценария: baseline без контролей и treated с Control Set.</Notice> : null}

      {cmp && (
        <>
          {errors.map((i, k) => <Notice key={`e${k}`} tone="error">{i.message}</Notice>)}
          {warnings.map((i, k) => <Notice key={`w${k}`} tone="warn">{i.message}</Notice>)}
          {cmp.paired && <Notice tone="ok">Paired-сравнение: seed и входные параметры совпадают.</Notice>}

          <div className="stats-grid">
            <Stat label="Baseline impact" value={formatNumber(cmp.impact.baseline)} />
            <Stat label="Treated impact" value={formatNumber(cmp.impact.treated)} tone="accent" />
            <Stat label="Абсолютное снижение" value={formatNumber(cmp.impact.absolute)} tone={reductionTone(cmp.impact)} />
            <Stat label="Относительное снижение" value={formatPercent(cmp.impact.relativePct)} tone={reductionTone(cmp.impact)} />
            <Stat label="Снижение p95" value={formatPercent(cmp.p95.relativePct)} hint={`${formatNumber(cmp.p95.baseline)} → ${formatNumber(cmp.p95.treated)}`} tone={reductionTone(cmp.p95)} />
          </div>

          <div className="grid-2">
            <Card title="Baseline / Treated: impact и квантили">
              <ReductionChart
                title="Impact и квантили"
                items={[
                  { name: 'Impact', baseline: cmp.impact.baseline, treated: cmp.impact.treated },
                  { name: 'p50', baseline: cmp.p50.baseline, treated: cmp.p50.treated },
                  { name: 'p90', baseline: cmp.p90.baseline, treated: cmp.p90.treated },
                  { name: 'p95', baseline: cmp.p95.baseline, treated: cmp.p95.treated },
                ]}
              />
            </Card>
            <Card title="Вклад компонентов: baseline vs treated">
              <ReductionChart title="Вклад компонентов" items={cmp.components} />
            </Card>
          </div>

          <Card title="Совпадение seed и входных параметров">
            <DataTable columns={pairCols} rows={cmp.pairing} rowKey={(p) => p.key} empty="Backend не передал provenance — проверка paired невозможна" />
          </Card>
          <Card title="Изменения по компонентам (вклад в риск)">
            <DataTable columns={deltaCols('')} rows={cmp.components} rowKey={(x) => x.id} empty="Нет данных о компонентах" />
          </Card>
          <Card title="Изменения по бизнес-сервисам (влияние)">
            <DataTable columns={deltaCols('', 2)} rows={cmp.services} rowKey={(x) => x.id} empty="Нет данных о бизнес-сервисах" />
          </Card>
          <Card title="Изменения доступности бизнес-сервисов">
            <DataTable columns={deltaCols('', 3, true)} rows={cmp.serviceAvailability} rowKey={(x) => x.id} empty="Нет данных о доступности" />
          </Card>
          <p className="small muted">
            Открыть запуски: <Link to={`/runs/${baselineId}`}>baseline</Link> · <Link to={`/runs/${treatedId}`}>treated</Link>
          </p>
        </>
      )}
    </>
  );
}
