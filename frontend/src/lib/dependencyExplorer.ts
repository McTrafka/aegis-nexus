// Рабочая панель → «Инфраструктура» → «Зависимости»: чистая логика обозревателя критичных активов.
// Семантика связи (DependencyRead): dependent_id зависит от provider_id — отказ поставщика
// распространяется на потребителя. Всё считается по связям модели, без вероятностей и сценария.

import { compareText, t } from '../i18n/core';
import type { BusinessServiceRead, ComponentRead, DependencyRead } from '../api/types';
import { localizeData } from '../i18n/demoData';

type Edge = Pick<DependencyRead, 'provider_id' | 'dependent_id'>;

export type Direction = 'upstream' | 'downstream';

/** Один достижимый актив: уровень 1 — прямая связь, глубже — через цепочку звеньев. */
export interface ReachItem<E extends Edge = DependencyRead> {
  /** Достигнутый актив. */
  id: string;
  /** 1 — напрямую; 2 — «через 1 звено» и т. д. */
  level: number;
  /** Связь, по которой актив достигнут (от предыдущего уровня). */
  edge: E;
  /** Актив предыдущего уровня, через который достигнут этот (null для уровня 1). */
  viaId: string | null;
}

export interface Reach<E extends Edge = DependencyRead> {
  items: ReachItem<E>[];
  /** Уровни по возрастанию, внутри — в порядке обхода. */
  levels: Array<{ level: number; items: ReachItem<E>[] }>;
  /** В достижимой части графа найден цикл. */
  hasCycle: boolean;
}

interface Adjacency<E extends Edge> {
  upstream: Map<string, E[]>; // потребитель → его связи с поставщиками
  downstream: Map<string, E[]>; // поставщик → его связи с потребителями
}

function push<E>(m: Map<string, E[]>, k: string, v: E) {
  const list = m.get(k);
  if (list) list.push(v);
  else m.set(k, [v]);
}

export function buildAdjacency<E extends Edge>(deps: readonly E[]): Adjacency<E> {
  const upstream = new Map<string, E[]>();
  const downstream = new Map<string, E[]>();
  for (const d of deps) {
    if (d.provider_id === d.dependent_id) continue; // петля актива на себя не несёт информации
    push(upstream, d.dependent_id, d);
    push(downstream, d.provider_id, d);
  }
  return { upstream, downstream };
}

/** Обход в ширину с множеством посещённых: каждый актив встречается один раз, на кратчайшем уровне. */
export function reach<E extends Edge>(assetId: string, direction: Direction, deps: readonly E[], adj: Adjacency<E> = buildAdjacency(deps)): Reach<E> {
  const graph = direction === 'upstream' ? adj.upstream : adj.downstream;
  const next = (e: E) => (direction === 'upstream' ? e.provider_id : e.dependent_id);
  const seen = new Set<string>([assetId]);
  const items: ReachItem<E>[] = [];
  let frontier = [assetId];
  for (let level = 1; frontier.length; level++) {
    const upcoming: string[] = [];
    for (const cur of frontier) {
      for (const edge of graph.get(cur) ?? []) {
        const id = next(edge);
        if (seen.has(id)) continue;
        seen.add(id);
        items.push({ id, level, edge, viaId: level === 1 ? null : cur });
        upcoming.push(id);
      }
    }
    frontier = upcoming;
  }
  const levels: Reach<E>['levels'] = [];
  for (const it of items) {
    const last = levels[levels.length - 1];
    if (last && last.level === it.level) last.items.push(it);
    else levels.push({ level: it.level, items: [it] });
  }
  return { items, levels, hasCycle: hasCycle(assetId, seen, graph, next) };
}

/** Цикл в части графа, достижимой из актива (DFS с цветами). */
function hasCycle<E extends Edge>(root: string, reachable: ReadonlySet<string>, graph: Map<string, E[]>, next: (e: E) => string): boolean {
  const state = new Map<string, 1 | 2>(); // 1 — в стеке, 2 — завершён
  const stack: Array<{ id: string; i: number }> = [{ id: root, i: 0 }];
  state.set(root, 1);
  while (stack.length) {
    const top = stack[stack.length - 1];
    const edges = graph.get(top.id) ?? [];
    if (top.i >= edges.length) {
      state.set(top.id, 2);
      stack.pop();
      continue;
    }
    const to = next(edges[top.i++]);
    if (!reachable.has(to)) continue;
    const s = state.get(to);
    if (s === 1) return true;
    if (!s) {
      state.set(to, 1);
      stack.push({ id: to, i: 0 });
    }
  }
  return false;
}

