// Инфраструктура компании (ТЗ v2.0, раздел 5).
// Активы = компоненты модели, связи = зависимости (API 0.13.0). Зон, владельцев,
// статусов, уязвимостей и проверок в контракте нет — показываются как пустые состояния.

import { useMemo, useState, type KeyboardEvent } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useComponents, useDependencies, useModel, useModels } from '../api/queries';
import type { ComponentRead, DependencyRead, ModelRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { section } from '../navigation';
import { Kpi, NotInApi, SubNav } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon, type IconName } from '../components/Icon';
import { Card, DateTime, EmptyState, KeyValue, Modal, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { formatNumber } from '../lib/format';
import { directLinks, impactedBy, layoutTopology, NODE_H, NODE_W } from '../lib/topology';
import { ComponentEditor } from './ModelDetailPage';

/** Подразделы «Активы и модели» — из общей навигации (src/navigation.ts). */
export const INFRA_NAV = section('assets').items ?? [];

/** Порог отображения: до 500 активов (ТЗ 12) — дальше нужна фильтрация. */
const MAX_NODES = 500;

export function typeIcon(t: string): IconName {
  const s = t.toLowerCase();
  if (/(db|data|база|sql|storage)/.test(s)) return 'database';
  if (/(firewall|fw|network|net|vpn|router|switch|сеть)/.test(s)) return 'network';
  if (/(mail|почт|smtp)/.test(s)) return 'mail';
  if (/(cloud|облак|backup|резерв)/.test(s)) return 'cloud';
  if (/(directory|identity|ad|iam|idp)/.test(s)) return 'user';
  if (/(server|host|vm|сервер)/.test(s)) return 'server';
  return 'monitor';
}

function pickDefault(models: ModelRead[]): ModelRead | undefined {
  return models.find((m) => m.status === 'published') ?? models.find((m) => m.status === 'draft') ?? models[0];
}

const rawType = (c: ComponentRead) => c.component_type;

/** Карта зависимостей (только чтение): используется консолью и Рабочей панелью. */
export function Topology({
  components,
  deps,
  selected,
  onSelect,
  subLabel = rawType,
}: {
  components: ComponentRead[];
  deps: DependencyRead[];
  selected: string | null;
  onSelect: (id: string) => void;
  subLabel?: (c: ComponentRead) => string;
}) {
  const [onlyCritical, setOnlyCritical] = useState(components.length > 120);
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

  const layout = useMemo(
    () =>
      layoutTopology(
        visible.map((c) => ({ id: c.id, label: c.name, sub: subLabel(c), critical: c.criticality === 'critical' })),
        deps.map((d) => ({ id: d.id, from: d.provider_id, to: d.dependent_id })),
      ),
    [visible, deps, subLabel],
  );
  const hl = useMemo(() => (selected ? impactedBy(selected, deps) : new Set<string>()), [selected, deps]);

  if (!components.length) return <EmptyState>В модели нет активов</EmptyState>;

  const key = (e: KeyboardEvent, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onSelect(id);
    }
  };
  const trunc = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

  return (
    <>
      <div className="toolbar">
        <label className="check">
          <input type="checkbox" checked={onlyCritical} onChange={(e) => setOnlyCritical(e.target.checked)} />
          Только критические и их связи
        </label>
        <span className="topo-legend">
          <span>↓ поставщик → зависимый</span>
          <span><span className="neg">●</span> критический</span>
          <span><span className="pos">━</span> последствия отказа выбранного</span>
          {layout.hasCycle && <span className="neg">обнаружен цикл зависимостей</span>}
          {components.length > MAX_NODES && <span>показаны первые {MAX_NODES} из {components.length}</span>}
        </span>
      </div>
      <div className="topology" role="group" aria-label="Схема зависимостей активов">
        <svg width={layout.width} height={layout.height} viewBox={`0 0 ${layout.width} ${layout.height}`}>
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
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
                markerEnd="url(#arrow)"
              />
            );
          })}
          {layout.nodes.map((n) => (
            <g
              key={n.id}
              className={`topo-node ${n.critical ? 'topo-node--critical' : ''} ${selected === n.id ? 'topo-node--selected' : ''}`}
              transform={`translate(${n.x},${n.y})`}
              tabIndex={0}
              role="button"
              aria-pressed={selected === n.id}
              aria-label={`${n.label}, ${n.sub}${n.critical ? ', критический' : ''}`}
              onClick={() => onSelect(n.id)}
              onKeyDown={(e) => key(e, n.id)}
            >
              <rect width={NODE_W} height={NODE_H} rx={10} />
              <text x={12} y={23}>{trunc(n.label, 22)}</text>
              <text x={12} y={41} className="topo-node__sub">{trunc(n.sub, 18)}</text>
              {n.critical && <text x={NODE_W - 10} y={41} textAnchor="end" className="topo-crit">критич.</text>}
            </g>
          ))}
        </svg>
      </div>
    </>
  );
}

