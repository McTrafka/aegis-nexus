import { Link, useNavigate, useSearchParams } from 'react-router';
import { isRunActive, PAGE_MAX, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import { RUN_STATUSES, type RunRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { Card, DateTime, Id, PageHeader, Pager, ProgressBar, StatusBadge, statusText } from '../components/ui';
import { formatNumber } from '../lib/format';
import { t } from '../i18n/core';

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get('status') ?? '';
  const offset = Math.max(0, Number(params.get('offset')) || 0);
  const q = useRuns(offset);
  const labels = useLabels();
  const { can } = useAuth();
  const navigate = useNavigate();

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };
  // Фильтра по статусу в контракте нет — фильтруем загруженную страницу
  const rows = q.data?.items.filter((r) => !status || r.status === status);

  const cols: Column<RunRead>[] = [
    { key: 'id', header: t('sim.rnRun'), render: (r) => <Id value={r.id} /> },
    { key: 'status', header: t('sim.gStatus'), render: (r) => <StatusBadge status={r.status} /> },
    {
      key: 'progress',
      header: t('sim.rnProgress'),
      render: (r) => (isRunActive(r.status) ? <ProgressBar value={r.progress_percent} label={t('sim.rnProgressLabel', { phase: r.phase })} /> : `${r.progress_percent} %`),
    },
    { key: 'mode', header: t('sim.gMode'), render: (r) => (r.mode === 'deterministic' ? t('sim.rnModeDet') : r.mode === 'monte_carlo' ? t('sim.rnModeProb') : r.mode) },
    { key: 'type', header: t('sim.rnType'), render: (r) => (r.control_set_id ? <span className="tag tag--treated">{t('sim.rnWithControls')}</span> : <span className="tag">{t('sim.rnNoControls')}</span>) },
    { key: 'scenario', header: t('sim.gScenario'), render: (r) => labels.scenario(r.scenario_version_id) },
    { key: 'params', header: t('sim.rnParams'), render: (r) => labels.parameterSet(r.parameter_set_version_id) },
    { key: 'seed', header: t('sim.rnSeed'), render: (r) => <span className="mono">{r.master_seed}</span> },
    { key: 'iter', header: t('sim.gIterations'), align: 'right', render: (r) => (r.iteration_count === null ? '—' : `${formatNumber(r.iterations_completed ?? 0, 0)} / ${formatNumber(r.iteration_count, 0)}`) },
    { key: 'created', header: t('sim.gCreated'), render: (r) => <DateTime value={r.created_at} /> },
    { key: 'open', header: '', render: (r) => <Link to={`/console/simulation/runs/${r.id}`} className="btn btn--sm btn--ghost">{t('sim.gOpen')}</Link> },
  ];

  return (
    <>
      <PageHeader
        title={t('sim.rnTitle')}
        subtitle={t('sim.rnSubtitle')}
        actions={
          <>
            <Link to="/console/simulation/compare" className="btn">{t('sim.rnCompare')}</Link>
            {can('POST /api/v1/simulation-runs') && <Link to="/console/simulation" className="btn btn--primary">{t('sim.gNewRun')}</Link>}
          </>
        }
      />
      <Card>
        <div className="toolbar">
          <label htmlFor="run-status">{t('sim.gStatus')}</label>
          <select id="run-status" value={status} onChange={(e) => setParam('status', e.target.value)}>
            <option value="">{t('sim.gAll')}</option>
            {RUN_STATUSES.map((s) => <option key={s} value={s}>{statusText(s)}</option>)}
          </select>
          {q.data && <span className="muted small">{t('sim.rnTotal', { n: q.data.total })}</span>}
        </div>
        <DataTable
          caption={t('sim.rnTitle')}
          columns={cols}
          rows={rows}
          rowKey={(r) => r.id}
          loading={q.isFetching}
          error={q.error}
          onRetry={() => q.refetch()}
          empty={status ? t('sim.rnEmptyStatus', { status }) : t('sim.rnEmpty')}
          onRowClick={(r) => navigate(`/console/simulation/runs/${r.id}`)}
        />
        {q.data && <Pager offset={offset} limit={PAGE_MAX} total={q.data.total} onChange={(o) => setParam('offset', o ? String(o) : '')} />}
      </Card>
    </>
  );
}
