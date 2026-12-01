// Общий вид цифровой модели инфраструктуры: одна и та же карта зависимостей, паспорт актива и
// показатели в Рабочей панели и в Технической консоли. Консоль добавляет к ним только средства
// управления моделью (выбор черновиков, добавление актива, таблицы), но не другое содержание.

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Link } from 'react-router';
import { useComponentProvenance } from '../api/queries';
import type { BusinessServiceRead, ComponentRead, DependencyRead, RiskRead, ScenarioVersionDetail } from '../api/types';
import { assetSources } from '../lib/infrastructureDataset';
import { assetPassport, assetTypeLabel, assetsWord, infraSummary, type LinkedAsset } from '../lib/infrastructureView';
import { BAND_LABEL, CRITICALITY_LABEL, label, labelCap } from '../lib/labels';
import { workspaceUrl } from '../routes';
import { impactedBy, layoutTopology, NODE_H, NODE_W } from '../lib/topology';
import { Kpi } from './blocks';
import { Icon, type IconName } from './Icon';
import { DateTime, EmptyState, KeyValue, Notice, Spinner, StatusBadge } from './ui';

/** Порог отображения: до 500 активов (ТЗ 12) — дальше нужна фильтрация. */
const MAX_NODES = 500;
const ZOOM_MIN = 0.4;
const ZOOM_MAX = 2.5;
const ZOOM_STEP = 0.2;

export function typeIcon(t: string): IconName {
  const s = t.toLowerCase();
  if (/(db|data|база|sql|storage)/.test(s)) return 'database';
  if (/(firewall|fw|waf|network|net|vpn|router|switch|balancer|gateway|сеть)/.test(s)) return 'network';
  if (/(mail|почт|smtp)/.test(s)) return 'mail';
  if (/(cloud|облак|backup|резерв)/.test(s)) return 'cloud';
  if (/(directory|identity|ad|iam|idp)/.test(s)) return 'user';
  if (/(pki|cert)/.test(s)) return 'lock';
  if (/(power|ups|питан)/.test(s)) return 'bolt';
  if (/(server|host|vm|hypervisor|сервер)/.test(s)) return 'server';
  if (/(external|внеш)/.test(s)) return 'globe';
  return 'monitor';
}

const typeOf = (c: ComponentRead) => assetTypeLabel(c.component_type);
const trunc = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** Показатели модели: одинаковые в Рабочей панели и в консоли. */
export function InfraKpis({
  components,
  deps,
  totals,
  loadingAssets,
  loadingLinks,
  services,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  totals: { components?: number; dependencies?: number };
  loadingAssets: boolean;
  loadingLinks: boolean;
  /** Бизнес-сервисы модели (0.22.0); undefined — нет данных или права. */
  services?: { count: number; loading: boolean };
}) {
  const summary = infraSummary(components, deps, totals);
  const assetsReady = totals.components !== undefined;
  const linksReady = totals.dependencies !== undefined;
  return (
    <div className="kpis kpis--fit" data-testid="infra-kpis">
      <Kpi icon="layers" label="Активы" value={assetsReady ? summary.assets : undefined} loading={loadingAssets} hint={summary.partialAssets ? `на карте первые ${components.length}` : undefined} />
      <Kpi icon="alert" label="Критические активы" tone="coral" value={assetsReady ? summary.critical : undefined} loading={loadingAssets} hint={summary.partialAssets ? `среди первых ${components.length}` : undefined} />
      <Kpi icon="network" label="Связи" tone="steel" value={linksReady ? summary.links : undefined} loading={loadingLinks} hint={summary.partialLinks ? `на карте первые ${deps.length}` : undefined} />
      {services && <Kpi icon="building" label="Бизнес-сервисы" tone="steel" value={services.loading ? undefined : services.count} loading={services.loading} />}
    </div>
  );
}

