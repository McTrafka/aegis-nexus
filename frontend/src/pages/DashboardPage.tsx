import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { useMlDatasets, useMlModels, useModels, useReady, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { ModelRead, RunRead } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, DateTime, Id, PageHeader, Spinner, Stat, StatusBadge } from '../components/ui';
import { readyState } from '../lib/health';

type Q<T> = { data?: T; isLoading: boolean; error: unknown };

/** Счётчик по `total` из ответа; ошибка раздела показывается локально, а не как падение API. */
function counter<T>(q: Q<T>, get: (d: T) => number): ReactNode {
  if (q.isLoading) return <Spinner inline label="" />;
  if (q.error || !q.data) return <span className="muted" title="Ошибка загрузки раздела">—</span>;
  return get(q.data);
}

const newest = <T extends { created_at: string }>(a: T, b: T) => b.created_at.localeCompare(a.created_at);

export function DashboardPage() {
  const models = useModels();
  const runs = useRuns();
  const datasets = useMlDatasets();
  const mlModels = useMlModels();
  const ready = useReady();
  const labels = useLabels();
  const st = readyState(ready);

  const runCols: Column<RunRead>[] = [
    { key: 'id', header: 'Запуск', render: (r) => <Link to={`/runs/${r.id}`} className="mono">{r.id.slice(0, 8)}</Link> },
    { key: 'status', header: 'Статус', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'mode', header: 'Режим', render: (r) => r.mode },
    { key: 'type', header: 'Тип', render: (r) => (r.control_set_id ? 'Treated' : 'Baseline') },
    { key: 'sc', header: 'Сценарий', render: (r) => labels.scenario(r.scenario_version_id) },
    { key: 'created', header: 'Создан', render: (r) => <DateTime value={r.created_at} /> },
  ];
  const modelCols: Column<ModelRead>[] = [
    { key: 'name', header: 'Модель', render: (m) => <Link to={`/models/${m.id}`}>{m.name}</Link> },
    { key: 'v', header: 'Версия', render: (m) => `v${m.version_no}` },
    { key: 'id', header: 'ID', render: (m) => <Id value={m.id} /> },
    { key: 'pub', header: 'Опубликована', render: (m) => <DateTime value={m.published_at} /> },
  ];

  const runItems = runs.data?.items ?? [];
  const partial = runs.data && runs.data.total > runItems.length;
  const recentRuns = runs.data ? [...runItems].sort(newest).slice(0, 6) : undefined;
  const recentPublished = models.data
    ? models.data.items
        .filter((m) => m.status === 'published')
        .sort((a, b) => (b.published_at ?? '').localeCompare(a.published_at ?? ''))
        .slice(0, 6)
    : undefined;

  return (
    <>
      <PageHeader title="Обзор" subtitle="Состояние моделей, запусков и Synthetic ML" />
      <div className="stats-grid">
        <Stat label="Инфраструктурные модели" value={counter(models, (d) => d.total)} />
        <Stat label="Запуски" value={counter(runs, (d) => d.total)} />
        <Stat label="Завершённые запуски" value={counter(runs, (d) => d.items.filter((r) => r.status === 'completed').length)} tone="ok" hint={partial ? `из последних ${runItems.length}` : undefined} />
        <Stat label="Запуски с контролями" value={counter(runs, (d) => d.items.filter((r) => !!r.control_set_id).length)} tone="accent" hint={partial ? `из последних ${runItems.length}` : undefined} />
        <Stat label="ML-датасеты" value={counter(datasets, (d) => d.total)} hint="synthetic" />
        <Stat label="ML-модели" value={counter(mlModels, (d) => d.total)} hint="synthetic" />
        <Stat
          label="Состояние API"
          value={<span className={`health-value health-value--${st.tone}`}>{st.text}</span>}
          hint={ready.data ? `database: ${ready.data.database}` : '/health/ready'}
          tone={st.tone === 'error' ? 'error' : undefined}
        />
      </div>

      {[models, runs, datasets, mlModels].some((q) => q.error) && (
        <div className="stack">
          {models.error && <ErrorPanel error={models.error} compact onRetry={() => models.refetch()} />}
          {runs.error && <ErrorPanel error={runs.error} compact onRetry={() => runs.refetch()} />}
          {datasets.error && <ErrorPanel error={datasets.error} compact onRetry={() => datasets.refetch()} />}
          {mlModels.error && <ErrorPanel error={mlModels.error} compact onRetry={() => mlModels.refetch()} />}
        </div>
      )}

      <div className="grid-2">
        <Card title="Последние запуски" actions={<Link to="/runs" className="btn btn--sm btn--ghost">Все запуски</Link>}>
          <DataTable columns={runCols} rows={recentRuns} rowKey={(r) => r.id} loading={runs.isLoading} empty="Запусков пока нет" />
        </Card>
        <Card title="Последние опубликованные модели" actions={<Link to="/models" className="btn btn--sm btn--ghost">Все модели</Link>}>
          <DataTable columns={modelCols} rows={recentPublished} rowKey={(m) => m.id} loading={models.isLoading} empty="Опубликованных моделей нет" />
        </Card>
      </div>
    </>
  );
}
