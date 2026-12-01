// Рабочая панель → «Инфраструктура»: чистая логика страницы цифровой модели.
// Только поля OpenAPI 0.17.0-working (ModelRead, ComponentRead, DependencyRead); без UUID в
// пользовательском тексте; ничего не изменяет.

import type { ComponentRead, DependencyRead, ModelRead } from '../api/types';
import { CRITICALITY_LABEL, DEPENDENCY_TYPE_LABEL, label } from './labels';
import { directLinks, impactedBy } from './topology';

/** Опубликованные модели — только их показывает пользовательская страница (новые версии первыми). */
export function publishedModels(models: readonly ModelRead[]): ModelRead[] {
  return models
    .filter((m) => m.status === 'published')
    .sort((a, b) => a.name.localeCompare(b.name, 'ru') || b.version_no - a.version_no);
}

/** Выбранная модель: запрошенная (если опубликована), иначе первая опубликованная. */
export function pickModel(published: readonly ModelRead[], requested: string | null): ModelRead | undefined {
  return published.find((m) => m.id === requested) ?? published[0];
}

export const modelTitle = (m: Pick<ModelRead, 'name' | 'version_no'>) => `${m.name} · v${m.version_no}`;

export interface InfraSummary {
  assets: number;
  critical: number;
  links: number;
  /** Загружено меньше, чем есть на сервере: показанные числа — по загруженной части. */
  partialAssets: boolean;
  partialLinks: boolean;
}

export function infraSummary(
  components: readonly ComponentRead[],
  deps: readonly DependencyRead[],
  totals: { components?: number; dependencies?: number } = {},
): InfraSummary {
  const ids = new Set(components.map((c) => c.id));
  return {
    assets: totals.components ?? components.length,
    critical: components.filter((c) => c.criticality === 'critical').length,
    links: totals.dependencies ?? deps.filter((d) => ids.has(d.provider_id) && ids.has(d.dependent_id)).length,
    partialAssets: (totals.components ?? components.length) > components.length,
    partialLinks: (totals.dependencies ?? deps.length) > deps.length,
  };
}

/** Понятное название типа актива; неизвестный тип показывается как есть. */
const TYPE_LABEL: Array<[RegExp, string]> = [
  [/firewall|\bfw\b|межсетев/, 'Межсетевой экран'],
  [/\bwaf\b|web_?application_?firewall/, 'Защита веб-приложений'],
  [/balancer|\blb\b|балансир/, 'Балансировщик нагрузки'],
  [/vpn/, 'VPN'],
  [/mail|smtp|почт/, 'Почта'],
  [/identity|directory|\bad\b|iam|idp|ldap/, 'Учётные записи и доступ'],
  [/\bdns\b/, 'DNS'],
  [/\bntp\b|time_?server/, 'Служба времени'],
  [/\bpki\b|cert/, 'Удостоверяющий центр'],
  [/\bsiem\b|\bsoc\b|monitoring/, 'Мониторинг безопасности'],
  [/backup|резерв/, 'Резервное копирование'],
  [/database|\bdb\b|sql|база/, 'База данных'],
  [/storage|хранил/, 'Хранилище'],
  [/endpoint|workstation|рабоч/, 'Рабочие места'],
  [/application|\bapp\b|приложен/, 'Приложение'],
  [/hypervisor|virtuali[sz]|виртуализ/, 'Виртуализация'],
  [/message_?bus|\besb\b|queue|broker|integration|интеграц/, 'Интеграционная шина'],
  [/power|\bups\b|питани/, 'Электропитание'],
  [/external|внешн/, 'Внешний сервис'],
  [/server|host|\bvm\b|сервер/, 'Сервер'],
  [/gateway|шлюз/, 'Шлюз'],
  [/network|router|switch|\bnet\b|сеть/, 'Сеть'],
  [/cloud|облак/, 'Облачный сервис'],
];

export function assetTypeLabel(type: string): string {
  const t = type.toLowerCase();
  return TYPE_LABEL.find(([re]) => re.test(t))?.[1] ?? type;
}

export const criticalityLabel = (c: string) => label(CRITICALITY_LABEL, c);

export interface LinkedAsset {
  name: string;
  /** Компонент найден в загруженной части модели — на него можно перейти на карте. */
  id: string | null;
  relation: string;
}

export interface AssetPassport {
  name: string;
  type: string;
  criticality: string;
  critical: boolean;
  capacity: string | null;
  /** «Зависит от»: прямые поставщики. */
  dependsOn: LinkedAsset[];
  /** «От него зависят»: прямые потребители. */
  dependents: LinkedAsset[];
  /** Все активы, которые пострадают при отказе (транзитивно), — названия. */
  impacted: string[];
  impactText: string;
}

const plural = (n: number, one: string, few: string, many: string) => {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
};

export const assetsWord = (n: number) => `${n} ${plural(n, 'актив', 'актива', 'активов')}`;

export function assetPassport(asset: ComponentRead, deps: readonly DependencyRead[], byId: ReadonlyMap<string, ComponentRead>): AssetPassport {
  const links = directLinks(asset.id, [...deps]);
  const named = (id: string, type: string): LinkedAsset => {
    const c = byId.get(id);
    return { name: c?.name ?? 'Актив вне загруженной части модели', id: c ? id : null, relation: label(DEPENDENCY_TYPE_LABEL, type) };
  };
  const impactedIds = [...impactedBy(asset.id, [...deps])];
  const impacted = impactedIds.map((id) => byId.get(id)?.name).filter((n): n is string => !!n).sort((a, b) => a.localeCompare(b, 'ru'));
  const unknown = impactedIds.length - impacted.length;
  let impactText = impactedIds.length
    ? `Потенциально затрагиваемых активов: ${impactedIds.length}. По связям зависимостей, без учёта вероятностей и сценария: ${impacted.slice(0, 6).join(', ')}${impacted.length > 6 ? ` и ещё ${impacted.length - 6}` : ''}.`
    : 'От этого актива не зависят другие активы модели — его отказ не распространяется дальше.';
  if (unknown) impactText += ` Названия ${unknown} из них нет в загруженной части модели.`;
  return {
    name: asset.name,
    type: assetTypeLabel(asset.component_type),
    criticality: criticalityLabel(asset.criticality),
    critical: asset.criticality === 'critical',
    capacity: asset.capacity,
    dependsOn: links.dependsOn.map((d) => named(d.provider_id, d.dependency_type)),
    dependents: links.affects.map((d) => named(d.dependent_id, d.dependency_type)),
    impacted,
    impactText,
  };
}

/** Актив по умолчанию: запрошенный, иначе первый критический с наибольшим числом последствий. */
export function pickAsset(components: readonly ComponentRead[], deps: readonly DependencyRead[], requested: string | null): ComponentRead | null {
  const hit = requested ? components.find((c) => c.id === requested) : undefined;
  if (hit) return hit;
  const pool = components.filter((c) => c.criticality === 'critical');
  const list = pool.length ? pool : [...components];
  let best: ComponentRead | null = null;
  let size = -1;
  for (const c of list) {
    const n = impactedBy(c.id, [...deps]).size;
    if (n > size) {
      best = c;
      size = n;
    }
  }
  return best;
}