function TopologySvg({
  components,
  deps,
  selected,
  onSelect,
  expanded,
  zoom,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  selected: string | null;
  onSelect: (id: string) => void;
  expanded: boolean;
  zoom: number;
}) {
  const layout = useMemo(
    () =>
      layoutTopology(
        components.map((c) => ({ id: c.id, label: c.name, sub: typeOf(c), critical: c.criticality === 'critical' })),
        deps.map((d) => ({ id: d.id, from: d.provider_id, to: d.dependent_id })),
      ),
    [components, deps],
  );
  const hl = useMemo(() => (selected ? impactedBy(selected, deps) : new Set<string>()), [selected, deps]);
  const key = (e: KeyboardEvent, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onSelect(id);
    }
  };
  const marker = expanded ? 'arrow-x' : 'arrow';
  // В карточке схема вписывается в ширину; в развёрнутом виде — в масштабе, с прокруткой.
  const size = expanded ? { width: layout.width * zoom, height: layout.height * zoom } : {};
  return (
    <svg {...size} viewBox={`0 0 ${layout.width} ${layout.height}`} data-testid={expanded ? 'topology-expanded-svg' : undefined}>
      <defs>
        <marker id={marker} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 10 5 0 10z" fill="rgba(143,201,232,0.6)" />
        </marker>
      </defs>
      {layout.edges.map((e) => {
        const on = selected !== null && (e.from === selected || hl.has(e.from)) && hl.has(e.to);
        const my = (e.y1 + e.y2) / 2;
        return (
          <path
            key={e.id}
            className={`topo-edge ${on ? 'topo-edge--hl' : ''}`}
            d={`M${e.x1},${e.y1} C${e.x1},${my} ${e.x2},${my} ${e.x2},${e.y2}`}
            markerEnd={`url(#${marker})`}
          />
        );
      })}
      {layout.nodes.map((n) => (
        <g
          key={n.id}
          className={`topo-node ${n.critical ? 'topo-node--critical' : ''} ${selected === n.id ? 'topo-node--selected' : ''} ${hl.has(n.id) ? 'topo-node--impacted' : ''}`}
          transform={`translate(${n.x},${n.y})`}
          tabIndex={0}
          role="button"
          aria-pressed={selected === n.id}
          aria-label={`${n.label}, ${n.sub}${n.critical ? ', критический' : ''}`}
          onClick={() => onSelect(n.id)}
          onKeyDown={(e) => key(e, n.id)}
        >
          <title>{`${n.label} — ${n.sub}${n.critical ? ', критический' : ''}`}</title>
          <rect width={NODE_W} height={NODE_H} rx={10} />
          <text x={12} y={23}>{trunc(n.label, 22)}</text>
          <text x={12} y={41} className="topo-node__sub">{trunc(n.sub, n.critical ? 13 : 24)}</text>
          {n.critical && <text x={NODE_W - 10} y={41} textAnchor="end" className="topo-crit">критич.</text>}
        </g>
      ))}
    </svg>
  );
}

