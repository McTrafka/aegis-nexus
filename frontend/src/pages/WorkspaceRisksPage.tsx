// Рабочая панель: список рисков для работы (/workspace/risks).
//
// Источник — только GET /api/v1/risks (limit ≤ 200 по контракту). Сортировка, фильтры и признак
// «требует внимания» — src/lib/riskCard.ts. Просрочка мер по одному RiskRead не определяется,
// поэтому в списке не показывается (она видна в карточке риска по GET /risks/{id}/actions).
// Страница только читает данные: никаких POST/PATCH/PUT/DELETE.

import { Link, useSearchParams } from 'react-router';
import { useRisks } from '../api/queries';
import type { RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { rolesAllowed } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { labelCap, RISK_CATEGORY_LABEL, RISK_STATUS_LABEL, roleLabel } from '../lib/labels';
import { TO_CONSOLE } from '../lib/overview';
import {
  attentionText,
  bandText,
  coverageNote,
  currentBand,
  filterRisks,
  parseView,
  RISK_VIEWS,
  scoreText,
  sortRisks,
  viewCounts,
  type RiskView,
} from '../lib/riskCard';
import { consoleAvailable } from '../navigation';
import { ROUTES, workspaceUrl } from '../routes';

const ToConsole = () => <span className="to-console">{TO_CONSOLE}</span>;

const EMPTY_VIEW: Record<RiskView, string> = {
  active: 'Активных рисков нет.',
  attention: 'Рисков, требующих внимания, нет.',
  settled: 'Принятых и закрытых рисков нет.',
  all: 'Риски пока не зарегистрированы.',
};

function Score({ value, band, title }: { value: number | null; band: string | null; title: string }) {
  return (
    <span className="risk-row__score" title={band ? `${title}: ${band}` : title}>
      <span className="risk-row__score-label">{title}</span>
      {value === null ? (
        <span className="muted">нет оценки</span>
      ) : (
        <>
          <strong>{scoreText(value)}</strong> <StatusBadge status={band} label={bandText(band)} />
        </>
      )}
    </span>
  );
}

function RiskRow({ r }: { r: RiskRead }) {
  const attention = attentionText(r);
  const band = currentBand(r);
  return (
    <li>
      <Link className={`risk-row ${attention ? 'risk-row--attention' : ''}`} to={workspaceUrl.risk(r.id)} data-testid="risk-row">
        <span className="risk-row__main">
          <span className="risk-row__title">
            <span className="mono risk-row__code">{r.code}</span> {r.title}
          </span>
          <span className="risk-row__meta">
            <span title={r.category}>{labelCap(RISK_CATEGORY_LABEL, r.category)}</span>
            {' · '}
            <span title={r.status}>{labelCap(RISK_STATUS_LABEL, r.status)}</span>
            {' · '}
            <span>открытых мер: {r.open_action_count}</span>
          </span>
          {attention && (
            <span className="risk-row__attention" data-testid="risk-attention">
              <Icon name="alert" size={14} /> Требует внимания: {attention}
            </span>
          )}
        </span>
        <span className="risk-row__scores" title={`Текущий уровень: ${band ? bandText(band) : 'нет оценки'}`}>
          <Score value={r.latest_inherent_score} band={r.latest_inherent_band} title="До мер" />
          <Score value={r.latest_residual_score} band={r.latest_residual_band} title="После мер" />
        </span>
        <Icon name="chevronRight" />
      </Link>
    </li>
  );
}

export function WorkspaceRisksPage() {
  const { can } = useAuth();
  if (!can('GET /api/v1/risks')) {
    const roles = rolesAllowed('GET /api/v1/risks').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title="Риски" />
        <Card>
          <Notice tone="warn">У вашей роли нет права просматривать реестр рисков. Просмотр доступен: {roles || '—'}.</Notice>
          <Link to={ROUTES.workspace} className="btn">Вернуться к обзору</Link>
        </Card>
      </>
    );
  }
  return <RisksList />;
}

function RisksList() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const view = parseView(params.get('view'));
  const risks = useRisks(true);
  const items = risks.data?.items ?? [];
  const counts = viewCounts(items);
  const shown = sortRisks(filterRisks(items, view));
  const note = risks.data ? coverageNote(items.length, risks.data.total) : null;
  const toConsole = consoleAvailable(can);

  const setView = (v: RiskView) => {
    const next = new URLSearchParams(params);
    if (v === 'active') next.delete('view');
    else next.set('view', v);
    setParams(next, { replace: true });
  };

  let body;
  if (risks.isLoading) body = <Spinner label="Загрузка реестра рисков…" />;
  else if (risks.error && !risks.data) body = <ErrorPanel error={risks.error} onRetry={() => risks.refetch()} />;
  else if (!items.length) {
    body = (
      <EmptyState>
        Риски пока не зарегистрированы.
        {toConsole && (
          <>
            {' '}
            Реестр рисков ведётся в <Link to={ROUTES.risks}>Технической консоли <ToConsole /></Link>.
          </>
        )}
      </EmptyState>
    );
  } else {
    body = (
      <>
        {risks.error && <ErrorPanel error={risks.error} compact onRetry={() => risks.refetch()} />}
        {note && (
          <p className="small muted" data-testid="risks-coverage">
            {note}
          </p>
        )}
        {shown.length ? (
          <ul className="risk-list" aria-label="Риски">
            {shown.map((r) => (
              <RiskRow key={r.id} r={r} />
            ))}
          </ul>
        ) : (
          <EmptyState>{EMPTY_VIEW[view]}</EmptyState>
        )}
      </>
    );
  }

  return (
    <>
      <PageHeader title="Риски" subtitle="Оценки до и после мер, меры реагирования и что требует внимания" />
      <Card>
        <div className="seg" role="group" aria-label="Какие риски показать">
          {RISK_VIEWS.map((v) => (
            <button
              key={v.id}
              type="button"
              className={`seg__btn ${view === v.id ? 'seg__btn--active' : ''}`}
              aria-pressed={view === v.id}
              onClick={() => setView(v.id)}
            >
              {v.label}
              {risks.data && <span className="seg__count">{counts[v.id]}</span>}
            </button>
          ))}
        </div>
        <p className="small muted">
          Порядок: активные критические, высокие, без оценки, без открытых мер, остальные активные; принятые и закрытые — в конце. Уровень — после мер, если
          остаточный риск оценён, иначе до мер. Просроченные меры видны в карточке риска.
        </p>
        {body}
      </Card>
    </>
  );
}