export const levelTitle = (level: number): string => (level <= 1 ? t('infra.depDirect') : t('infra.depViaLinks', { n: level - 1 }));

// --- список активов ---------------------------------------------------------------------

export const CRITICALITY_ORDER = ['critical', 'high', 'medium', 'low'] as const;
const rank = (c: string) => {
  const i = (CRITICALITY_ORDER as readonly string[]).indexOf(c);
  return i < 0 ? CRITICALITY_ORDER.length : i;
};

export type CriticalityFilter = 'critical_high' | 'critical' | 'high' | 'medium' | 'low' | 'all';
export const DEFAULT_FILTER: CriticalityFilter = 'critical_high';

export const FILTERS: ReadonlyArray<{ id: CriticalityFilter; label: string }> = [
  { id: 'critical_high', get label() { return t('infra.depFilterCriticalHigh'); } },
  { id: 'critical', get label() { return t('infra.depFilterCritical'); } },
  { id: 'high', get label() { return t('infra.depFilterHigh'); } },
  { id: 'medium', get label() { return t('infra.depFilterMedium'); } },
  { id: 'low', get label() { return t('infra.depFilterLow'); } },
  { id: 'all', get label() { return t('infra.depFilterAll'); } },
];

export function matchesFilter(criticality: string, f: CriticalityFilter): boolean {
  if (f === 'all') return true;
  if (f === 'critical_high') return criticality === 'critical' || criticality === 'high';
  return criticality === f;
}

export interface AssetCounts {
  /** Транзитивных поставщиков: от скольких активов он зависит. */
  upstream: number;
  /** Транзитивных потребителей: сколько активов зависят от него. */
  downstream: number;
}

export function assetCounts(components: readonly ComponentRead[], deps: readonly DependencyRead[]): Map<string, AssetCounts> {
  const adj = buildAdjacency(deps);
  const out = new Map<string, AssetCounts>();
  for (const c of components) {
    out.set(c.id, { upstream: reach(c.id, 'upstream', deps, adj).items.length, downstream: reach(c.id, 'downstream', deps, adj).items.length });
  }
  return out;
}

export interface ExplorerRow {
  asset: ComponentRead;
  counts: AssetCounts;
}

/** Фильтр по критичности и поиск по названию/внешнему ключу; порядок: критичность, затем число зависящих от актива. */
export function listAssets(
  components: readonly ComponentRead[],
  deps: readonly DependencyRead[],
  opts: { filter?: CriticalityFilter; query?: string } = {},
): ExplorerRow[] {
  const q = (opts.query ?? '').trim().toLowerCase();
  const counts = assetCounts(components, deps);
  return components
    .filter((c) => matchesFilter(c.criticality, opts.filter ?? DEFAULT_FILTER))
    .filter((c) => !q || localizeData(c.name).toLowerCase().includes(q) || c.external_key.toLowerCase().includes(q))
    .map((asset) => ({ asset, counts: counts.get(asset.id)! }))
    .sort((a, b) => rank(a.asset.criticality) - rank(b.asset.criticality) || b.counts.downstream - a.counts.downstream || compareText(localizeData(a.asset.name), localizeData(b.asset.name)));
}

// --- бизнес-сервисы ----------------------------------------------------------------------

export interface DirectService {
  service: BusinessServiceRead;
  mandatory: boolean;
}

export interface IndirectService {
  service: BusinessServiceRead;
  /** Затронутые активы сервиса (потребители выбранного актива), в порядке состава сервиса. */
  assetIds: string[];
}

/** «Используют напрямую» — актив в составе сервиса; «через зависимости» — в составе есть актив, зависящий от выбранного. */
export function servicesForAsset(
  services: readonly BusinessServiceRead[],
  assetId: string,
  downstreamIds: ReadonlySet<string>,
): { direct: DirectService[]; indirect: IndirectService[] } {
  const direct: DirectService[] = [];
  const indirect: IndirectService[] = [];
  for (const service of services) {
    const own = service.components.find((c) => c.component_id === assetId);
    if (own) {
      direct.push({ service, mandatory: own.mandatory });
      continue;
    }
    const assetIds = [...new Set(service.components.map((c) => c.component_id).filter((id) => downstreamIds.has(id)))];
    if (assetIds.length) indirect.push({ service, assetIds });
  }
  const byName = (a: { service: BusinessServiceRead }, b: { service: BusinessServiceRead }) =>
    rank(a.service.criticality) - rank(b.service.criticality) || compareText(localizeData(a.service.name), localizeData(b.service.name));
  return { direct: direct.sort(byName), indirect: indirect.sort(byName) };
}