/** Карта зависимостей (только чтение) с развёрнутым полноэкранным видом и масштабом. */
export function Topology({
  components,
  deps,
  selected,
  onSelect,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const [onlyCritical, setOnlyCritical] = useState(components.length > 120);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);

  const visible = useMemo(() => {
    if (!onlyCritical) return components.slice(0, MAX_NODES);
    // Критические активы и их прямые соседи
    const crit = new Set(components.filter((c) => c.criticality === 'critical').map((c) => c.id));
    const keep = new Set(crit);
    for (const d of deps) {
      if (crit.has(d.provider_id)) keep.add(d.dependent_id);
      if (crit.has(d.dependent_id)) keep.add(d.provider_id);
    }
    return components.filter((c) => keep.has(c.id)).slice(0, MAX_NODES);
  }, [components, deps, onlyCritical]);

  const layoutWidth = useMemo(
    () => layoutTopology(visible.map((c) => ({ id: c.id, label: c.name, sub: '', critical: false })), deps.map((d) => ({ id: d.id, from: d.provider_id, to: d.dependent_id }))),
    [visible, deps],
  );

  const fit = () => {
    const w = viewport.current?.clientWidth ?? 0;
    if (w > 0) setZoom(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.floor(((w - 16) / layoutWidth.width) * 10) / 10)));
  };

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (expanded && !d.open) {
      d.showModal();
      fit();
    }
    if (!expanded && d.open) d.close();
  }, [expanded]);

  if (!components.length) return <EmptyState>В модели нет активов</EmptyState>;

  const selectedAsset = selected ? components.find((c) => c.id === selected) : undefined;
  const impacted = selected ? impactedBy(selected, deps).size : 0;
  const zoomBy = (delta: number) => setZoom((z) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round((z + delta) * 10) / 10)));

  const filter = (
    <label className="check">
      <input type="checkbox" checked={onlyCritical} onChange={(e) => setOnlyCritical(e.target.checked)} />
      Только критические и их связи
    </label>
  );
  const legend = (
    <span className="topo-legend">
      <span>↓ поставщик → зависимый</span>
      <span><span className="neg">●</span> критический</span>
      <span><span className="pos">━</span> последствия отказа выбранного</span>
      {layoutWidth.hasCycle && <span className="neg">обнаружен цикл зависимостей</span>}
      {components.length > MAX_NODES && <span>показаны первые {MAX_NODES} из {components.length}</span>}
    </span>
  );

  return (
    <>
      <div className="toolbar">
        {filter}
        {legend}
        <button type="button" className="btn btn--sm btn--ghost topo-expand" onClick={() => setExpanded(true)} data-testid="topology-expand">
          <Icon name="scale" size={16} /> Развернуть карту
        </button>
      </div>
      <div className="topology" role="group" aria-label="Схема зависимостей активов">
        <TopologySvg components={visible} deps={deps} selected={selected} onSelect={onSelect} expanded={false} zoom={1} />
      </div>

      <dialog
        ref={dialog}
        className="topo-full"
        aria-label="Карта зависимостей — развёрнутый вид"
        onClose={() => setExpanded(false)}
        data-testid="topology-expanded"
      >
        {expanded && (
          <div className="topo-full__body">
            <div className="topo-full__bar">
              <strong className="topo-full__title">Карта зависимостей</strong>
              {filter}
              <span className="topo-full__zoom" role="group" aria-label="Масштаб">
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => zoomBy(-ZOOM_STEP)} disabled={zoom <= ZOOM_MIN} aria-label="Уменьшить">−</button>
                <span className="mono small" aria-live="polite">{Math.round(zoom * 100)} %</span>
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => zoomBy(ZOOM_STEP)} disabled={zoom >= ZOOM_MAX} aria-label="Увеличить">+</button>
                <button type="button" className="btn btn--sm btn--ghost" onClick={fit}>По ширине</button>
                <button type="button" className="btn btn--sm btn--ghost" onClick={() => setZoom(1)}>100 %</button>
              </span>
              <button type="button" className="btn btn--sm btn--primary topo-full__close" onClick={() => setExpanded(false)} data-testid="topology-collapse">
                Свернуть
              </button>
            </div>
            <div className="topo-full__info">
              {legend}
              {selectedAsset && (
                <span className="small" data-testid="topology-expanded-selected">
                  Выбран: <strong>{selectedAsset.name}</strong> · {typeOf(selectedAsset)} · потенциально затрагиваемых активов: {impacted}
                </span>
              )}
            </div>
            <div className="topo-full__viewport" ref={viewport}>
              <TopologySvg components={visible} deps={deps} selected={selected} onSelect={onSelect} expanded zoom={zoom} />
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}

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

