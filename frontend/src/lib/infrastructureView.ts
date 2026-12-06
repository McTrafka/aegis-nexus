// Рабочая панель → «Инфраструктура»: чистая логика страницы цифровой модели.
// Только поля OpenAPI 0.17.0-working (ModelRead, ComponentRead, DependencyRead); без UUID в
// пользовательском тексте; ничего не изменяет.

import type { ComponentRead, DependencyRead, ModelRead } from '../api/types';
import { CRITICALITY_LABEL, DEPENDENCY_TYPE_LABEL, label } from './labels';
import { compareText, t } from '../i18n/core';
import { directLinks, impactedBy } from './topology';
import { localizeData } from '../i18n/demoData';

/** Опубликованные модели — только их показывает пользовательская страница (новые версии первыми). */
export function publishedModels(models: readonly ModelRead[]): ModelRead[] {
  return models
    .filter((m) => m.status === 'published')
    .sort((a, b) => compareText(localizeData(a.name), localizeData(b.name)) || b.version_no - a.version_no);
}

/** Выбранная модель: запрошенная (если опубликована), иначе первая опубликованная. */
export function pickModel(published: readonly ModelRead[], requested: string | null): ModelRead | undefined {
  return published.find((m) => m.id === requested) ?? published[0];
}

export const modelTitle = (m: Pick<ModelRead, 'name' | 'version_no'>) => `${localizeData(m.name)} · v${m.version_no}`;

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
const TYPE_LABEL: Array<[RegExp, () => string]> = [
  [/firewall|\bfw\b|межсетев/, () => t('infra.viewTypeFirewall')],
  [/\bwaf\b|web_?application_?firewall/, () => t('infra.viewTypeWaf')],
  [/balancer|\blb\b|балансир/, () => t('infra.viewTypeBalancer')],
  [/vpn/, () => t('infra.viewTypeVpn')],
  [/mail|smtp|почт/, () => t('infra.viewTypeMail')],
  [/identity|directory|\bad\b|iam|idp|ldap/, () => t('infra.viewTypeIdentity')],
  [/\bdns\b/, () => t('infra.viewTypeDns')],
  [/\bntp\b|time_?server/, () => t('infra.viewTypeNtp')],
  [/\bpki\b|cert/, () => t('infra.viewTypePki')],
  [/\bsiem\b|\bsoc\b|monitoring/, () => t('infra.viewTypeSiem')],
  [/backup|резерв/, () => t('infra.viewTypeBackup')],
  [/database|\bdb\b|sql|база/, () => t('infra.viewTypeDatabase')],
  [/storage|хранил/, () => t('infra.viewTypeStorage')],
  [/endpoint|workstation|рабоч/, () => t('infra.viewTypeEndpoint')],
  [/application|\bapp\b|приложен/, () => t('infra.viewTypeApplication')],
  [/hypervisor|virtuali[sz]|виртуализ/, () => t('infra.viewTypeHypervisor')],
  [/message_?bus|\besb\b|queue|broker|integration|интеграц/, () => t('infra.viewTypeBus')],
  [/power|\bups\b|питани/, () => t('infra.viewTypePower')],
  [/external|внешн/, () => t('infra.viewTypeExternal')],
  [/server|host|\bvm\b|сервер/, () => t('infra.viewTypeServer')],
  [/gateway|шлюз/, () => t('infra.viewTypeGateway')],
  [/network|router|switch|\bnet\b|сеть/, () => t('infra.viewTypeNetwork')],
  [/cloud|облак/, () => t('infra.viewTypeCloud')],
];

export function assetTypeLabel(type: string): string {
  const lower = type.toLowerCase();
  return TYPE_LABEL.find(([re]) => re.test(lower))?.[1]() ?? type;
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

export const assetsWord = (n: number) => t('infra.viewAssets', { n });

export function assetPassport(asset: ComponentRead, deps: readonly DependencyRead[], byId: ReadonlyMap<string, ComponentRead>): AssetPassport {
  const links = directLinks(asset.id, [...deps]);
  const named = (id: string, type: string): LinkedAsset => {
    const c = byId.get(id);
    return { name: localizeData(c?.name) ?? t('infra.viewAssetOutside'), id: c ? id : null, relation: label(DEPENDENCY_TYPE_LABEL, type) };
  };
  const impactedIds = [...impactedBy(asset.id, [...deps])];
  const impacted = impactedIds.map((id) => localizeData(byId.get(id)?.name)).filter((n): n is string => !!n).sort(compareText);
  const unknown = impactedIds.length - impacted.length;
  let impactText = impactedIds.length
    ? t('infra.viewImpactSome', {
        n: impactedIds.length,
        names: impacted.slice(0, 6).join(', '),
        more: impacted.length > 6 ? t('infra.viewImpactMore', { k: impacted.length - 6 }) : '',
      })
    : t('infra.viewImpactNone');
  if (unknown) impactText += t('infra.viewImpactUnknown', { n: unknown });
  return {
    name: localizeData(asset.name),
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
