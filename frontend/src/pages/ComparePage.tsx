import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useBusinessServices, useComparison, useComponents, useExportComparison, useRun, useRunResult, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import { useAuth } from '../auth/AuthProvider';
import { ReductionChart } from '../components/Charts';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { ServerExport } from '../components/ServerExport';
import { Card, Field, Notice, PageHeader, Spinner, Stat } from '../components/ui';
import { checkPairing, itemDeltas, normalizeComparison, type Delta, type ItemDelta, type PairingCheck } from '../lib/compare';
import { flatten } from '../lib/csv';
import { formatNumber, formatPercent, shortId } from '../lib/format';
import { normalizeResult } from '../lib/result';
import { ASSET_NAME_UNAVAILABLE, withComponentNames } from '../lib/runOutcome';
import { chartLabels, idHint, withServiceNames } from '../lib/names';

function tone(d: Delta) {
  if (d.absolute === null) return undefined;
  return d.absolute > 0 ? 'ok' : d.absolute < 0 ? 'error' : undefined;
}

/** Название с коротким id рядом; полный id — только в подсказке. */
function ItemName({ id, name }: { id: string; name: string }) {
  const hint = idHint(id, name);
  return <span title={id}>{name}{hint && <> <span className="muted mono small">{hint}</span></>}</span>;
}

const deltaCols = (digits = 3, pct = false): Column<ItemDelta>[] => [
  { key: 'name', header: 'Объект', render: (x) => <ItemName id={x.id} name={x.name} /> },
  { key: 'b', header: 'Без мер', align: 'right', render: (x) => (pct ? formatPercent(x.baseline, 3, true) : formatNumber(x.baseline, digits)) },
  { key: 't', header: 'С мерами', align: 'right', render: (x) => (pct ? formatPercent(x.treated, 3, true) : formatNumber(x.treated, digits)) },
  {
    key: 'abs',
    header: pct ? 'Изменение, п.п.' : 'Абс. снижение',
    align: 'right',
    render: (x) => {
      // Для доступности рост — улучшение: показываем treated − baseline
      const v = pct && x.absolute !== null ? -x.absolute * 100 : x.absolute;
      return <span className={v === null ? '' : v > 0 ? 'pos' : v < 0 ? 'neg' : ''}>{formatNumber(v, digits)}</span>;
    },
  },
  ...(pct ? [] : [{ key: 'rel', header: 'Отн. снижение', align: 'right' as const, render: (x: ItemDelta) => formatPercent(x.relativePct) }]),
];

const pairCols: Column<PairingCheck>[] = [
  { key: 'label', header: 'Параметр', render: (p) => p.label },
  { key: 'b', header: 'Без мер', render: (p) => <span className="mono" title={p.baseline ?? ''}>{p.baseline && p.baseline.length > 20 ? shortId(p.baseline) : p.baseline ?? '—'}</span> },
  { key: 't', header: 'С мерами', render: (p) => <span className="mono" title={p.treated ?? ''}>{p.treated && p.treated.length > 20 ? shortId(p.treated) : p.treated ?? '—'}</span> },
  { key: 'm', header: 'Совпадение', render: (p) => (p.match ? <span className="pos">✓ совпадает</span> : <span className="neg">✕ различается</span>) },
];

