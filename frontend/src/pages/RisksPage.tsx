import type { RiskRead } from '../api/types';
import { useRiskDashboard, useRisks } from '../api/queries';
import { section } from '../navigation';
import { Kpi, NotInApi } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, PageHeader, StatusBadge } from '../components/ui';
import { MlSection } from './MlPage';
import { label, RISK_CATEGORY_LABEL } from '../lib/labels';

const columns: Column<RiskRead>[] = [
  { key: 'code', header: 'Код', render: (r) => <span className="mono">{r.code}</span> },
  { key: 'title', header: 'Риск', render: (r) => r.title },
  { key: 'category', header: 'Категория', render: (r) => label(RISK_CATEGORY_LABEL, r.category) },
  { key: 'inherent', header: 'До мер', render: (r) => r.latest_inherent_score === null ? '—' : <><strong>{r.latest_inherent_score}</strong> <StatusBadge status={r.latest_inherent_band} /></> },
  { key: 'residual', header: 'После мер', render: (r) => r.latest_residual_score === null ? '—' : <><strong>{r.latest_residual_score}</strong> <StatusBadge status={r.latest_residual_band} /></> },
  { key: 'status', header: 'Статус', render: (r) => <StatusBadge status={r.status} /> },
  { key: 'actions', header: 'Меры', render: (r) => `${r.open_action_count} / ${r.action_count}` },
];

/** Подразделы «Риски и реагирование» — из общей навигации (src/navigation.ts). */
export const RISK_NAV = section('risks').items ?? [];

export function RisksPage() {
  const dashboard = useRiskDashboard();
  const risks = useRisks();
  const critical = dashboard.data?.by_band.critical ?? 0;

  return (
    <>
      <PageHeader title="Риски и реагирование" subtitle="Оценка последствий и выбор мер защиты" />

      <div className="kpis">
        <Kpi icon="alert" label="Критические риски" tone="coral" value={critical} loading={dashboard.isLoading} />
        <Kpi icon="shield" label="Открытые меры" value={dashboard.data?.open_actions} loading={dashboard.isLoading} />
        <Kpi icon="clock" label="Просрочено" tone="amber" value={dashboard.data?.overdue_actions} loading={dashboard.isLoading} />
        <Kpi icon="chart" label="Всего рисков" tone="steel" value={dashboard.data?.total} loading={dashboard.isLoading} />
      </div>

      {(dashboard.error || risks.error) && <ErrorPanel error={dashboard.error ?? risks.error} onRetry={() => { dashboard.refetch(); risks.refetch(); }} />}

      <Card title="Реестр информационных рисков">
        <DataTable
          columns={columns}
          rows={risks.data?.items}
          rowKey={(r) => r.id}
          loading={risks.isLoading}
          empty="Риски пока не зарегистрированы"
        />
      </Card>

      <div className="grid-2">
        <Card title="Ландшафт информационных рисков">
          <div className="kv">
            {Object.entries(dashboard.data?.by_band ?? {}).map(([band, count]) => (
              <div className="kv__row" key={band}><span><StatusBadge status={band} /></span><strong>{count}</strong></div>
            ))}
          </div>
        </Card>
        <Card title="Состояние реестра">
          <div className="kv">
            {Object.entries(dashboard.data?.by_status ?? {}).map(([status, count]) => (
              <div className="kv__row" key={status}><span><StatusBadge status={status} /></span><strong>{count}</strong></div>
            ))}
          </div>
        </Card>
        <Card title="Моделирование информационных рисков">
          <NotInApi needs={['серверный предварительный расчёт «до/после» без сохранения', 'отдельное подтверждение применения (RSK 04)']} />
        </Card>
        <Card title="План реагирования">
          <p>Меры связаны с рисками, имеют тип ответа, владельца, срок, статус и доказательство выполнения.</p>
          <p className="muted">Открыто: {dashboard.data?.open_actions ?? '—'} · просрочено: {dashboard.data?.overdue_actions ?? '—'}</p>
        </Card>
      </div>

      <MlSection />
    </>
  );
}