/** Паспорт актива: одинаковый в Рабочей панели и в консоли. */
export function AssetPassport({
  asset,
  onSelect,
  deps,
  byId,
  services,
  risks,
  scenarios,
  canLaunch,
}: {
  asset: ComponentRead | null;
  onSelect: (id: string) => void;
  deps: DependencyRead[];
  byId: Map<string, ComponentRead>;
  /** Бизнес-сервисы модели (0.22.0); undefined — не загружены или недоступны роли. */
  services?: readonly BusinessServiceRead[];
  /** Риски реестра; undefined — недоступны роли. */
  risks?: readonly RiskRead[];
  /** Опубликованные сценарии модели с составом (0.22.0); undefined — недоступны роли. */
  scenarios?: readonly ScenarioVersionDetail[];
  /** Можно ли запускать моделирование (ссылка на мастер с выбранным сценарием). */
  canLaunch?: boolean;
}) {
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
      {services && <AssetServices assetId={asset.id} services={services} />}
      {scenarios && <AssetScenarios asset={asset} scenarios={scenarios} canLaunch={!!canLaunch} />}
      {risks && <AssetRisks assetId={asset.id} risks={risks} />}
      <AssetSource asset={asset} />
    </div>
  );
}

/** Бизнес-сервисы, в которые входит актив (0.22.0): обязательный актив — без него сервис не работает. */
function AssetServices({ assetId, services }: { assetId: string; services: readonly BusinessServiceRead[] }) {
  const own = services
    .map((s) => ({ s, link: s.components.find((c) => c.component_id === assetId) }))
    .filter((x): x is { s: BusinessServiceRead; link: BusinessServiceRead['components'][number] } => !!x.link);
  return (
    <div data-testid="asset-services">
      <h3 className="ws-passport__h">Бизнес-сервисы</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map(({ s, link }) => (
            <li key={s.id}>
              {s.name}
              <span className="muted small"> — {link.mandatory ? 'обязательный актив' : 'вспомогательный актив'}, критичность сервиса: {label(CRITICALITY_LABEL, s.criticality)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">Актив не входит в описанные бизнес-сервисы модели.</p>
      )}
    </div>
  );
}

/** Сценарии атак, которые начинаются с актива: из паспорта можно сразу перейти к запуску. */
function AssetScenarios({ asset, scenarios, canLaunch }: { asset: ComponentRead; scenarios: readonly ScenarioVersionDetail[]; canLaunch: boolean }) {
  const own = scenarios.filter((s) => s.seeds.some((x) => x.component_id === asset.id) || s.common_cause_events.some((e) => e.target_component_ids.includes(asset.id)));
  return (
    <div data-testid="asset-scenarios">
      <h3 className="ws-passport__h">Сценарии атак с этого актива</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map((s) => (
            <li key={s.version_id}>
              {canLaunch ? (
                <Link to={workspaceUrl.newRun(new URLSearchParams({ model: asset.model_id, scenario: s.version_id }))} title="Открыть мастер запуска с этим сценарием">{s.name}</Link>
              ) : (
                s.name
              )}
              <span className="muted small"> — {s.seeds.some((x) => x.component_id === asset.id) ? 'атака начинается с этого актива' : 'актив задет общей причиной отказа'}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">Опубликованных сценариев, начинающихся с этого актива, нет.</p>
      )}
    </div>
  );
}

/** Риски реестра, связанные с активом: переход в карточку риска. */
function AssetRisks({ assetId, risks }: { assetId: string; risks: readonly RiskRead[] }) {
  const own = risks.filter((r) => r.asset_ids.includes(assetId));
  return (
    <div data-testid="asset-risks">
      <h3 className="ws-passport__h">Риски</h3>
      {own.length ? (
        <ul className="linked-assets">
          {own.map((r) => {
            const band = r.latest_residual_band ?? r.latest_inherent_band;
            return (
              <li key={r.id}>
                <Link to={workspaceUrl.risk(r.id)}>{r.title}</Link>
                <span className="muted small"> — {band ? `уровень ${label(BAND_LABEL, band)}` : 'не оценён'}</span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="muted small">С этим активом риски не связаны.</p>
      )}
    </div>
  );
}

export const MAP_HINT =
  'Стрелка ведёт от актива к тем, кто от него зависит. Выберите актив: откроется паспорт, а цветом выделится всё, что потенциально затрагивается по связям зависимостей (без учёта вероятностей).';
