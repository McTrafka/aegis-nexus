import { Link, useNavigate, useSearchParams } from 'react-router';
import { isRunActive, useRuns } from '../api/queries';
import type { RunStatus, SimulationRun } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { Card, DateTime, Id, PageHeader, ProgressBar, StatusBadge } from '../components/ui';
import { formatNumber } from '../lib/format';

const STATUSES: RunStatus[] = ['queued', 'running', 'cancel_requested', 'completed', 'failed', 'cancelled'];

export function runProgress(r: SimulationRun): number | null {
  if (typeof r.progress_percent === 'number') return r.progress_percent;
  if (typeof r.progress === 'number') return r.progress <= 1 ? r.progress * 100 : r.progress;
  if (typeof r.completed_iterations === 'number' && typeof r.iterations === 'number' && r.iterations > 0) {
    return (r.completed_iterations / r.iterations) * 100;
  }
  return null;
}

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get('status') ?? '') as RunStatus | '';
  const q = useRuns(status);
  const { can } = useAuth();
  const navigate = useNavigate();

  const cols: Column<SimulationRun>[] = [
    { key: 'id', header: 'Запуск', render: (r) => <Id value={r.id} /> },
    { key: 'status', header: 'Статус', render: (r) => <StatusBadge status={r.status} /> },
    {
      key: 'progress',
      header: 'Прогресс',
      render: (r) => (isRunActive(r.status) ? <ProgressBar value={runProgress(r)} /> : r.status === 'completed' ? '100 %' : '—'),
    },
    { key: 'mode', header: 'Режим', render: (r) => r.mode ?? '—' },
    { key: 'type', header: 'Тип', render: (r) => (r.control_set_id ? <span className="tag tag--treated">Treated</span> : <span className="tag">Baseline</span>) },
    { key: 'seed', header: 'Seed', render: (r) => <span className="mono">{r.master_seed ?? '—'}</span> },
    { key: 'iter', header: 'Итерации', align: 'right', render: (r) => formatNumber(r.iterations, 0) },
    { key: 'impact', header: 'Impact', align: 'right', render: (r) => formatNumber(r.impact_score) },
    { key: 'created', header: 'Создан', render: (r) => <DateTime value={r.created_at} /> },
    { key: 'open', header: '', render: (r) => <Link to={`/runs/${r.id}`} className="btn btn--sm btn--ghost">Открыть</Link> },
  ];

  return (
    <>
      <PageHeader
        title="Запуски симуляции"
        subtitle="deterministic и Monte Carlo, Baseline и Treated"
        actions={
          <>
            <Link to="/compare" className="btn">Сравнить Baseline/Treated</Link>
            {can('run.create') && <Link to="/runs/new" className="btn btn--primary">Новый запуск</Link>}
          </>
        }
      />
      <Card>
        <div className="toolbar">
          <label htmlFor="run-status">Статус</label>
          <select id="run-status" value={status} onChange={(e) => setParams(e.target.value ? { status: e.target.value } : {}, { replace: true })}>
            <option value="">Все</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          {q.data && <span className="muted small">Найдено: {q.data.total ?? q.data.items.length}</span>}
        </div>
        <DataTable
          caption="Запуски симуляции"
          columns={cols}
          rows={q.data?.items}
          rowKey={(r) => r.id}
          loading={q.isFetching}
          error={q.error}
          onRetry={() => q.refetch()}
          empty="Запусков нет"
          onRowClick={(r) => navigate(`/runs/${r.id}`)}
        />
      </Card>
    </>
  );
}
