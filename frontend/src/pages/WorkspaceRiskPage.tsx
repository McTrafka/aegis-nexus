// Рабочая панель: карточка риска для владельца (/workspace/risks/:riskId).
//
// Источники (только GET, независимые — ошибка одного не скрывает остальные):
//  - GET /risks/{risk_id}              — сам риск (основной источник; без него карточки нет);
//  - GET /risks/{risk_id}/assessments  — история оценок;
//  - GET /risks/{risk_id}/actions      — меры реагирования;
//  - GET /models/{model_id}            — название модели и её статус (только если роль может читать модели);
//  - GET /models/{model_id}/components — названия активов (только если роль может читать состав модели).
// Страница read-only: при открытии не выполняется ни один POST, PATCH, PUT или DELETE.
// UUID и служебные поля — только в свёрнутых «Технических деталях».

import { assetTypeLabel } from '../lib/infrastructureView';
import { useMemo, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';
import { useAllComponents, useModelInfo, useRisk, useRiskActions, useRiskAssessments } from '../api/queries';
import { isApiError } from '../api/problem';
import type { ActionRead, AssessmentRead, RiskRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import {
  ACTION_STATUS_LABEL,
  ACTION_TYPE_LABEL,
  CRITICALITY_LABEL,
  labelCap,
  MODEL_STATUS_LABEL,
  label,
  RISK_CATEGORY_LABEL,
  RISK_STATUS_LABEL,
  roleLabel,
} from '../lib/labels';
import {
  actionGroup,
  actionsSummary,
  assessmentTrend,
  assetsHeadline,
  assetsState,
  bandText,
  evidenceText,
  factorsText,
  formatDueDate,
  isOverdue,
  localToday,
  nextStep,
  ownerText,
  scoreText,
  sortActions,
  sortAssessments,
  unknownAssetsText,
  type AssetsState,
} from '../lib/riskCard';
import { consoleAvailable } from '../navigation';
import { ROUTES, workspaceUrl } from '../routes';

function BackLink() {
  return (
    <Link to={ROUTES.workspaceRisks} className="btn btn--ghost">
      Ко всем рискам
    </Link>
  );
}

export function WorkspaceRiskPage() {
  const { riskId = '' } = useParams();
  const { can } = useAuth();
  if (!can('GET /api/v1/risks/{risk_id}')) {
    const roles = rolesAllowed('GET /api/v1/risks/{risk_id}').map(roleLabel).join(', ');
    return (
      <>
        <PageHeader title="Риск" />
        <Card>
          <Notice tone="warn">У вашей роли нет права просматривать риски. Просмотр доступен: {roles || '—'}.</Notice>
          <Link to={ROUTES.workspace} className="btn">Вернуться к обзору</Link>
        </Card>
      </>
    );
  }
  return <RiskView riskId={riskId} />;
}

/** Локальная ошибка вторичного источника: блок называет источник и даёт повторить, остальное работает. */
function SourceError({ what, note, error, onRetry }: { what: string; note?: string; error: unknown; onRetry: () => void }) {
  const forbidden = isApiError(error) && error.status === 403;
  return (
    <div className="source-error" role="alert">
      <strong>{forbidden ? `Нет доступа: ${what}.` : `Не удалось загрузить: ${what}.`}</strong>
      {note && <span className="small muted">{note}</span>}
      <ErrorPanel error={error} compact />
      {!forbidden && (
        <button type="button" className="btn btn--sm" onClick={onRetry}>
          Повторить
        </button>
      )}
    </div>
  );
}

function RiskView({ riskId }: { riskId: string }) {
  const { can, user } = useAuth();
  const risk = useRisk(riskId);
  // оценки и меры не зависят от ответа по самому риску — запрашиваются параллельно
  const assessments = useRiskAssessments(riskId);
  const actions = useRiskActions(riskId);
  const today = localToday();

  const r = risk.data;
  const modelAllowed = canReadAnyModel(user);
  const model = useModelInfo(r?.model_id, !!r?.model_id && modelAllowed);
  const modelForbidden = isApiError(model.error) && model.error.status === 403;
  const contentAccess: 'yes' | 'no' | 'unknown' = !modelAllowed || modelForbidden
    ? 'no'
    : model.data
      ? canReadModelContent(user, model.data.status) ? 'yes' : 'no'
      : 'unknown';
  const components = useAllComponents(r?.model_id, contentAccess === 'yes' && !!r?.asset_ids.length);

  const sortedAssessments = useMemo(() => (assessments.data ? sortAssessments(assessments.data.items) : undefined), [assessments.data]);
  const sortedActions = useMemo(() => (actions.data ? sortActions(actions.data.items, today) : undefined), [actions.data, today]);

  if (risk.isLoading) return <Spinner label="Загрузка риска…" />;
  if (!r) {
    const status = isApiError(risk.error) ? risk.error.status : 0;
    return (
      <>
        <PageHeader title="Риск" />
        {status === 404 ? (
          <Notice tone="warn">Риск не найден или больше недоступен.</Notice>
        ) : status === 403 ? (
          <Notice tone="warn">Нет доступа к этому риску. Обратитесь к администратору, если доступ нужен для работы.</Notice>
        ) : (
          <ErrorPanel error={risk.error} onRetry={() => risk.refetch()} />
        )}
        <div className="actions-row">
          <BackLink />
        </div>
      </>
    );
  }

  const canManage = can('PATCH /api/v1/risks/{risk_id}') || can('POST /api/v1/risks/{risk_id}/assessments') || can('PATCH /api/v1/risk-actions/{action_id}');
  const toConsole = consoleAvailable(can);
  // сервер — окончательный арбитр: 403 на состав модели означает «недоступно роли», а не сбой загрузки
  const componentsForbidden = isApiError(components.error) && components.error.status === 403;
  const assets: AssetsState = assetsState({
    assetIds: r.asset_ids,
    modelId: r.model_id,
    access: componentsForbidden ? 'no' : contentAccess,
    components: components.data,
    loading: components.isLoading || model.isLoading,
    error: !!components.error || (!!model.error && !modelForbidden),
  });

  return (
    <>
      <PageHeader
        title={`${r.code} · ${r.title}`}
        subtitle={r.description ?? 'Описание не заполнено'}
        actions={
          <>
            <BackLink />
            {canManage && toConsole && (
              <Link to={ROUTES.risks} className="btn btn--ghost" data-testid="risk-to-console">
                Открыть в Технической консоли
              </Link>
            )}
          </>
        }
      />
      {risk.error && <ErrorPanel error={risk.error} compact onRetry={() => risk.refetch()} />}

      <Card title="Кратко">
        <div className="risk-next" data-testid="risk-next">
          <Icon name="arrowRight" size={18} />
          <span>
            <span className="risk-next__label">Следующее действие</span>
            <span className="risk-next__text">{nextStep(r, actions.data?.items, today)}</span>
          </span>
        </div>
        <KeyValue
          items={[
            ['Категория', <span title={r.category}>{labelCap(RISK_CATEGORY_LABEL, r.category)}</span>],
            ['Статус', <span title={r.status}>{labelCap(RISK_STATUS_LABEL, r.status)}</span>],
            ['Владелец', <span data-testid="risk-owner">{ownerText(r.owner_user_id, user?.id)}</span>],
            ['Обновлён', <DateTime value={r.updated_at} />],
          ]}
        />
        {!canManage && <p className="small muted">Карточка доступна только для просмотра. Изменения вносят: {rolesAllowed('PATCH /api/v1/risks/{risk_id}').map(roleLabel).join(', ') || '—'}.</p>}
      </Card>

      <Assessment risk={r} q={assessments} sorted={sortedAssessments} />
      <Actions risk={r} q={actions} sorted={sortedActions} today={today} currentUserId={user?.id} />

      <div className="grid-2">
        <Assets state={assets} modelId={model.data?.status === 'published' ? model.data.id : null} onRetry={() => (model.error ? model.refetch() : components.refetch())} />
        <Origin risk={r} model={model} modelAllowed={modelAllowed} modelForbidden={modelForbidden} canRun={can('GET /api/v1/simulation-runs/{run_id}')} />
      </div>

      <TechDetails risk={r} assessments={sortedAssessments} actions={sortedActions} unknownAssets={assets.kind === 'resolved' ? assets.unknown : r.asset_ids} />
    </>
  );
}

// ---------------------------------------------------------------- оценка

function ScoreCard({ title, score, band, factors, empty }: { title: string; score: number | null; band: string | null; factors: string | null; empty: string }) {
  return (
    <div className={`score-card ${score === null ? 'score-card--empty' : `score-card--${band ?? 'none'}`}`} data-testid={`score-${title === 'До мер' ? 'before' : 'after'}`}>
      <div className="score-card__title">{title}</div>
      {score === null ? (
        <div className="score-card__empty">{empty}</div>
      ) : (
        <>
          <div className="score-card__value">
            <strong>{scoreText(score)}</strong>
            <span className="muted"> из 25</span>
          </div>
          <StatusBadge status={band} label={bandText(band)} />
          {factors && <div className="score-card__factors">{factors}</div>}
        </>
      )}
    </div>
  );
}

function Assessment({ risk, q, sorted }: { risk: RiskRead; q: ReturnType<typeof useRiskAssessments>; sorted: AssessmentRead[] | undefined }) {
  const trend = assessmentTrend(risk);
  const latest = sorted?.[0];
  return (
    <Card title="Оценка риска">
      <div className="score-pair">
        <ScoreCard
          title="До мер"
          score={risk.latest_inherent_score}
          band={risk.latest_inherent_band}
          factors={latest ? factorsText(latest.likelihood, latest.impact) : null}
          empty="Риск пока не оценён"
        />
        <ScoreCard
          title="После мер"
          score={risk.latest_residual_score}
          band={risk.latest_residual_band}
          factors={latest ? factorsText(latest.residual_likelihood, latest.residual_impact) : null}
          empty={risk.latest_inherent_score === null ? 'Риск пока не оценён' : 'После мер ещё не оценено'}
        />
      </div>
      {/* «После мер ещё не оценено» уже показано в карточке «После мер» — не дублируем строкой */}
      {trend.trend !== 'no-residual' && (
        <p className={`risk-trend risk-trend--${trend.tone}`} data-testid="risk-trend">
          {trend.text}
        </p>
      )}
      <p className="small muted">Балл риска = вероятность × влияние, каждая — по шкале 1–5; итог от 1 до 25. Вероятность и влияние — по последней оценке.</p>

      <h3 className="risk-subtitle">История оценок</h3>
      {q.isLoading ? (
        <Spinner inline label="Загрузка истории оценок…" />
      ) : q.error && !sorted ? (
        <SourceError what="история оценок" note="Баллы выше — из карточки риска; остальные блоки это не затрагивает." error={q.error} onRetry={() => q.refetch()} />
      ) : sorted && sorted.length ? (
        <>
          {q.error && <SourceError what="история оценок (показаны ранее загруженные данные)" error={q.error} onRetry={() => q.refetch()} />}
          <ul className="assess-list" aria-label="История оценок">
            {sorted.map((a) => (
              <li key={a.id} className="assess-list__row">
                <span className="assess-list__date"><DateTime value={a.assessed_at} /></span>
                <span>
                  До мер: <strong>{a.inherent_score}</strong> <StatusBadge status={a.inherent_band} label={bandText(a.inherent_band)} />
                </span>
                <span>
                  После мер:{' '}
                  {a.residual_score === null ? (
                    <span className="muted">не оценено</span>
                  ) : (
                    <>
                      <strong>{a.residual_score}</strong> <StatusBadge status={a.residual_band} label={bandText(a.residual_band)} />
                    </>
                  )}
                </span>
                <span className="assess-list__why">{a.rationale?.trim() ? `Основание: ${a.rationale}` : 'Основание не указано'}</span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <EmptyState>Оценок пока нет.</EmptyState>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- меры реагирования

function Actions({ risk, q, sorted, today, currentUserId }: {
  risk: RiskRead;
  q: ReturnType<typeof useRiskActions>;
  sorted: ActionRead[] | undefined;
  today: string;
  currentUserId: string | undefined;
}) {
  let body: ReactNode;
  if (q.isLoading) body = <Spinner inline label="Загрузка мер реагирования…" />;
  else if (q.error && !sorted) {
    body = <SourceError what="меры реагирования" note="Оценка и остальные блоки карточки работают; просрочку мер без этих данных определить нельзя." error={q.error} onRetry={() => q.refetch()} />;
  } else if (sorted) {
    const summary = actionsSummary(risk, sorted, today);
    body = (
      <>
        {q.error && <SourceError what="меры реагирования (показаны ранее загруженные данные)" error={q.error} onRetry={() => q.refetch()} />}
        {summary.message && (
          summary.overdue > 0 || summary.tone === 'warn' ? (
            <Notice tone="warn"><span data-testid="actions-summary">{summary.message}</span></Notice>
          ) : (
            <p className="muted" data-testid="actions-summary">{summary.message}</p>
          )
        )}
        {sorted.length > 0 && (
          <ul className="action-list" aria-label="Меры реагирования">
            {sorted.map((a) => {
              const group = actionGroup(a, today);
              const evidence = evidenceText(a);
              return (
                <li key={a.id} className={`action-item action-item--${group}`} data-testid="action-item" data-group={group}>
                  <div className="action-item__head">
                    <span className="action-item__title">{a.title}</span>
                    <span className="action-item__badges">
                      {isOverdue(a, today) && <span className="badge badge--warn">Просрочена</span>}
                      <span className="badge badge--neutral" title={a.status}>{labelCap(ACTION_STATUS_LABEL, a.status)}</span>
                    </span>
                  </div>
                  {a.description && <p className="action-item__desc">{a.description}</p>}
                  <dl className="action-item__facts">
                    <div><dt>Ответ</dt><dd title={a.action_type}>{labelCap(ACTION_TYPE_LABEL, a.action_type)}</dd></div>
                    <div><dt>Срок</dt><dd>{formatDueDate(a.due_date)}</dd></div>
                    <div><dt>Владелец</dt><dd>{ownerText(a.owner_user_id, currentUserId)}</dd></div>
                    {evidence && (
                      <div className="action-item__evidence">
                        <dt>{a.evidence?.trim() ? 'Доказательство' : 'Подтверждение'}</dt>
                        <dd className={a.evidence?.trim() ? '' : 'muted'}>{evidence}</dd>
                      </div>
                    )}
                  </dl>
                </li>
              );
            })}
          </ul>
        )}
      </>
    );
  }
  return (
    <Card title="Меры реагирования">
      <p className="small muted">Меры реагирования на риск: снизить, передать, принять или избежать. Это не меры защиты из моделирования атак.</p>
      {body}
    </Card>
  );
}

// ---------------------------------------------------------------- активы и происхождение

function Assets({ state, onRetry, modelId }: { state: AssetsState; onRetry: () => void; modelId?: string | null }) {
  return (
    <Card title="Затронутые активы">
      <p data-testid="assets-headline">{assetsHeadline(state)}</p>
      {state.kind === 'loading' && <Spinner inline label="Загрузка названий активов…" />}
      {state.kind === 'error' && (
        <div className="source-error" role="alert">
          <span className="small muted">Не удалось загрузить состав модели. Остальные блоки карточки это не затрагивает.</span>
          <button type="button" className="btn btn--sm" onClick={onRetry}>Повторить</button>
        </div>
      )}
      {state.kind === 'resolved' && (
        <>
          {state.known.length > 0 && (
            <ul className="asset-list" aria-label="Затронутые активы">
              {state.known.map((c) => (
                <li key={c.id}>
                  <span className="asset-list__name">{modelId ? <Link to={workspaceUrl.asset(modelId, c.id)} title="Открыть на карте инфраструктуры">{c.name}</Link> : c.name}</span>
                  <span className="asset-list__meta">
                    {c.component_type && <span>{assetTypeLabel(c.component_type)}</span>}
                    <span title={c.criticality}>критичность: {label(CRITICALITY_LABEL, c.criticality)}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {state.unknown.length > 0 && (
            <p className="small muted" data-testid="assets-unknown">
              {unknownAssetsText(state.unknown.length)}
              {state.truncated ? ': состав модели загружен не полностью.' : ': таких активов нет в составе модели.'} ID — в «Технических деталях».
            </p>
          )}
        </>
      )}
    </Card>
  );
}

function Origin({ risk, model, modelAllowed, modelForbidden, canRun }: {
  risk: RiskRead;
  model: ReturnType<typeof useModelInfo>;
  modelAllowed: boolean;
  modelForbidden: boolean;
  canRun: boolean;
}) {
  let modelText: ReactNode = 'Не указана';
  if (risk.model_id) {
    if (!modelAllowed || modelForbidden) modelText = 'Связан с моделью инфраструктуры; название недоступно вашей роли';
    else if (model.isLoading) modelText = <Spinner inline label="Загрузка модели…" />;
    else if (model.data) {
      modelText = (
        <>
          {model.data.status === 'published' ? (
            <Link to={workspaceUrl.infrastructure(model.data.id)}>{model.data.name} · v{model.data.version_no}</Link>
          ) : (
            <>{model.data.name} · v{model.data.version_no}</>
          )}{' '}
          <span className="muted small" title={model.data.status}>({label(MODEL_STATUS_LABEL, model.data.status)})</span>
        </>
      );
    } else if (model.error) {
      modelText = (
        <span className="source-error">
          <span>Название модели не загрузилось.</span>
          <button type="button" className="btn btn--sm" onClick={() => model.refetch()}>Повторить</button>
        </span>
      );
    }
  }
  return (
    <Card title="Происхождение и связи">
      <KeyValue
        items={[
          [
            'Происхождение',
            risk.source_run_id ? (
              <span data-testid="risk-source">
                Создан по результату моделирования
                {canRun && (
                  <>
                    {' · '}
                    <Link to={workspaceUrl.run(risk.source_run_id)}>Открыть результат</Link>
                  </>
                )}
              </span>
            ) : (
              <span data-testid="risk-source">Зарегистрирован вручную или источник не указан</span>
            ),
          ],
          ['Модель инфраструктуры', <span data-testid="risk-model">{modelText}</span>],
          ['Зарегистрирован', <DateTime value={risk.created_at} />],
        ]}
      />
    </Card>
  );
}

// ---------------------------------------------------------------- технические детали

function TechDetails({ risk, assessments, actions, unknownAssets }: {
  risk: RiskRead;
  assessments: AssessmentRead[] | undefined;
  actions: ActionRead[] | undefined;
  unknownAssets: readonly string[];
}) {
  const rows: Array<[string, string]> = [
    ['risk_id', risk.id],
    ['status', risk.status],
    ['category', risk.category],
    ['version_no', String(risk.version_no)],
    ['owner_user_id', risk.owner_user_id ?? '—'],
    ['created_by', risk.created_by],
    ['model_id', risk.model_id ?? '—'],
    ['source_run_id', risk.source_run_id ?? '—'],
    ['asset_ids', risk.asset_ids.length ? risk.asset_ids.join(', ') : '—'],
    ['asset_ids без названия', unknownAssets.length ? unknownAssets.join(', ') : '—'],
  ];
  return (
    <details className="tech-details" data-testid="tech-details">
      <summary>Технические детали</summary>
      <dl className="tech-details__list">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt className="mono">{k}</dt>
            <dd className="mono">{v}</dd>
          </div>
        ))}
      </dl>
      {assessments && assessments.length > 0 && (
        <>
          <h4>Оценки</h4>
          <ul className="tech-details__items">
            {assessments.map((a) => (
              <li key={a.id} className="mono">
                id {a.id} · method_version {a.method_version} · checksum {a.checksum} · assessed_by {a.assessed_by}
              </li>
            ))}
          </ul>
        </>
      )}
      {actions && actions.length > 0 && (
        <>
          <h4>Меры реагирования</h4>
          <ul className="tech-details__items">
            {actions.map((a) => (
              <li key={a.id} className="mono">
                id {a.id} · action_type {a.action_type} · status {a.status} · owner_user_id {a.owner_user_id ?? '—'} · version_no {a.version_no}
              </li>
            ))}
          </ul>
        </>
      )}
    </details>
  );
}
