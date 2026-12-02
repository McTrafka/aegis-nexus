import type { ReactNode } from 'react';
import type { CascadeStep, ComponentState, NormalizedResult, ServiceImpact } from '../lib/result';
import { flatten } from '../lib/csv';
import { formatDataLoss, formatDuration, formatMinutes, formatNumber, formatPercent, formatRecovery, shortId } from '../lib/format';
import { AvailabilityChart, CascadeChart, ContributionChart, DistributionChart } from './Charts';
import { DataTable, type Column } from './DataTable';
import { Card, Checksum, KeyValue, Notice, Stat, StatusBadge, statusText } from './ui';
import { serviceLabel } from '../lib/names';
import { translateAssumption } from '../lib/assumptions';
import { DETERMINISTIC_NOTE, DETERMINISTIC_TITLE, isDeterministic, isMonteCarlo, monteCarloShape } from '../lib/executionSemantics';

const compCols: Column<ComponentState>[] = [
  { key: 'name', header: 'Компонент', render: (c) => <>{c.name} {c.id !== c.name && <span className="muted mono small" title={c.id}>{shortId(c.id)}</span>}</> },
  { key: 'state', header: 'Состояние', render: (c) => <StatusBadge status={c.state} /> },
  { key: 'pf', header: 'P(отказ)', align: 'right', render: (c) => formatPercent(c.failureProbability, 2, true) },
  { key: 'contrib', header: 'Вклад в риск', align: 'right', render: (c) => formatNumber(c.contribution, 3) },
  { key: 'down', header: 'Простой', align: 'right', render: (c) => formatDuration(c.downtime) },
];

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Название сервиса: из каталога модели, иначе из результата; UUID остаётся только в подсказке. */
export function serviceDisplayName(s: Pick<ServiceImpact, 'id' | 'name'>, names?: ReadonlyMap<string, string>): string {
  const known = names?.get(s.id);
  if (known) return known;
  return s.name && s.name !== s.id && !UUID_RE.test(s.name) ? s.name : 'Бизнес-сервис';
}

const svcCols = (names?: ReadonlyMap<string, string>): Column<ServiceImpact>[] => [
  { key: 'name', header: 'Бизнес-сервис', render: (s) => <span title={s.id}>{serviceDisplayName(s, names)}</span> },
  { key: 'avail', header: 'Доступность', align: 'right', render: (s) => formatPercent(s.availability, 3, true) },
  { key: 'impact', header: 'Влияние', align: 'right', render: (s) => formatNumber(s.impact) },
  { key: 'rto', header: 'Целевое RTO', align: 'right', render: (s) => formatMinutes(s.rto) },
  { key: 'rpo', header: 'Целевое RPO', align: 'right', render: (s) => formatMinutes(s.rpo) },
  { key: 'rec', header: 'Расчётное время восстановления', align: 'right', render: (s) => formatRecovery(s.recoveryMinutes, s.hadImpact) },
  { key: 'loss', header: 'Расчётная потеря данных', align: 'right', render: (s) => formatDataLoss(s.dataLossMinutes) },
  { key: 'first', header: 'Первое влияние, шаг', align: 'right', render: (s) => (s.firstImpactStep === null ? '—' : formatNumber(s.firstImpactStep, 0)) },
];

