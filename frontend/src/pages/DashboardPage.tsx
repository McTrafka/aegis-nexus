import { Link } from 'react-router';
import { useHealth, useMlDatasets, useMlModels, useModels, useRuns } from '../api/queries';
import type { InfraModel, SimulationRun } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { Card, DateTime, Id, PageHeader, Spinner, Stat, StatusBadge } from '../components/ui';
import { formatNumber } from '../lib/format';
import type { ListPage } from '../lib/list';

function count<T>(q: { data?: ListPage<T>; isLoading: boolean; isError: boolean }, filter?: (x: T) => boolean) {
  if (q.isLoading) return <Spinner inline label="" />;
  if (q.isError || !q.data) return '—';
  if (filter) return q.data.items.filter(filter).length;
  return q.data.total ?? q.data.items.length;
}

const byDateDesc = <T extends { created_at?: string; published_at?: string; updated_at?: string }>(a: T, b: T) =>
  String(b.published_at ?? b.created_at ?? b.updated_at ?? '').localeCompare(String(a.published_at ?? a.created_at ?? a.updated_at ?? ''));

export function DashboardPage() {
  const models = useModels();
  const runs = useRuns();
  const datasets = useMlDatasets();
  const mlModels = useMlModels();
  const health = useHealth();

  const runCols: Column<SimulationRun>[] = [
    { key: 'id', header: 'Запуск', render: (r) => <Link to={`/runs/${r.id}`} className="mono">{r.id.slice(0, 8)}</Link> },
    { key: 'status', header: 'Статус', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'mode', header: 'Режим', render: (r) => r.mode ?? '—' },
    { key: 'cs', header: 'Тип', render: (r) => (r.control_set_id ? 'Treated' : 'Baseline') },
    { key: 'impact', header: 'Impact', align: 'right', render: (r) => formatNumber(r.impact_score) },
    { key: 'created', header: 'Создан', render: (r) => <DateTime value={r.created_at} /> },
  ];
  const modelCols: Column<InfraModel>[] = [
    { key: 'name', header: 'Модель', render: (m) => <Link to={`/models/${m.id}`}>{m.name}</Link> },
    { key: 'v', header: 'Версия', render: (m) => m.version ?? '—' },
    { key: 'id', header: 'ID', render: (m) => <Id value={m.id} /> },
    { key: 'pub', header: 'Опубликована', render: (m) => <DateTime value={m.published_at ?? m.updated_at} /> },
  ];

  const recentRuns = runs.data ? [...runs.data.items].sort(byDateDesc).slice(0, 6) : undefined;
  const recentPublished = models.data ? models.data.items.filter((m) => m.status === 'published').sort(byDateDesc).slice(0, 6) : undefined;
  const healthStatus = health.isError ? 'down' : String(health.data?.status ?? (health.isLoading ? '…' : 'ok'));

  return (
    <>
      <PageHeader title="Обзор" subtitle="Состояние моделей, запусков и Synthetic ML" />
      <div className="stats-grid">
        <Stat label="Инфраструктурные модели" value={count(models)} />
        <Stat label="Запуски" value={count(runs)} />
        <Stat label="Завершённые запуски" value={count<SimulationRun>(runs, (r) => r.status === 'completed')} tone="ok" />
        <Stat label="Запуски с контролями" value={count<SimulationRun>(runs, (r) => !!r.control_set_id)} tone="accent" />
        <Stat label="ML-датасеты" value={count(datasets)} hint="synthetic" />
        <Stat label="ML-модели" value={count(mlModels)} hint="synthetic" />
        <Stat
          label="Состояние API"
          value={<StatusBadge status={healthStatus.toLowerCase()} />}
          hint={health.data?.version ? `версия ${String(health.data.version)}` : undefined}
          tone={health.isError ? 'error' : undefined}
        />
      </div>
      {runs.data && runs.data.total !== null && runs.data.total > runs.data.items.length && (
        <p className="muted small">Счётчики по статусам рассчитаны по первым {runs.data.items.length} запускам из {runs.data.total}.</p>
      )}

      <div className="grid-2">
        <Card title="Последние запуски" actions={<Link to="/runs" className="btn btn--sm btn--ghost">Все запуски</Link>}>
          <DataTable columns={runCols} rows={recentRuns} rowKey={(r) => r.id} loading={runs.isLoading} error={runs.error} onRetry={() => runs.refetch()} empty="Запусков пока нет" />
        </Card>
        <Card title="Последние опубликованные модели" actions={<Link to="/models?status=published" className="btn btn--sm btn--ghost">Все модели</Link>}>
          <DataTable columns={modelCols} rows={recentPublished} rowKey={(m) => m.id} loading={models.isLoading} error={models.error} onRetry={() => models.refetch()} empty="Опубликованных моделей нет" />
        </Card>
      </div>
    </>
  );
}
