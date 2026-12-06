// Обозреватель зависимостей: слева список активов (по умолчанию критичные), справа — от чего зависит
// выбранный актив, что зависит от него и какие бизнес-сервисы затронуты. Только чтение; расчёт —
// чистые функции из lib/dependencyExplorer (по связям модели, без вероятностей и сценария).

import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import type { BusinessServiceRead, ComponentRead, DependencyRead } from '../api/types';
import { DEFAULT_FILTER, FILTERS, levelTitle, listAssets, reach, servicesForAsset, type CriticalityFilter, type ReachItem } from '../lib/dependencyExplorer';
import { assetTypeLabel } from '../lib/infrastructureView';
import { formatMinutes, formatNumber, formatPercent } from '../lib/format';
import { CRITICALITY_LABEL, DEPENDENCY_TYPE_LABEL, label } from '../lib/labels';
import { workspaceUrl } from '../routes';
import { t } from '../i18n/core';
import { Icon } from './Icon';
import { Card, EmptyState, Notice, StatusBadge } from './ui';
import { localizeData } from '../i18n/demoData';

const unknownAsset = () => t('infra.viewAssetOutside');
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const critBadge = (c: string) => <StatusBadge status={c} label={cap(label(CRITICALITY_LABEL, c))} />;

export const dependencyNote = () => t('infra.deNote');