export function ResultView({
  result,
  isTreated,
  cascade,
  exportSlot,
  serviceNames,
}: {
  result: NormalizedResult;
  isTreated: boolean;
  /** Каскад из /cascade-trace; если не передан — из самого результата. */
  cascade?: CascadeStep[] | null;
  exportSlot?: ReactNode;
  /** Названия бизнес-сервисов модели (id → name); без них UUID заменяется общей подписью. */
  serviceNames?: ReadonlyMap<string, string>;
}) {
  const r = result;
  const steps = cascade && cascade.length ? cascade : r.cascade;
  const deterministic = isDeterministic(r);
  const isMc = !deterministic && (isMonteCarlo(r) || r.distribution.length > 0);
  const shape = isMc ? monteCarloShape(r, (v) => formatNumber(v), (v) => formatPercent(v, 1, true)) : [];
  const ci = r.confidenceInterval;

  return (
    <>
      <div className="result-head">
        <div className="result-head__marks">
          {r.synthetic !== false && <span className="tag tag--synthetic">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>}
          {r.publicationStatus && <StatusBadge status={r.publicationStatus} />}
          {isTreated ? <span className="tag tag--treated">С мерами защиты</span> : <span className="tag">Базовый сценарий</span>}
        </div>
        <div className="result-head__actions">{exportSlot}</div>
      </div>

      {deterministic && (
        <div data-testid="deterministic-semantics"><Notice tone="info"><strong>{DETERMINISTIC_TITLE}.</strong> {DETERMINISTIC_NOTE}</Notice></div>
      )}

      <div className="stats-grid">
        <Stat label="Показатель последствий (impact score)" value={formatNumber(r.impactScore)} tone="accent" hint={r.mean !== null && r.impactScore !== r.mean ? `среднее ${formatNumber(r.mean)}` : undefined} />
        {shape.filter((row) => row.key !== 'zero_impact').map((row) => (
          <Stat key={row.key} label={row.key} value={row.text} hint={row.hasData ? undefined : row.hint} tone={row.hasData ? undefined : 'warn'} />
        ))}
        {isMc && <Stat label="p50" value={formatNumber(r.quantiles?.p50)} />}
        {isMc && <Stat label="p90" value={formatNumber(r.quantiles?.p90)} tone="warn" />}
        {isMc && <Stat label="p95" value={formatNumber(r.quantiles?.p95)} tone="error" />}
        {isMc && (
          <Stat
            label={`Доверительный интервал${ci?.level ? ` ${formatPercent(ci.level, 0, true)}` : ''}`}
            value={ci ? `${formatNumber(ci.lower)} – ${formatNumber(ci.upper)}` : '—'}
          />
        )}
        {shape.filter((row) => row.key === 'zero_impact').map((row) => (
          <Stat key={row.key} label={row.label} value={row.text} hint={row.hint} tone={row.hasData ? undefined : 'warn'} />
        ))}
        <Stat label="Целевое RTO" value={formatDuration(r.rto, r.timeUnit)} />
        <Stat label="Целевое RPO" value={formatDuration(r.rpo, r.timeUnit)} />
        <Stat label="События каскада" value={formatNumber(r.traceEventCount, 0)} />
      </div>

      {r.warnings.length > 0 && (
        <Notice tone="warn">
          <strong>Предупреждения ({r.warnings.length})</strong>
          <ul>{r.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </Notice>
      )}

      <div className="grid-2">
        <Card title="Распределение (метод Монте-Карло)">
          <DistributionChart bins={r.distribution} quantiles={r.quantiles} />
        </Card>
        <Card title="Вклад компонентов в риск">
          <ContributionChart components={r.components} />
        </Card>
        <Card title="Доступность бизнес-сервисов">
          <AvailabilityChart services={r.services.map((x) => ({ ...x, name: serviceLabel(x, serviceNames) }))} />
        </Card>
        <Card title="Каскад событий по шагам">
          <CascadeChart steps={steps} />
        </Card>
      </div>

      <Card title="Влияние на бизнес-сервисы">
        <DataTable columns={svcCols(serviceNames)} rows={r.services} rowKey={(s) => s.id} empty="Нет данных о бизнес-сервисах" />
      </Card>
      <Card title="Состояние компонентов">
        <DataTable columns={compCols} rows={r.components} rowKey={(c) => c.id} empty="Нет данных о компонентах" />
      </Card>

      <div className="grid-2">
        <Card title="Допущения">
          {r.assumptions.length ? <ul className="plain-list">{r.assumptions.map((a, i) => {
            const t = translateAssumption(a);
            return t.known
              ? <li key={i} title={t.original}>{t.text}</li>
              : <li key={i}>{t.text} <span className="muted small">(исходный текст)</span></li>;
          })}</ul> : <span className="muted">Не переданы</span>}
        </Card>
        <Card title="Происхождение результата">
          <KeyValue
            items={[
              ['Контрольная сумма результата', <Checksum value={r.checksum} />],
              ['Главный seed', <span className="mono">{r.seed ?? '—'}</span>],
              ['Итерации', formatNumber(r.iterations, 0)],
              ...flatten(r.provenance ?? {})
                .filter(([k]) => !['master_seed', 'seed', 'iterations', 'checksum'].includes(k))
                .slice(0, 40)
                .map(([k, v]) => [<code key={k}>{k}</code>, <span className="mono break" title={typeof v === 'string' && statusText(v) !== v ? v : undefined}>{v === null || v === undefined ? '—' : statusText(String(v))}</span>] as [ReactNode, ReactNode]),
            ]}
          />
        </Card>
      </div>
    </>
  );
}
