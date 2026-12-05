// 0.20.0 (issue #83): внешний набор для модели инфраструктуры.
// Решение Project Lead (2026-11-29): использованием набора единолично управляет учётная запись с отдельным
// серверным правом (aegisadmin в первом пилоте); другие администраторы его не получают. Все проверки — на
// сервере (схема CSV, sha256, provenance и права на использование, находки, организация); здесь — подписи.

import { lazyRecord, t } from '../i18n/core';
import type { ComponentProvenanceRead, InfrastructureReadinessCheck, InfrastructureReadinessRead } from '../api/types';

export const CHECK_LABEL: Record<InfrastructureReadinessCheck['code'], string> = lazyRecord<InfrastructureReadinessCheck['code']>({
  schema: () => t('infra.dsCheckSchema'),
  file_sha256: () => t('infra.dsCheckSha'),
  provenance: () => t('infra.dsCheckProvenance'),
  usage_rights: () => t('infra.dsCheckUsage'),
  privacy_findings: () => t('infra.dsCheckPrivacy'),
  organization: () => t('infra.dsCheckOrg'),
});

const REASON_LABEL: Record<string, string> = lazyRecord<string>({
  'infrastructure_dataset.schema_invalid': () => t('infra.dsReasonSchemaInvalid'),
  'infrastructure_dataset.file_changed': () => t('infra.dsReasonFileChanged'),
  'dataset.format_not_csv': () => t('infra.dsReasonNotCsv'),
  'policy.provenance_missing': () => t('infra.dsReasonProvMissing'),
  'usage.purpose_not_permitted': () => t('infra.dsReasonPurpose'),
  'usage.retention_missing': () => t('infra.dsReasonRetentionMissing'),
  'policy.retention_expired': () => t('infra.dsReasonRetentionExpired'),
  'policy.finding_unresolved': () => t('infra.dsReasonFindingOpen'),
  'policy.finding_not_acceptable': () => t('infra.dsReasonFindingNotAcceptable'),
  'policy.personal_data_undeclared': () => t('infra.dsReasonPersonal'),
  'policy.profile_missing': () => t('infra.dsReasonProfileMissing'),
  'policy.version_not_reviewable': () => t('infra.dsReasonNotReviewable'),
});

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
      return t('infra.dsHintNotGranted');
    case 'infrastructure_dataset.not_ready':
      return t('infra.dsHintNotReady');
    case 'infrastructure_dataset.schema_invalid':
      return t('infra.dsHintSchemaInvalid');
    case 'infrastructure_dataset.file_changed':
      return t('infra.dsHintFileChanged');
    default:
      return status === 404 ? t('infra.dsHintNotFound') : null;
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

const SOURCE_TYPE: Record<ComponentProvenanceRead['source_type'], string> = lazyRecord<ComponentProvenanceRead['source_type']>({
  manual: () => t('infra.dsSrcManual'),
  csv: () => t('infra.dsSrcCsv'),
  json: () => t('infra.dsSrcJson'),
  synthetic: () => t('infra.dsSrcSynthetic'),
  document: () => t('infra.dsSrcDocument'),
  derived: () => t('infra.dsSrcDerived'),
});

const VERIFICATION: Record<ComponentProvenanceRead['verification_status'], string> = lazyRecord<ComponentProvenanceRead['verification_status']>({
  unverified: () => t('infra.dsVerUnverified'),
  reviewed: () => t('infra.dsVerReviewed'),
  approved: () => t('infra.dsVerApproved'),
  rejected: () => t('infra.dsVerRejected'),
});

export function assetSources(items: ComponentProvenanceRead[] | null | undefined): AssetSource[] {
  return (items ?? []).map((p) => {
    const fromDataset = !!p.source_dataset_version_id;
    const sha = p.source_sha256 ?? null;
    return {
      label: fromDataset ? t('infra.dsSrcExternalDataset') : SOURCE_TYPE[p.source_type] ?? p.source_type,
      fromDataset,
      sha256: sha,
      shortSha: sha ? `${sha.slice(0, 8)}…${sha.slice(-4)}` : null,
      datasetVersionId: p.source_dataset_version_id ?? null,
      observedAt: p.observed_at,
      verified: VERIFICATION[p.verification_status] ?? p.verification_status,
    };
  });
}