export function ComparePage() {
  const [params, setParams] = useSearchParams();
  const baselineId = params.get('baseline') ?? '';
  const treatedId = params.get('treated') ?? '';
  const runs = useRuns();
  const labels = useLabels();
  const { can } = useAuth();

  const completed = (runs.data?.items ?? []).filter((r) => r.status === 'completed');
  const baselines = completed.filter((r) => !r.control_set_id);
  const treateds = completed.filter((r) => !!r.control_set_id);

  const bRun = useRun(baselineId);
  const tRun = useRun(treatedId);
  const bRes = useRunResult(baselineId || null);
  const tRes = useRunResult(treatedId || null);
  const server = useComparison(baselineId, treatedId);
  // названия активов и бизнес-сервисов — из модели сравниваемых запусков (как на карточке запуска)
  const modelId = bRun.data?.model_id ?? tRun.data?.model_id ?? '';
  const comps = useComponents(modelId);
  const svcs = useBusinessServices(modelId);
  const exporter = useExportComparison({ baseline_run_id: baselineId, treated_run_id: treatedId });

  const view = useMemo(() => {
    if (!bRun.data || !tRun.data) return null;
    const pair = checkPairing(bRun.data, tRun.data);
    const serviceNames = new Map((svcs.data?.items ?? []).map((x) => [x.id, x.name] as const));
    const named = (r: unknown) => withServiceNames(withComponentNames(normalizeResult(r), comps.data?.items), serviceNames);
    const b = bRes.data ? named(bRes.data) : null;
    const t = tRes.data ? named(tRes.data) : null;
    const items = b && t ? itemDeltas(b, t) : null;
    const summary = server.data ? normalizeComparison(server.data, b, t) : null;
    return { pair, items, summary };
  }, [bRun.data, tRun.data, bRes.data, tRes.data, server.data, comps.data, svcs.data]);

  const set = (key: 'baseline' | 'treated', v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(key, v);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const both = !!baselineId && !!treatedId;
  const loading = both && (bRun.isLoading || tRun.isLoading || server.isLoading);
  const impact = view?.summary?.impact;
  const serverScalars = server.data ? flatten(server.data).filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object').slice(0, 40) : [];

  return (
    <>
      <PageHeader
        title="Сравнение без мер и с мерами защиты"
        subtitle="Насколько набор мер защиты снижает последствия одного и того же сценария"
        actions={both && server.data && can('POST /api/v1/simulation-comparisons/export') && <ServerExport mutation={exporter} fileBase={`aegis-compare-${baselineId.slice(0, 8)}-${treatedId.slice(0, 8)}`} />}
      />

      <Card>
        {runs.error && <ErrorPanel error={runs.error} onRetry={() => runs.refetch()} />}
        <div className="form form--grid">
          <Field label="Запуск без мер защиты" htmlFor="baseline" hint={!runs.isLoading && !baselines.length ? 'Нет завершённых запусков без мер' : undefined}>
            <select id="baseline" value={baselineId} onChange={(e) => set('baseline', e.target.value)}>
              <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {baselines.map((r) => <option key={r.id} value={r.id}>{labels.run(r)}</option>)}
            </select>
          </Field>
          <Field label="Запуск с мерами защиты" htmlFor="treated" hint={!runs.isLoading && !treateds.length ? 'Нет завершённых запусков с мерами' : undefined}>
            <select id="treated" value={treatedId} onChange={(e) => set('treated', e.target.value)}>
              <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
              {treateds.map((r) => <option key={r.id} value={r.id}>{labels.run(r)}</option>)}
            </select>
          </Field>
        </div>
      </Card>

      {!both && <Notice tone="info">Выберите два завершённых запуска одного сценария с одинаковыми параметрами и числом для повтора (seed): один без мер, другой с набором мер.</Notice>}
      {loading && <Spinner label="Сравнение…" />}
      {(bRun.error || tRun.error) && <ErrorPanel error={bRun.error ?? tRun.error} />}
      {server.error && <ErrorPanel error={server.error} onRetry={() => server.refetch()} />}

      {view && (
        <>
          {view.pair.issues.filter((i) => i.level === 'error').map((i, k) => <Notice key={`e${k}`} tone="error">{i.message}</Notice>)}
          {view.pair.issues.filter((i) => i.level === 'warning').map((i, k) => <Notice key={`w${k}`} tone="warn">{i.message}</Notice>)}
          {view.summary?.paired === false && view.pair.paired && <Notice tone="warn">Backend отметил сравнение как не paired.</Notice>}
          {view.pair.paired && view.summary?.paired !== false && <Notice tone="ok">Paired-сравнение: seed и входные версии совпадают.</Notice>}
          {view.summary?.warnings.map((w, k) => <Notice key={`sw${k}`} tone="warn">{w}</Notice>)}

          {impact && (
            <>
              <div className="stats-grid">
                <Stat label="Последствия без мер" value={formatNumber(impact.baseline)} />
                <Stat label="Последствия с мерами" value={formatNumber(impact.treated)} tone="accent" />
                <Stat label="Абсолютное снижение" value={formatNumber(impact.absolute)} tone={tone(impact)} />
                <Stat label="Относительное снижение" value={formatPercent(impact.relativePct)} tone={tone(impact)} />
                {view.items && <Stat label="Снижение p95" value={formatPercent(view.items.p95.relativePct)} hint={`${formatNumber(view.items.p95.baseline)} → ${formatNumber(view.items.p95.treated)}`} tone={tone(view.items.p95)} />}
              </div>
              {view.summary?.source === 'results' && (
                <p className="small muted">Итоговые показатели рассчитаны по impact score результатов: в ответе /simulation-comparisons не найдены поля baseline/treated impact.</p>
              )}
            </>
          )}

          {view.items && (
            <div className="grid-2">
              <Card title="Показатель последствий и квантили">
                <ReductionChart
                  title="Показатель последствий и квантили"
                  items={[
                    { name: 'Impact', baseline: impact?.baseline ?? null, treated: impact?.treated ?? null },
                    { name: 'p50', baseline: view.items.p50.baseline, treated: view.items.p50.treated },
                    { name: 'p90', baseline: view.items.p90.baseline, treated: view.items.p90.treated },
                    { name: 'p95', baseline: view.items.p95.baseline, treated: view.items.p95.treated },
                  ]}
                />
              </Card>
              <Card title="Вклад компонентов: без мер и с мерами защиты">
                <ReductionChart title="Вклад компонентов" items={chartLabels(view.items.components, ASSET_NAME_UNAVAILABLE)} />
              </Card>
            </div>
          )}

          <Card title="Совпадение seed и входных параметров: данные запуска">
            <DataTable columns={pairCols} rows={view.pair.pairing} rowKey={(p) => p.key} />
          </Card>
          {view.items && (
            <>
              <Card title="Изменения по компонентам (вклад в риск)">
                <DataTable columns={deltaCols()} rows={view.items.components} rowKey={(x) => x.id} empty="Нет данных о компонентах" />
              </Card>
              <Card title="Изменения по бизнес-сервисам (влияние)">
                <DataTable columns={deltaCols(2)} rows={view.items.services} rowKey={(x) => x.id} empty="Нет данных о бизнес-сервисах" />
              </Card>
              <Card title="Изменения доступности бизнес-сервисов">
                <DataTable columns={deltaCols(3, true)} rows={view.items.serviceAvailability} rowKey={(x) => x.id} empty="Нет данных о доступности" />
              </Card>
            </>
          )}
          {serverScalars.length > 0 && (
            <Card title="Технические значения">
              <details>
                <summary>Показать ответ /simulation-comparisons</summary>
                <dl className="kv">
                  {serverScalars.map(([k, v]) => (
                    <div className="kv__row" key={k}><dt><code>{k}</code></dt><dd className="mono break">{String(v)}</dd></div>
                  ))}
                </dl>
              </details>
            </Card>
          )}
          <p className="small muted">
            Открыть запуски: <Link to={`/console/simulation/runs/${baselineId}`}>запуск без мер</Link> · <Link to={`/console/simulation/runs/${treatedId}`}>запуск с мерами защиты</Link>
          </p>
        </>
      )}
    </>
  );
}
