import type { RiskRead } from '../api/types';
import { useRiskDashboard, useRisks } from '../api/queries';
import { section } from '../navigation';
import { Kpi } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, PageHeader, StatusBadge } from '../components/ui';
import { MlSection } from './MlPage';
import { label, RISK_CATEGORY_LABEL } from '../lib/labels';
import { bandBreakdown } from '../lib/overview';

const columns: Column<RiskRead>[] = [
  { key: 'code', header: 'Код', render: (r) => <span className="mono nowrap" data-testid="risk-code">{r.code}</span> },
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
  const landscape = dashboard.data ? bandBreakdown(dashboard.data) : [];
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
          <div className="kv kv--counts" data-testid="risk-landscape">
            {landscape.map((row) => (
              <div className="kv__row" key={row.band}>
                <span><StatusBadge status={row.band} label={row.label} /></span>
                <strong>{row.count}</strong>
              </div>
            ))}
          </div>
          <p className="small muted">
            Считаются все риски реестра, включая принятые и закрытые, как в карточке «Всего рисков». Уровень — по последней оценке; риски без оценки вынесены в отдельную строку.
          </p>
        </Card>
        <Card title="Состояние реестра">
          <div className="kv kv--counts">
            {Object.entries(dashboard.data?.by_status ?? {}).map(([status, count]) => (
              <div className="kv__row" key={status}><span><StatusBadge status={status} /></span><strong>{count}</strong></div>
            ))}
          </div>
        </Card>
        {/* Блок «Моделирование информационных рисков» скрыт: в контракте 0.22.0 нет серверного расчёта «до/после»
            без сохранения и отдельного подтверждения применения (RSK 04). Вернуть, когда появятся. */}
        <Card title="План реагирования">
          <p>Меры связаны с рисками, имеют тип ответа, владельца, срок, статус и доказательство выполнения.</p>
          <p className="muted">Открыто: {dashboard.data?.open_actions ?? '—'} · просрочено: {dashboard.data?.overdue_actions ?? '—'}</p>
        </Card>
      </div>

      <MlSection />
    </>
  );
}
