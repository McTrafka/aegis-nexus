// 0.20.0 (issue #83): внешний набор для модели инфраструктуры.
// Решение Project Lead (2026-11-29): использованием набора единолично управляет учётная запись с отдельным
// серверным правом (aegisadmin в первом пилоте); другие администраторы его не получают. Все проверки — на
// сервере (схема CSV, sha256, provenance и права на использование, находки, организация); здесь — подписи.

import type { ComponentProvenanceRead, InfrastructureReadinessCheck, InfrastructureReadinessRead } from '../api/types';

export const CHECK_LABEL: Record<InfrastructureReadinessCheck['code'], string> = {
  schema: 'Схема CSV infrastructure-records-1.0',
  file_sha256: 'Файл не изменён (sha256)',
  provenance: 'Происхождение записано',
  usage_rights: 'Права на использование: цель cyber_risk_modelling и срок хранения',
  privacy_findings: 'Находки по приватности и качеству закрыты',
  organization: 'Набор вашей организации',
};

const REASON_LABEL: Record<string, string> = {
  'infrastructure_dataset.schema_invalid': 'файл не соответствует схеме или не проходит проверку импорта',
  'infrastructure_dataset.file_changed': 'сохранённый файл не совпадает со своей sha256',
  'dataset.format_not_csv': 'набор не в формате CSV',
  'policy.provenance_missing': 'provenance не записан',
  'usage.purpose_not_permitted': 'provenance не разрешает цель cyber_risk_modelling',
  'usage.retention_missing': 'не указан срок хранения',
  'policy.retention_expired': 'срок хранения истёк',
  'policy.finding_unresolved': 'есть открытые находки',
  'policy.finding_not_acceptable': 'находка принята, хотя принять её нельзя',
  'policy.personal_data_undeclared': 'персональные данные не заявлены в provenance',
  'policy.profile_missing': 'нет профиля версии',
  'policy.version_not_reviewable': 'версия не прошла профилирование',
};

export const reasonLabel = (code: string): string => REASON_LABEL[code] ?? code;

export interface ReadinessSummary {
  failed: InfrastructureReadinessCheck[];
  /** Что показать пользователю вместо кнопки импорта. */
  blockedBy: 'none' | 'checks' | 'right';
}

export function summarizeReadiness(state: InfrastructureReadinessRead | null | undefined): ReadinessSummary {
  const failed = (state?.checks ?? []).filter((c) => !c.passed);
  if (!state || !state.ready) return { failed, blockedBy: 'checks' };
  return { failed, blockedBy: state.granted ? 'none' : 'right' };
}

/** Пояснение к коду ошибки Backend; null — показать только стандартную панель. */
export function infrastructureErrorHint(status: number, code: string | undefined): string | null {
  switch (code) {
    case 'infrastructure_dataset.not_granted':
      return 'Импорт из внешнего набора выполняет только учётная запись с отдельным правом на модель инфраструктуры. Роль администратора его не даёт.';
    case 'infrastructure_dataset.not_ready':
      return 'Набор не прошёл проверки сервера. Значения из файла в ответе не показываются.';
    case 'infrastructure_dataset.schema_invalid':
      return 'Файл не соответствует схеме infrastructure-records-1.0 или не проходит проверку импорта. Значения из файла в ответе не показываются.';
    case 'infrastructure_dataset.file_changed':
      return 'Сохранённый файл набора больше не совпадает со своей контрольной суммой.';
    default:
      return status === 404 ? 'Версия не найдена в вашей организации.' : null;
  }
}

/** Строка паспорта актива «Источник». Без UUID в основном тексте: версия и sha256 — в деталях. */
export interface AssetSource {
  label: string;
  fromDataset: boolean;
  sha256: string | null;
  shortSha: string | null;
  datasetVersionId: string | null;
  observedAt: string;
  verified: string;
}

const SOURCE_TYPE: Record<ComponentProvenanceRead['source_type'], string> = {
  manual: 'ручной ввод',
  csv: 'CSV-файл',
  json: 'JSON-файл',
  synthetic: 'синтетические данные',
  document: 'документ',
  derived: 'вычислено',
};

const VERIFICATION: Record<ComponentProvenanceRead['verification_status'], string> = {
  unverified: 'не проверено',
  reviewed: 'проверено',
  approved: 'утверждено',
  rejected: 'отклонено',
};

export function assetSources(items: ComponentProvenanceRead[] | null | undefined): AssetSource[] {
  return (items ?? []).map((p) => {
    const fromDataset = !!p.source_dataset_version_id;
    const sha = p.source_sha256 ?? null;
    return {
      label: fromDataset ? 'Внешний набор данных, проверенный для модели инфраструктуры' : SOURCE_TYPE[p.source_type] ?? p.source_type,
      fromDataset,
      sha256: sha,
      shortSha: sha ? `${sha.slice(0, 8)}…${sha.slice(-4)}` : null,
      datasetVersionId: p.source_dataset_version_id ?? null,
      observedAt: p.observed_at,
      verified: VERIFICATION[p.verification_status] ?? p.verification_status,
    };
  });
}
