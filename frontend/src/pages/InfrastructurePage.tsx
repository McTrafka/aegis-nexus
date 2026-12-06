// Техническая консоль → «Инфраструктура и модели» → «Карта активов».
// Содержание модели (показатели, карта зависимостей, паспорт актива) то же, что в Рабочей панели:
// общие компоненты из components/InfrastructureView. Консоль добавляет только средства работы с
// моделью: выбор любой версии (включая черновики), переход к управлению моделью, добавление актива
// в черновик и таблицу критических активов с ключами импорта.

import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useAllComponents, useBusinessServices, useDependencies, useModelScenarioDetails, useModel, useModels, useRisks } from '../api/queries';
import type { ComponentRead, ModelRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { section } from '../navigation';
import { SubNav } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { AssetPassport, InfraKpis, mapHint, Topology, typeIcon } from '../components/InfrastructureView';
import { Card, EmptyState, Modal, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { assetTypeLabel, pickAsset } from '../lib/infrastructureView';
import { CRITICALITY_LABEL, labelCap, MODEL_STATUS_LABEL } from '../lib/labels';
import { ComponentEditor } from './ModelDetailPage';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

export { typeIcon };

/** Подразделы «Активы и модели» — из общей навигации (src/navigation.ts). */
export const INFRA_NAV = section('assets').items ?? [];

function pickDefault(models: ModelRead[]): ModelRead | undefined {
  return models.find((m) => m.status === 'published') ?? models.find((m) => m.status === 'draft') ?? models[0];
}

export function InfrastructurePage() {
  const [params, setParams] = useSearchParams();
  const models = useModels();
  const list = models.data?.items ?? [];
  const modelId = params.get('model') ?? pickDefault(list)?.id ?? '';
  const model = useModel(modelId);
  const comps = useAllComponents(modelId || null, !!modelId);
  const deps = useDependencies(modelId);
  const services = useBusinessServices(modelId || null, !!modelId);
  const { can } = useAuth();
  const risks = useRisks(can('GET /api/v1/risks'));
  const scenarioDetails = useModelScenarioDetails(modelId || null, can('GET /api/v1/scenarios'));
  const toast = useToast();
  const [adding, setAdding] = useState(false);

  const components = comps.data?.items ?? [];
  const dependencies = deps.data?.items ?? [];
  const byId = useMemo(() => new Map(components.map((c) => [c.id, c] as const)), [components]);
  const asset = pickAsset(components, dependencies, params.get('asset'));
  const critical = components.filter((c) => c.criticality === 'critical');
  const m = model.data?.data;
  const canAdd = !!m && m.status === 'draft' && can('POST /api/v1/models/{model_id}/components');

  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k === 'model') next.delete('asset');
    setParams(next, { replace: true });
  };

  const critCols: Column<ComponentRead>[] = [
    { key: 'n', header: t('infra.pgColAsset'), render: (c) => <span className="id"><Icon name={typeIcon(c.component_type)} size={18} />&nbsp;{localizeData(c.name)}</span> },
    { key: 't', header: t('infra.pgColType'), render: (c) => assetTypeLabel(c.component_type) },
    { key: 'k', header: t('infra.pgColImportKey'), render: (c) => <span className="mono">{c.external_key}</span> },
    { key: 'c', header: t('infra.ivCriticality'), render: (c) => <StatusBadge status={c.criticality} label={labelCap(CRITICALITY_LABEL, c.criticality)} /> },
  ];

  return (
    <>
      <PageHeader
        title={t('infra.pgConsoleTitle')}
        subtitle={t('infra.pgWsSubtitle')}
        actions={
          canAdd ? (
            <button type="button" className="btn btn--primary" onClick={() => setAdding(true)}>
              <Icon name="plus" /> {t('infra.pgAddAsset')}
            </button>
          ) : undefined
        }
      />
      <SubNav items={INFRA_NAV} label={t('shell.subnavInfra')} />

      <div className="toolbar">
        <label htmlFor="infra-model">{t('infra.pgModelLabel')}</label>
        <select id="infra-model" value={modelId} onChange={(e) => set('model', e.target.value)} disabled={!list.length}>
          {models.isLoading && <option>{t('infra.pgLoading')}</option>}
          {list.map((x) => <option key={x.id} value={x.id}>{localizeData(x.name)} · v{x.version_no} · {MODEL_STATUS_LABEL[x.status] ?? x.status}</option>)}
        </select>
        {m && <StatusBadge status={m.status} label={labelCap(MODEL_STATUS_LABEL, m.status)} />}
        {m && <Link to={`/console/infrastructure/models/${m.id}`} className="btn btn--sm btn--ghost">{t('infra.pgManageModel')} <Icon name="chevronRight" size={16} /></Link>}
        {m && m.status !== 'draft' && <span className="muted small">{t('infra.pgOnlyDraftAdd')}</span>}
      </div>

      {models.error && <ErrorPanel error={models.error} onRetry={() => models.refetch()} />}
      {!models.isLoading && !list.length && !models.error && (
        <EmptyState>{t('infra.pgNoModelsPre')} <Link to="/console/infrastructure/models">{t('infra.pgNoModelsLink')}</Link>{t('infra.pgNoModelsPost')}</EmptyState>
      )}

      {modelId && (
        <>
          <InfraKpis
            components={components}
            deps={dependencies}
            totals={{ components: comps.data?.total, dependencies: deps.data?.total }}
            loadingAssets={comps.isLoading}
            loadingLinks={deps.isLoading}
            services={services.error ? undefined : { count: services.data?.total ?? 0, loading: services.isLoading }}
          />

          {comps.error || deps.error ? (
            <ErrorPanel error={comps.error ?? deps.error} onRetry={() => { comps.refetch(); deps.refetch(); }} />
          ) : comps.isLoading || deps.isLoading ? (
            <Spinner label={t('infra.pgLoadingAssetsLinks')} />
          ) : !components.length ? (
            <Card><EmptyState>{t('infra.deNoAssets')}</EmptyState></Card>
          ) : (
            <>
              <div className="grid-main ws-infra">
                <Card title={t('infra.ivMapTitle')}>
                  <p className="small muted">{mapHint()}</p>
                  <Topology components={components} deps={dependencies} selected={asset?.id ?? null} onSelect={(id) => set('asset', id)} />
                </Card>
                <Card title={t('infra.pgPassportTitle')}>
                  <AssetPassport asset={asset} deps={dependencies} byId={byId} onSelect={(id) => set('asset', id)} services={services.data?.items} risks={risks.data?.items.filter((r) => r.model_id === modelId)}  scenarios={scenarioDetails.items} canLaunch={can('POST /api/v1/simulation-runs')} />
                </Card>
              </div>

              <Card title={t('infra.ivKpiCritical')}>
                <DataTable
                  columns={critCols}
                  rows={critical}
                  rowKey={(c) => c.id}
                  empty={t('infra.pgNoCritical')}
                  onRowClick={(c) => set('asset', c.id)}
                  caption={t('infra.ivKpiCritical')}
                />
              </Card>
            </>
          )}
        </>
      )}

      <Modal open={adding} title={t('infra.pgNewAssetTitle')} onClose={() => setAdding(false)}>
        {adding && m && (
          <ComponentEditor
            modelId={m.id}
            etag={model.data?.etag ?? null}
            onDone={() => {
              setAdding(false);
              toast(t('infra.pgAssetAdded'));
            }}
          />
        )}
      </Modal>
    </>
  );
}
