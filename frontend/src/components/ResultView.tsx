import type { ReactNode } from 'react';
import type { ComponentState, NormalizedResult, ServiceImpact } from '../lib/result';
import { flatten, toCsv } from '../lib/csv';
import { downloadCsv, downloadJson } from '../lib/download';
import { formatDuration, formatNumber, formatPercent } from '../lib/format';
import { AvailabilityChart, CascadeChart, ContributionChart, DistributionChart } from './Charts';
import { DataTable, type Column } from './DataTable';
import { Card, Checksum, KeyValue, Notice, Stat, StatusBadge } from './ui';

export function resultToCsv(r: NormalizedResult): string {
  const rows: Array<Array<string | number | null>> = [];
  const s = (k: string, v: string | number | null) => rows.push(['summary', k, '', v, null, null, null]);
  s('run_id', r.runId);
  s('mode', r.mode);
  s('impact_score', r.impactScore);
  s('p50', r.quantiles?.p50 ?? null);
  s('p90', r.quantiles?.p90 ?? null);
  s('p95', r.quantiles?.p95 ?? null);
  s('ci_level', r.confidenceInterval?.level ?? null);
  s('ci_lower', r.confidenceInterval?.lower ?? null);
  s('ci_upper', r.confidenceInterval?.upper ?? null);
  s('rto', r.rto);
  s('rpo', r.rpo);
  s('trace_event_count', r.traceEventCount);
  s('master_seed', r.seed);
  s('iterations', r.iterations);
  s('checksum', r.checksum);
  s('synthetic', r.synthetic === null ? null : String(r.synthetic));
  for (const c of r.components) rows.push(['component', c.id, c.name, c.state, c.contribution, c.failureProbability, c.downtime]);
  for (const x of r.services) rows.push(['business_service', x.id, x.name, x.availability, x.impact, x.rto, x.rpo]);
  for (const b of r.distribution) rows.push(['distribution', b.label, '', b.from, b.to, b.count, null]);
  for (const w of r.warnings) rows.push(['warning', '', '', w, null, null, null]);
  for (const a of r.assumptions) rows.push(['assumption', '', '', a, null, null, null]);
  for (const [k, v] of flatten(r.provenance ?? {})) rows.push(['provenance', k, '', v === undefined ? null : (v as string | number | null), null, null, null]);
  // Колонки v1..v4 зависят от section — расшифровка в README
  return toCsv(['section', 'key', 'name', 'v1', 'v2', 'v3', 'v4'], rows);
}

const compCols: Column<ComponentState>[] = [
  { key: 'name', header: 'Компонент', render: (c) => <>{c.name} <span className="muted mono small">{c.id !== c.name ? c.id : ''}</span></> },
  { key: 'state', header: 'Состояние', render: (c) => <StatusBadge status={c.state} /> },
  { key: 'pf', header: 'P(отказ)', align: 'right', render: (c) => formatPercent(c.failureProbability, 2, true) },
  { key: 'contrib', header: 'Вклад в риск', align: 'right', render: (c) => formatNumber(c.contribution, 3) },
  { key: 'down', header: 'Простой', align: 'right', render: (c) => formatDuration(c.downtime) },
];

const svcCols: Column<ServiceImpact>[] = [
  { key: 'name', header: 'Бизнес-сервис', render: (s) => s.name },
  { key: 'avail', header: 'Доступность', align: 'right', render: (s) => formatPercent(s.availability, 3, true) },
  { key: 'impact', header: 'Влияние', align: 'right', render: (s) => formatNumber(s.impact) },
  { key: 'rto', header: 'RTO', align: 'right', render: (s) => formatDuration(s.rto) },
  { key: 'rpo', header: 'RPO', align: 'right', render: (s) => formatDuration(s.rpo) },
];