function Passport({ asset, deps, byId }: { asset: ComponentRead | null; deps: DependencyRead[]; byId: Map<string, ComponentRead> }) {
  if (!asset) return <EmptyState>Выберите актив на схеме или в таблице</EmptyState>;
  const impacted = impactedBy(asset.id, deps);
  return (
    <>
      <div className="passport__head">
        <span className="passport__icon"><Icon name={typeIcon(asset.component_type)} size={30} /></span>
        <div>
          <div className="passport__name">{asset.name}</div>
          <div className="muted">{asset.component_type} · <span className="mono">{asset.external_key}</span></div>
        </div>
      </div>
      <KeyValue
        items={[
          ['Критичность', <StatusBadge status={asset.criticality} />],
          ['Ёмкость', asset.capacity === null ? '—' : formatNumber(Number(asset.capacity))],
          ['Последствия отказа', impacted.size ? `${impacted.size} зависимых активов` : 'нет зависимых'],
          ['Изменён', <DateTime value={asset.updated_at} />],
        ]}
      />
      {impacted.size > 0 && (
        <p className="small muted">Пострадают: {[...impacted].slice(0, 6).map((id) => byId.get(id)?.name ?? id.slice(0, 8)).join(', ')}{impacted.size > 6 ? ` и ещё ${impacted.size - 6}` : ''}</p>
      )}
      <NotInApi title="Нет в паспорте API 0.13.0" needs={['владелец (INF 02)', 'статус «Под контролем» и др.', 'уязвимости', 'дата последней проверки', 'меры защиты', 'зона размещения']} />
    </>
  );
}