export interface DependencyExplorerProps {
  components: readonly ComponentRead[];
  deps: readonly DependencyRead[];
  /** Бизнес-сервисы модели; undefined — не загружены или недоступны роли. */
  services?: readonly BusinessServiceRead[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Партия загружена не целиком: показанные списки и счётчики — по загруженной части. */
  partial?: { components?: { shown: number; total: number }; links?: { shown: number; total: number }; services?: { shown: number; total: number } };
}

export function DependencyExplorer({ components, deps, services, selectedId, onSelect, partial }: DependencyExplorerProps) {
  const [filter, setFilter] = useState<CriticalityFilter>(DEFAULT_FILTER);
  const [query, setQuery] = useState('');
  const rows = useMemo(() => listAssets(components, deps, { filter, query }), [components, deps, filter, query]);
  const byId = useMemo(() => new Map(components.map((c) => [c.id, c] as const)), [components]);
  const asset = selectedId ? byId.get(selectedId) ?? null : null;

  return (
    <div className="dep-explorer" data-testid="dep-explorer">
      <Card title={t('infra.deAssetsTitle')} className="dep-list">
        <div className="field">
          <label htmlFor="dep-search">{t('infra.deSearchLabel')}</label>
          <input id="dep-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('infra.deSearchPlaceholder')} autoComplete="off" />
        </div>
        <div className="seg dep-filters" role="group" aria-label={t('infra.deCriticalityGroup')}>
          {FILTERS.map((f) => (
            <button key={f.id} type="button" className={`seg__btn ${filter === f.id ? 'seg__btn--active' : ''}`} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)} data-testid={`dep-filter-${f.id}`}>
              {f.label}
            </button>
          ))}
        </div>
        {partial?.components && <p className="small muted" data-testid="dep-partial-assets">{t('infra.dePartialAssets', { shown: partial.components.shown, total: partial.components.total })}</p>}
        {partial?.links && <p className="small muted" data-testid="dep-partial-links">{t('infra.dePartialLinks', { shown: partial.links.shown, total: partial.links.total })}</p>}
        <p className="small muted" data-testid="dep-list-count" aria-live="polite">{rows.length ? t('infra.deFound', { n: rows.length }) : ''}</p>
        {rows.length ? (
          <ul className="dep-list__items" data-testid="dep-list">
            {rows.map(({ asset: a, counts }) => (
              <li key={a.id}>
                <button type="button" className={`dep-row ${a.id === selectedId ? 'dep-row--active' : ''}`} aria-pressed={a.id === selectedId} onClick={() => onSelect(a.id)} data-testid="dep-row">
                  <span className="dep-row__top">
                    <span className="dep-row__name">{localizeData(a.name)}</span>
                    {critBadge(a.criticality)}
                  </span>
                  <span className="dep-row__type muted small">{assetTypeLabel(a.component_type)}</span>
                  <span className="dep-row__counts small" data-testid="dep-row-counts">{t('infra.deRowCounts', { up: counts.upstream, down: counts.downstream })}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>
            {components.length ? (
              <>{t('infra.deNothingFound')} {filter !== 'all' && <button type="button" className="linklike" onClick={() => setFilter('all')}>{t('infra.deShowAll')}</button>}</>
            ) : (
              t('infra.deNoAssets')
            )}
          </EmptyState>
        )}
      </Card>

      <section className="dep-detail" aria-label={t('infra.deDetailAria')} data-testid="dep-detail">
        {asset ? (
          <AssetDependencies asset={asset} byId={byId} deps={deps} services={services} partialServices={partial?.services} onSelect={onSelect} />
        ) : (
          <Card><EmptyState>{t('infra.dePickAsset')}</EmptyState></Card>
        )}
      </section>
    </div>
  );
}

function AssetDependencies({
  asset,
  byId,
  deps,
  services,
  partialServices,
  onSelect,
}: {
  asset: ComponentRead;
  byId: ReadonlyMap<string, ComponentRead>;
  deps: readonly DependencyRead[];
  services?: readonly BusinessServiceRead[];
  partialServices?: { shown: number; total: number };
  onSelect: (id: string) => void;
}) {
  const up = useMemo(() => reach(asset.id, 'upstream', deps), [asset.id, deps]);
  const down = useMemo(() => reach(asset.id, 'downstream', deps), [asset.id, deps]);
  const downIds = useMemo(() => new Set(down.items.map((i) => i.id)), [down]);
  const svc = useMemo(() => (services ? servicesForAsset(services, asset.id, downIds) : null), [services, asset.id, downIds]);
  const nameOf = (id: string) => localizeData(byId.get(id)?.name) ?? unknownAsset();

  return (
    <>
      <Card className="dep-headcard">
        <div className="dep-header" data-testid="dep-header">
          <div className="dep-header__main">
            <h2 className="dep-header__name" data-testid="dep-asset-name">{localizeData(asset.name)}</h2>
            <div className="dep-header__meta small">
              <span className="muted">{assetTypeLabel(asset.component_type)}</span>
              {critBadge(asset.criticality)}
              {asset.capacity !== null && <span className="muted">{t('infra.deCapacity', { v: asset.capacity })}</span>}
            </div>
          </div>
          <Link to={workspaceUrl.asset(asset.model_id, asset.id)} className="btn btn--ghost" data-testid="dep-show-on-map">
            <Icon name="network" size={16} /> {t('infra.deShowOnMap')}
          </Link>
        </div>
        <p className="small muted dep-header__note" data-testid="dep-note">{dependencyNote()}</p>
        {(up.hasCycle || down.hasCycle) && (
          <Notice tone="warn"><span data-testid="dep-cycle">{t('infra.deCycle')}</span></Notice>
        )}
      </Card>

      <div className="dep-columns">
        <ReachColumn title={t('infra.ivDependsOnH')} empty={t('infra.ivDependsOnEmpty')} reach={up.levels} nameOf={nameOf} byId={byId} rootName={localizeData(asset.name)} onSelect={onSelect} testid="dep-upstream" />
        <ReachColumn title={t('infra.deDependentsH')} empty={t('infra.ivDependentsEmpty')} reach={down.levels} nameOf={nameOf} byId={byId} rootName={localizeData(asset.name)} onSelect={onSelect} testid="dep-downstream" />
      </div>

      {svc ? (
        <Card title={t('infra.deSvcTitle')} className="dep-services">
          <div data-testid="dep-services" className="dep-services__body">
          {partialServices && <p className="small muted">{t('infra.deSvcPartial', { shown: partialServices.shown, total: partialServices.total })}</p>}
          <h3 className="ws-passport__h">{t('infra.deSvcDirectH')}</h3>
          {svc.direct.length ? (
            <ul className="dep-svc" data-testid="dep-services-direct">
              {svc.direct.map(({ service, mandatory }) => (
                <li key={service.id}>
                  <span className="dep-svc__name">{localizeData(service.name)}</span> {critBadge(service.criticality)}
                  <span className="small muted"> {t(mandatory ? 'infra.deSvcMandatory' : 'infra.deSvcOptional', { rto: formatMinutes(service.rto_target_minutes), rpo: formatMinutes(service.rpo_target_minutes) })}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">{t('infra.deSvcDirectNone')}</p>
          )}
          <h3 className="ws-passport__h">{t('infra.deSvcIndirectH')}</h3>
          {svc.indirect.length ? (
            <ul className="dep-svc" data-testid="dep-services-indirect">
              {svc.indirect.map(({ service, assetIds }) => (
                <li key={service.id}>
                  <span className="dep-svc__name">{localizeData(service.name)}</span> {critBadge(service.criticality)}
                  <span className="small muted"> {t('infra.deSvcVia', { names: assetIds.map(nameOf).join(', '), rto: formatMinutes(service.rto_target_minutes), rpo: formatMinutes(service.rpo_target_minutes) })}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">{t('infra.deSvcIndirectNone')}</p>
          )}
          <p className="small muted">{t('infra.deSvcNote')}</p>
          </div>
        </Card>
      ) : (
        <Card><p className="muted small">{t('infra.deSvcUnavailable')}</p></Card>
      )}
    </>
  );
}

function ReachColumn({
  title,
  empty,
  reach: levels,
  nameOf,
  byId,
  rootName,
  onSelect,
  testid,
}: {
  title: string;
  empty: string;
  reach: Array<{ level: number; items: ReachItem[] }>;
  nameOf: (id: string) => string;
  byId: ReadonlyMap<string, ComponentRead>;
  rootName: string;
  onSelect: (id: string) => void;
  testid: string;
}) {
  const total = levels.reduce((n, l) => n + l.items.length, 0);
  return (
    <Card title={<>{title}{total > 0 && <span className="muted small"> · {total}</span>}</>} className="dep-col">
      <div data-testid={testid} className="dep-col__body">
      {levels.length ? (
        levels.map((l) => (
          <div key={l.level} className="dep-level" data-testid={`${testid}-level-${l.level}`}>
            <h3 className="ws-passport__h">{levelTitle(l.level)}</h3>
            <ul className="dep-items">
              {l.items.map((it) => (
                <ReachRow key={it.id} item={it} byId={byId} nameOf={nameOf} rootName={rootName} onSelect={onSelect} />
              ))}
            </ul>
          </div>
        ))
      ) : (
        <p className="muted small">{empty}</p>
      )}
      </div>
    </Card>
  );
}

function ReachRow({ item, byId, nameOf, rootName, onSelect }: { item: ReachItem; byId: ReadonlyMap<string, ComponentRead>; nameOf: (id: string) => string; rootName: string; onSelect: (id: string) => void }) {
  const c = byId.get(item.id);
  const { edge } = item;
  const prob = edge.propagation_probability === null ? NaN : Number(edge.propagation_probability);
  const weight = Number(edge.weight);
  // «через» — актив предыдущего уровня, с которым связан этот; на первом уровне связь прямая с выбранным активом
  const via = item.viaId ? nameOf(item.viaId) : rootName;
  return (
    <li className="dep-item" data-testid="dep-item">
      <div className="dep-item__top">
        {c ? <button type="button" className="linklike dep-item__name" onClick={() => onSelect(c.id)}>{localizeData(c.name)}</button> : <span className="muted">{unknownAsset()}</span>}
        {c && critBadge(c.criticality)}
      </div>
      <div className="small muted">{c ? assetTypeLabel(c.component_type) : ''}</div>
      <div className="small dep-item__rel">
        <span>{cap(label(DEPENDENCY_TYPE_LABEL, edge.dependency_type))}</span>
        <span>{t('infra.deWeight', { v: Number.isFinite(weight) ? formatNumber(weight, 2) : '—' })}</span>
        <span>{t('infra.deProb', { v: Number.isFinite(prob) ? formatPercent(prob, 0, true) : '—' })}</span>
        <span>{t('infra.deDelay', { n: edge.delay_steps })}</span>
      </div>
      <div className="small muted">
        {item.level === 1 ? t('infra.deLinkWith', { via }) : t('infra.deVia', { via })}
      </div>
    </li>
  );
}