export function ResultView({ result, raw, fileBase }: { result: NormalizedResult; raw: unknown; fileBase: string }) {
  const r = result;
  const isMc = r.mode === 'monte_carlo' || r.distribution.length > 0 || r.quantiles !== null;
  const ci = r.confidenceInterval;

  return (
    <>
      <div className="result-head">
        <div className="result-head__marks">
          {r.synthetic !== false && <span className="tag tag--synthetic">SYNTHETIC</span>}
          {r.publicationStatus && <StatusBadge status={r.publicationStatus} />}
          {r.controlSetId ? <span className="tag tag--treated">Treated</span> : <span className="tag">Baseline</span>}
        </div>
        <div className="result-head__actions">
          <button type="button" className="btn btn--sm" onClick={() => downloadJson(raw, `${fileBase}.json`)}>Экспорт JSON</button>
          <button type="button" className="btn btn--sm" onClick={() => downloadCsv(resultToCsv(r), `${fileBase}.csv`)}>Экспорт CSV</button>
        </div>
      </div>

      <div className="stats-grid">
        <Stat label="Impact score" value={formatNumber(r.impactScore)} tone="accent" hint={r.mean !== null && r.impactScore !== r.mean ? `mean ${formatNumber(r.mean)}` : undefined} />
        {isMc && <Stat label="p50" value={formatNumber(r.quantiles?.p50)} />}
        {isMc && <Stat label="p90" value={formatNumber(r.quantiles?.p90)} tone="warn" />}
        {isMc && <Stat label="p95" value={formatNumber(r.quantiles?.p95)} tone="error" />}
        {isMc && (
          <Stat
            label={`Доверительный интервал${ci?.level ? ` ${formatPercent(ci.level, 0, true)}` : ''}`}
            value={ci ? `${formatNumber(ci.lower)} – ${formatNumber(ci.upper)}` : '—'}
          />
        )}
        <Stat label="RTO" value={formatDuration(r.rto, r.timeUnit)} />
        <Stat label="RPO" value={formatDuration(r.rpo, r.timeUnit)} />
        <Stat label="Trace events" value={formatNumber(r.traceEventCount, 0)} />
      </div>

      {r.warnings.length > 0 && (
        <Notice tone="warn">
          <strong>Предупреждения ({r.warnings.length})</strong>
          <ul>{r.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Notice>
      )}

      <div className="grid-2">
        <Card title="Распределение Monte Carlo">
          <DistributionChart bins={r.distribution} quantiles={r.quantiles} />
        </Card>
        <Card title="Вклад компонентов в риск">
          <ContributionChart components={r.components} />
        </Card>
        <Card title="Доступность бизнес-сервисов">
          <AvailabilityChart services={r.services} />
        </Card>
        <Card title="Каскад событий по шагам">
          <CascadeChart steps={r.cascade} />
        </Card>
      </div>

      <Card title="Влияние на бизнес-сервисы">
        <DataTable columns={svcCols} rows={r.services} rowKey={(s) => s.id} empty="Нет данных о бизнес-сервисах" />
      </Card>
      <Card title="Состояние компонентов">
        <DataTable columns={compCols} rows={r.components} rowKey={(c) => c.id} empty="Нет данных о компонентах" />
      </Card>

      <div className="grid-2">
        <Card title="Допущения">
          {r.assumptions.length ? <ul className="plain-list">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul> : <span className="muted">Не переданы</span>}
        </Card>
        <Card title="Provenance">
          <KeyValue
            items={[
              ['Checksum результата', <Checksum value={r.checksum} />],
              ['Master seed', <span className="mono">{r.seed ?? '—'}</span>],
              ['Итерации', formatNumber(r.iterations, 0)],
              ...flatten(r.provenance ?? {})
                .filter(([k]) => !['master_seed', 'seed', 'iterations', 'checksum'].includes(k))
                .slice(0, 40)
                .map(([k, v]) => [<code key={k}>{k}</code>, <span className="mono break">{v === null || v === undefined ? '—' : String(v)}</span>] as [ReactNode, ReactNode]),
            ]}
          />
        </Card>
      </div>
    </>
  );
}