export function InfrastructurePage() {
  const [params, setParams] = useSearchParams();
  const models = useModels();
  const list = models.data?.items ?? [];
  const modelId = params.get('model') ?? pickDefault(list)?.id ?? '';
  const model = useModel(modelId);
  const comps = useComponents(modelId);
  const deps = useDependencies(modelId);
  const { can } = useAuth();
  const toast = useToast();
  const [adding, setAdding] = useState(false);

  const components = comps.data?.items ?? [];
  const dependencies = deps.data?.items ?? [];
  const byId = useMemo(() => new Map(components.map((c) => [c.id, c] as const)), [components]);
  const assetId = params.get('asset');
  const asset = (assetId && byId.get(assetId)) || components.find((c) => c.criticality === 'critical') || components[0] || null;
  const links = asset ? directLinks(asset.id, dependencies) : { dependsOn: [], affects: [] };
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
    { key: 'n', header: 'Актив', render: (c) => <span className="id"><Icon name={typeIcon(c.component_type)} size={18} />&nbsp;{c.name}</span> },
    { key: 't', header: 'Тип', render: (c) => c.component_type },
    { key: 'k', header: 'Ключ', render: (c) => <span className="mono">{c.external_key}</span> },
    { key: 'c', header: 'Критичность', render: (c) => <StatusBadge status={c.criticality} /> },
  ];

  return (
    <>
      <PageHeader
        title="Инфраструктура компании"
        subtitle="Активы, зоны и зависимости"
        actions={
          canAdd ? (
            <button type="button" className="btn btn--primary" onClick={() => setAdding(true)}>
              <Icon name="plus" /> Добавить актив
            </button>
          ) : undefined
        }
      />
      <SubNav items={INFRA_NAV} label="Подразделы: активы и модели" />

      <div className="toolbar">
        <label htmlFor="infra-model">Модель инфраструктуры</label>
        <select id="infra-model" value={modelId} onChange={(e) => set('model', e.target.value)} disabled={!list.length}>
          {models.isLoading && <option>Загрузка…</option>}
          {list.map((x) => <option key={x.id} value={x.id}>{x.name} · v{x.version_no} · {x.status}</option>)}
        </select>
        {m && <StatusBadge status={m.status} />}
        {m && <Link to={`/console/infrastructure/models/${m.id}`} className="btn btn--sm btn--ghost">Управление моделью <Icon name="chevronRight" size={16} /></Link>}
        {m && m.status !== 'draft' && <span className="muted small">Добавлять активы можно только в draft-версии модели</span>}
      </div>

      {models.error && <ErrorPanel error={models.error} onRetry={() => models.refetch()} />}
      {!models.isLoading && !list.length && !models.error && (
        <EmptyState>Моделей инфраструктуры нет. Создайте draft в <Link to="/console/infrastructure/models">реестре моделей</Link>.</EmptyState>
      )}

      {modelId && (
        <>
          <div className="kpis">
            <Kpi icon="layers" label="Всего активов" value={comps.data?.total} loading={comps.isLoading} to={`/console/infrastructure/models/${modelId}`} />
            <Kpi icon="alert" label="Критические" tone="coral" value={comps.data ? critical.length : undefined} loading={comps.isLoading} hint={comps.data && comps.data.total > components.length ? `из первых ${components.length}` : undefined} />
            <Kpi icon="user" label="Без владельца" tone="steel" unavailable="владелец актива" />
            <Kpi icon="clock" label="Требуют проверки" tone="amber" unavailable="дата последней проверки" />
          </div>

          <div className="grid-main">
            <Card title="Карта зависимостей">
              {comps.error || deps.error ? (
                <ErrorPanel error={comps.error ?? deps.error} onRetry={() => { comps.refetch(); deps.refetch(); }} />
              ) : comps.isLoading || deps.isLoading ? (
                <Spinner />
              ) : (
                <Topology components={components} deps={dependencies} selected={asset?.id ?? null} onSelect={(id) => set('asset', id)} />
              )}
              <p className="small muted">Зоны (Интернет, DMZ, корпоративная сеть, облако, филиалы) в API 0.13.0 отсутствуют — схема строится по направлению зависимостей.</p>
            </Card>
            <Card title="Паспорт актива">
              <Passport asset={asset} deps={dependencies} byId={byId} />
            </Card>
          </div>

          <div className="grid-2">
            <Card title="Критические активы">
              <DataTable
                columns={critCols}
                rows={critical}
                rowKey={(c) => c.id}
                loading={comps.isLoading}
                empty="Критических активов нет"
                onRowClick={(c) => set('asset', c.id)}
                caption="Критические активы"
              />
            </Card>
            <Card title={asset ? `Зависимости: ${asset.name}` : 'Зависимости'}>
              {!asset ? (
                <EmptyState>Выберите актив</EmptyState>
              ) : links.dependsOn.length + links.affects.length === 0 ? (
                <EmptyState>Прямых зависимостей нет</EmptyState>
              ) : (
                <div>
                  {links.dependsOn.map((d) => {
                    const o = byId.get(d.provider_id);
                    return (
                      <div className="dep-row" key={d.id}>
                        <span className="dep-pill">Зависит от</span>
                        <Icon name={typeIcon(o?.component_type ?? '')} />
                        <button type="button" className="linklike" onClick={() => set('asset', d.provider_id)}>{o?.name ?? d.provider_id.slice(0, 8)}</button>
                        <span className="muted small">{d.dependency_type} · вес {formatNumber(Number(d.weight), 2)}</span>
                      </div>
                    );
                  })}
                  {links.affects.map((d) => {
                    const o = byId.get(d.dependent_id);
                    return (
                      <div className="dep-row" key={d.id}>
                        <span className="dep-pill dep-pill--out">Влияет на</span>
                        <Icon name={typeIcon(o?.component_type ?? '')} />
                        <button type="button" className="linklike" onClick={() => set('asset', d.dependent_id)}>{o?.name ?? d.dependent_id.slice(0, 8)}</button>
                        <span className="muted small">{d.dependency_type} · вес {formatNumber(Number(d.weight), 2)}</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          </div>
        </>
      )}

      <Modal open={adding} title="Новый актив (компонент модели)" onClose={() => setAdding(false)}>
        {adding && m && (
          <ComponentEditor
            modelId={m.id}
            etag={model.data?.etag ?? null}
            onDone={() => {
              setAdding(false);
              toast('Актив добавлен');
            }}
          />
        )}
      </Modal>
    </>
  );
}
