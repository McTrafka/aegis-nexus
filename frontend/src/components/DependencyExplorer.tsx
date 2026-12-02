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
import { Icon } from './Icon';
import { Card, EmptyState, Notice, StatusBadge } from './ui';

const UNKNOWN = 'Актив вне загруженной части модели';
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const critBadge = (c: string) => <StatusBadge status={c} label={cap(label(CRITICALITY_LABEL, c))} />;

const stepsWord = (n: number) => {
  const m10 = n % 10;
  const m100 = n % 100;
  return m10 === 1 && m100 !== 11 ? 'шаг' : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? 'шага' : 'шагов';
};

export const DEPENDENCY_NOTE = 'Потенциальные связи по зависимостям модели, без учёта вероятностей и сценария: это не результат моделирования.';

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
      <Card title="Активы" className="dep-list">
        <div className="field">
          <label htmlFor="dep-search">Поиск по названию или ключу</label>
          <input id="dep-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Например, база данных" autoComplete="off" />
        </div>
        <div className="seg dep-filters" role="group" aria-label="Критичность активов">
          {FILTERS.map((f) => (
            <button key={f.id} type="button" className={`seg__btn ${filter === f.id ? 'seg__btn--active' : ''}`} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)} data-testid={`dep-filter-${f.id}`}>
              {f.label}
            </button>
          ))}
        </div>
        {partial?.components && <p className="small muted" data-testid="dep-partial-assets">Показаны первые {partial.components.shown} активов из {partial.components.total}: списки и счётчики — по загруженной части.</p>}
        {partial?.links && <p className="small muted" data-testid="dep-partial-links">Загружены первые {partial.links.shown} связей из {partial.links.total}: часть зависимостей может быть не видна.</p>}
        <p className="small muted" data-testid="dep-list-count" aria-live="polite">{rows.length ? `Найдено активов: ${rows.length}` : ''}</p>
        {rows.length ? (
          <ul className="dep-list__items" data-testid="dep-list">
            {rows.map(({ asset: a, counts }) => (
              <li key={a.id}>
                <button type="button" className={`dep-row ${a.id === selectedId ? 'dep-row--active' : ''}`} aria-pressed={a.id === selectedId} onClick={() => onSelect(a.id)} data-testid="dep-row">
                  <span className="dep-row__top">
                    <span className="dep-row__name">{a.name}</span>
                    {critBadge(a.criticality)}
                  </span>
                  <span className="dep-row__type muted small">{assetTypeLabel(a.component_type)}</span>
                  <span className="dep-row__counts small" data-testid="dep-row-counts">зависит от {counts.upstream} · от него зависят {counts.downstream}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>
            {components.length ? (
              <>Ничего не найдено. {filter !== 'all' && <button type="button" className="linklike" onClick={() => setFilter('all')}>Показать все активы</button>}</>
            ) : (
              'В модели пока нет активов.'
            )}
          </EmptyState>
        )}
      </Card>

      <section className="dep-detail" aria-label="Зависимости выбранного актива" data-testid="dep-detail">
        {asset ? (
          <AssetDependencies asset={asset} byId={byId} deps={deps} services={services} partialServices={partial?.services} onSelect={onSelect} />
        ) : (
          <Card><EmptyState>Выберите актив в списке, чтобы увидеть, от чего он зависит и что зависит от него.</EmptyState></Card>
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
  const nameOf = (id: string) => byId.get(id)?.name ?? UNKNOWN;

  return (
    <>
      <Card className="dep-headcard">
        <div className="dep-header" data-testid="dep-header">
          <div className="dep-header__main">
            <h2 className="dep-header__name" data-testid="dep-asset-name">{asset.name}</h2>
            <div className="dep-header__meta small">
              <span className="muted">{assetTypeLabel(asset.component_type)}</span>
              {critBadge(asset.criticality)}
              {asset.capacity !== null && <span className="muted">Ёмкость: {asset.capacity}</span>}
            </div>
          </div>
          <Link to={workspaceUrl.asset(asset.model_id, asset.id)} className="btn btn--ghost" data-testid="dep-show-on-map">
            <Icon name="network" size={16} /> Показать на карте
          </Link>
        </div>
        <p className="small muted dep-header__note" data-testid="dep-note">{DEPENDENCY_NOTE}</p>
        {(up.hasCycle || down.hasCycle) && (
          <Notice tone="warn"><span data-testid="dep-cycle">Есть циклическая зависимость: цепочки связей замыкаются, каждый актив показан один раз.</span></Notice>
        )}
      </Card>

      <div className="dep-columns">
        <ReachColumn title="От чего зависит" empty="Не зависит от других активов модели." reach={up.levels} nameOf={nameOf} byId={byId} rootName={asset.name} onSelect={onSelect} testid="dep-upstream" />
        <ReachColumn title="Что зависит от него" empty="Другие активы от него не зависят." reach={down.levels} nameOf={nameOf} byId={byId} rootName={asset.name} onSelect={onSelect} testid="dep-downstream" />
      </div>

      {svc ? (
        <Card title="Бизнес-сервисы, которые используют актив" className="dep-services">
          <div data-testid="dep-services" className="dep-services__body">
          {partialServices && <p className="small muted">Загружены первые {partialServices.shown} бизнес-сервисов из {partialServices.total}.</p>}
          <h3 className="ws-passport__h">Используют напрямую</h3>
          {svc.direct.length ? (
            <ul className="dep-svc" data-testid="dep-services-direct">
              {svc.direct.map(({ service, mandatory }) => (
                <li key={service.id}>
                  <span className="dep-svc__name">{service.name}</span> {critBadge(service.criticality)}
                  <span className="small muted"> · {mandatory ? 'обязательный' : 'необязательный'} актив · RTO {formatMinutes(service.rto_target_minutes)} · RPO {formatMinutes(service.rpo_target_minutes)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">Актив напрямую не входит в бизнес-сервисы модели.</p>
          )}
          <h3 className="ws-passport__h">Затронуты через зависимости</h3>
          {svc.indirect.length ? (
            <ul className="dep-svc" data-testid="dep-services-indirect">
              {svc.indirect.map(({ service, assetIds }) => (
                <li key={service.id}>
                  <span className="dep-svc__name">{service.name}</span> {critBadge(service.criticality)}
                  <span className="small muted"> · через {assetIds.map(nameOf).join(', ')} · RTO {formatMinutes(service.rto_target_minutes)} · RPO {formatMinutes(service.rpo_target_minutes)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">Через зависимые активы бизнес-сервисы не затрагиваются.</p>
          )}
          <p className="small muted">Сервис затронут, если в его составе есть актив, зависящий от выбранного (по связям модели, без учёта вероятностей и сценария).</p>
          </div>
        </Card>
      ) : (
        <Card><p className="muted small">Бизнес-сервисы модели недоступны вашей роли или не загружены.</p></Card>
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
        {c ? <button type="button" className="linklike dep-item__name" onClick={() => onSelect(c.id)}>{c.name}</button> : <span className="muted">{UNKNOWN}</span>}
        {c && critBadge(c.criticality)}
      </div>
      <div className="small muted">{c ? assetTypeLabel(c.component_type) : ''}</div>
      <div className="small dep-item__rel">
        <span>{cap(label(DEPENDENCY_TYPE_LABEL, edge.dependency_type))}</span>
        <span>вес {Number.isFinite(weight) ? formatNumber(weight, 2) : '—'}</span>
        <span>вероятность распространения {Number.isFinite(prob) ? formatPercent(prob, 0, true) : '—'}</span>
        <span>задержка {edge.delay_steps} {stepsWord(edge.delay_steps)}</span>
      </div>
      <div className="small muted">
        {item.level === 1 ? `Связь с «${via}»` : `Через «${via}»`}
      </div>
    </li>
  );
}
