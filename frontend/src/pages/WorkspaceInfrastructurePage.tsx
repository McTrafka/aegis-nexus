// Рабочая панель → «Инфраструктура»: цифровая модель инфраструктуры для пользователя.
// Только чтение: GET /models, GET /models/{id}/components (до 5 страниц по 200),
// GET /models/{id}/dependencies, GET …/components/{id}/provenance (источник актива). Опубликованные модели; без редактирования, UUID и
// технических деталей. Изменения и импорт — в Технической консоли.

import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useAllComponents, useComponentProvenance, useDependencies, useModels } from '../api/queries';
import type { ComponentRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { Kpi } from '../components/blocks';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { assetSources } from '../lib/infrastructureApproval';
import { isApiError } from '../api/problem';
import {
  assetPassport,
  assetTypeLabel,
  assetsWord,
  infraSummary,
  modelTitle,
  pickAsset,
  pickModel,
  publishedModels,
  type LinkedAsset,
} from '../lib/infrastructureView';
import { labelCap, roleLabel, CRITICALITY_LABEL } from '../lib/labels';
import { ROUTES, workspaceUrl } from '../routes';
import { Topology, typeIcon } from './InfrastructurePage';

const typeOf = (c: ComponentRead) => assetTypeLabel(c.component_type);

function LinkedList({ items, empty, onSelect }: { items: LinkedAsset[]; empty: string; onSelect: (id: string) => void }) {
  if (!items.length) return <p className="muted small">{empty}</p>;
  return (
    <ul className="linked-assets">
      {items.map((a, i) => (
        <li key={`${a.id ?? 'x'}-${i}`}>
          {a.id ? (
            <button type="button" className="linklike" onClick={() => onSelect(a.id!)}>{a.name}</button>
          ) : (
            <span className="muted">{a.name}</span>
          )}
          <span className="muted small"> — {a.relation}</span>
        </li>
      ))}
    </ul>
  );
}

/** «Источник» паспорта актива (0.20.0): откуда взяты данные актива. */
function AssetSource({ asset }: { asset: ComponentRead }) {
  const provenance = useComponentProvenance(asset.model_id, asset.id);
  const sources = assetSources(provenance.data?.items);
  return (
    <div data-testid="asset-source">
      <h3 className="ws-passport__h">Источник</h3>
      {provenance.isLoading ? (
        <Spinner inline label="Загрузка источника…" />
      ) : provenance.error ? (
        <p className="muted small">Источник недоступен.</p>
      ) : !sources.length ? (
        <p className="muted small">Источник не указан.</p>
      ) : (
        <ul className="linked-assets">
          {sources.map((s, i) => (
            <li key={i} data-testid={s.fromDataset ? 'asset-source-dataset' : 'asset-source-other'}>
              {s.label}
              <span className="muted small"> — {s.verified}, <DateTime value={s.observedAt} /></span>
              {s.sha256 && (
                <div className="muted small">
                  Контрольная сумма файла: <span className="mono" title={s.sha256} data-testid="asset-source-sha">{s.shortSha}</span>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Passport({ asset, onSelect, deps, byId }: { asset: ComponentRead | null; onSelect: (id: string) => void; deps: Parameters<typeof assetPassport>[1]; byId: Map<string, ComponentRead> }) {
  if (!asset) return <EmptyState>Выберите актив на карте</EmptyState>;
  const p = assetPassport(asset, deps, byId);
  return (
    <div className="ws-passport" data-testid="asset-passport">
      <div className="passport__head">
        <span className="passport__icon"><Icon name={typeIcon(asset.component_type)} size={30} /></span>
        <div>
          <div className="passport__name" data-testid="asset-name">{p.name}</div>
          {p.type !== p.name && <div className="muted">{p.type}</div>}
        </div>
      </div>
      <KeyValue
        items={[
          ['Критичность', <StatusBadge status={asset.criticality} label={labelCap(CRITICALITY_LABEL, asset.criticality)} />],
          ['Зависит от', `${p.dependsOn.length ? assetsWord(p.dependsOn.length) : 'ни от кого в модели'}`],
          ['От него зависят', `${p.dependents.length ? assetsWord(p.dependents.length) : 'никто'}`],
          ...(p.capacity !== null ? [['Ёмкость', p.capacity] as [string, string]] : []),
        ]}
      />
      <Notice tone={p.impacted.length ? (p.critical ? 'warn' : 'info') : 'ok'}>
        <span data-testid="asset-impact">{p.impactText}</span>
      </Notice>
      <h3 className="ws-passport__h">От чего зависит</h3>
      <LinkedList items={p.dependsOn} empty="Не зависит от других активов модели." onSelect={onSelect} />
      <h3 className="ws-passport__h">Что от него зависит</h3>
      <LinkedList items={p.dependents} empty="Другие активы от него не зависят." onSelect={onSelect} />
      <AssetSource asset={asset} />
    </div>
  );
}

export function WorkspaceInfrastructurePage() {
  const { user, can } = useAuth();
  const [params, setParams] = useSearchParams();
  const readAny = canReadAnyModel(user);
  const models = useModels();
  const published = useMemo(() => publishedModels(models.data?.items ?? []), [models.data]);
  const model = pickModel(published, params.get('model'));
  const contentOk = !!model && canReadModelContent(user, model.status);
  const comps = useAllComponents(model?.id, contentOk);
  const deps = useDependencies(contentOk && model ? model.id : '');

  const components = comps.data?.items ?? [];
  const dependencies = deps.data?.items ?? [];
  const byId = useMemo(() => new Map(components.map((c) => [c.id, c] as const)), [components]);
  const asset = pickAsset(components, dependencies, params.get('asset'));
  const summary = infraSummary(components, dependencies, { components: comps.data?.total, dependencies: deps.data?.total });
  // сервер — окончательный арбитр: 403 на состав означает «недоступно роли», а не сбой загрузки
  const forbidden = [comps.error, deps.error].some((e) => isApiError(e) && e.status === 403);
  const canLaunch = can('POST /api/v1/simulation-runs');
  const canImport = can('POST /api/v1/imports');

  const set = (k: 'model' | 'asset', v: string) => {
    const next = new URLSearchParams(params);
    next.set(k, v);
    if (k === 'model') next.delete('asset');
    setParams(next, { replace: true });
  };

  const launchParams = model ? new URLSearchParams({ model: model.id }) : undefined;
  const actions = (
    <>
      {canImport && (
        <Link to={ROUTES.import} className="btn btn--ghost" data-testid="infra-import">
          <Icon name="plus" size={16} /> Загрузить инфраструктуру
        </Link>
      )}
      {canLaunch && model && contentOk && (
        <Link to={workspaceUrl.newRun(launchParams)} className="btn btn--accent" data-testid="infra-launch">
          <Icon name="play" size={16} /> Запустить моделирование
        </Link>
      )}
    </>
  );

  const header = (
    <PageHeader
      title="Цифровая модель инфраструктуры"
      subtitle="Активы компании и связи между ними. Выберите актив, чтобы увидеть, что от него зависит и что пострадает при его отказе."
      actions={actions}
    />
  );

  if (!readAny) {
    return (
      <>
        {header}
        <Card>
          <EmptyState>
            Модели инфраструктуры недоступны вашей роли. Их просматривают: {rolesAllowed('GET /api/v1/models').map(roleLabel).join(', ') || '—'} с правом чтения моделей.
          </EmptyState>
        </Card>
      </>
    );
  }

  return (
    <>
      {header}

      {models.error ? (
        <ErrorPanel error={models.error} onRetry={() => models.refetch()} />
      ) : models.isLoading ? (
        <Spinner label="Загрузка моделей инфраструктуры…" />
      ) : !published.length ? (
        <Card>
          <EmptyState>
            <span data-testid="infra-empty">
              Опубликованной модели инфраструктуры пока нет.{' '}
              {canImport ? 'Загрузите инфраструктуру в Технической консоли и опубликуйте модель.' : 'Модель загружает и публикует администратор.'}
            </span>
          </EmptyState>
        </Card>
      ) : (
        <>
          <div className="toolbar ws-infra__toolbar">
            <label htmlFor="ws-infra-model">Модель</label>
            <select id="ws-infra-model" value={model?.id ?? ''} onChange={(e) => set('model', e.target.value)}>
              {published.map((m) => <option key={m.id} value={m.id}>{modelTitle(m)}</option>)}
            </select>
            <StatusBadge status="published" label="Опубликована" />
          </div>

          {!contentOk ? (
            <Card>
              <EmptyState>Состав модели недоступен вашей роли.</EmptyState>
            </Card>
          ) : (
            <>
              <div className="kpis kpis--fit" data-testid="infra-kpis">
                <Kpi icon="layers" label="Активы" value={comps.data ? summary.assets : undefined} loading={comps.isLoading} hint={summary.partialAssets ? `на карте первые ${components.length}` : undefined} />
                <Kpi icon="alert" label="Критические активы" tone="coral" value={comps.data ? summary.critical : undefined} loading={comps.isLoading} hint={summary.partialAssets ? `среди первых ${components.length}` : undefined} />
                <Kpi icon="network" label="Связи" tone="steel" value={deps.data ? summary.links : undefined} loading={deps.isLoading} hint={summary.partialLinks ? `на карте первые ${dependencies.length}` : undefined} />
              </div>

              {forbidden ? (
                <Card><EmptyState>Состав модели недоступен вашей роли.</EmptyState></Card>
              ) : comps.error || deps.error ? (
                <div data-testid="infra-error">
                  <p className="muted">Не удалось загрузить {comps.error ? 'активы' : 'связи'} модели.</p>
                  <ErrorPanel error={comps.error ?? deps.error} onRetry={() => { if (comps.error) comps.refetch(); if (deps.error) deps.refetch(); }} />
                </div>
              ) : comps.isLoading || deps.isLoading ? (
                <Spinner label="Загрузка активов и связей…" />
              ) : !components.length ? (
                <Card><EmptyState>В модели пока нет активов.</EmptyState></Card>
              ) : (
                <div className="grid-main ws-infra">
                  <Card title="Карта зависимостей">
                    <p className="small muted">Стрелка ведёт от актива к тем, кто от него зависит. Нажмите на актив, чтобы открыть его паспорт; цветом выделено, что пострадает при его отказе.</p>
                    <Topology components={components} deps={dependencies} selected={asset?.id ?? null} onSelect={(id) => set('asset', id)} subLabel={typeOf} />
                  </Card>
                  <Card title="Паспорт актива">
                    <Passport asset={asset} deps={dependencies} byId={byId} onSelect={(id) => set('asset', id)} />
                  </Card>
                </div>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
