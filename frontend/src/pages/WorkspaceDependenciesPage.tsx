// Рабочая панель → «Инфраструктура» → «Зависимости»: обозреватель критичных активов.
// «Я вижу список всего критичного, выбираю один из них и вижу, от чего он зависит и что зависит от него».
// Только чтение: GET /models, /models/{id}/components (до 5 страниц по 200), /dependencies,
// /business-services. Выбор модели и актива хранится в адресе (?model=, ?asset=).

import { useMemo } from 'react';
import { useSearchParams } from 'react-router';
import { useAllComponents, useBusinessServices, useDependencies, useModels } from '../api/queries';
import { isApiError } from '../api/problem';
import { useAuth } from '../auth/AuthProvider';
import { canReadAnyModel, canReadModelContent, rolesAllowed } from '../auth/rbac';
import { DependencyExplorer } from '../components/DependencyExplorer';
import { ErrorPanel } from '../components/ErrorPanel';
import { InfraViewSwitch } from '../components/InfraViewSwitch';
import { Card, EmptyState, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { modelTitle, pickModel, publishedModels } from '../lib/infrastructureView';
import { roleLabel } from '../lib/labels';
import { useTitleDetail } from '../lib/titleDetail';

export function WorkspaceDependenciesPage() {
  useTitleDetail('Зависимости');
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const readAny = canReadAnyModel(user);
  const models = useModels();
  const published = useMemo(() => publishedModels(models.data?.items ?? []), [models.data]);
  const model = pickModel(published, params.get('model'));
  const contentOk = !!model && canReadModelContent(user, model.status);
  const comps = useAllComponents(model?.id, contentOk);
  const deps = useDependencies(contentOk && model ? model.id : '');
  const services = useBusinessServices(model?.id, contentOk);

  const components = useMemo(() => comps.data?.items ?? [], [comps.data]);
  const dependencies = useMemo(() => deps.data?.items ?? [], [deps.data]);
  const forbidden = [comps.error, deps.error].some((e) => isApiError(e) && e.status === 403);
  const requested = params.get('asset');
  const selectedId = components.some((c) => c.id === requested) ? requested : null;

  const setModel = (id: string) => {
    const next = new URLSearchParams(params);
    next.set('model', id);
    next.delete('asset');
    setParams(next, { replace: true });
  };
  // выбор актива — новая запись истории: «Назад» возвращает к предыдущему активу
  const selectAsset = (id: string) => {
    const next = new URLSearchParams(params);
    if (model) next.set('model', model.id);
    next.set('asset', id);
    setParams(next);
  };

  const shown = (n: number, total?: number) => (total !== undefined && total > n ? { shown: n, total } : undefined);

  const header = (
    <PageHeader
      title="Цифровая модель инфраструктуры"
      subtitle="Зависимости критичных активов: выберите актив, чтобы увидеть, от чего он зависит и что зависит от него. Связи показаны по модели, без учёта вероятностей и сценария."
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
      {published.length > 0 && <InfraViewSwitch active="dependencies" model={model?.id} asset={selectedId} />}

      {models.error ? (
        <ErrorPanel error={models.error} onRetry={() => models.refetch()} />
      ) : models.isLoading ? (
        <Spinner label="Загрузка моделей инфраструктуры…" />
      ) : !published.length ? (
        <Card><EmptyState>Опубликованной модели инфраструктуры пока нет.</EmptyState></Card>
      ) : (
        <>
          <div className="toolbar ws-infra__toolbar">
            <label htmlFor="ws-dep-model">Модель</label>
            <select id="ws-dep-model" value={model?.id ?? ''} onChange={(e) => setModel(e.target.value)}>
              {published.map((m) => <option key={m.id} value={m.id}>{modelTitle(m)}</option>)}
            </select>
            <StatusBadge status="published" label="Опубликована" />
          </div>

          {!contentOk || forbidden ? (
            <Card><EmptyState>Состав модели недоступен вашей роли.</EmptyState></Card>
          ) : comps.error || deps.error ? (
            <div data-testid="dep-error">
              <p className="muted">Не удалось загрузить {comps.error ? 'активы' : 'связи'} модели.</p>
              <ErrorPanel error={comps.error ?? deps.error} onRetry={() => { if (comps.error) comps.refetch(); if (deps.error) deps.refetch(); }} />
            </div>
          ) : comps.isLoading || deps.isLoading ? (
            <Spinner label="Загрузка активов и связей…" />
          ) : !components.length ? (
            <Card><EmptyState>В модели пока нет активов.</EmptyState></Card>
          ) : (
            <DependencyExplorer
              components={components}
              deps={dependencies}
              services={services.error ? undefined : services.data?.items}
              selectedId={selectedId}
              onSelect={selectAsset}
              partial={{
                components: shown(components.length, comps.data?.total),
                links: shown(dependencies.length, deps.data?.total),
                services: shown(services.data?.items.length ?? 0, services.data?.total),
              }}
            />
          )}
        </>
      )}
    </>
  );
}
