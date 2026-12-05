// Внешние датасеты (V14): проверки форм по ограничениям OpenAPI и подписи для кодов Backend.
// Решения о допуске принимает Backend (policy.approvable / blockers); здесь только отображение.

import type {
  ExternalDatasetFindingResolutionCreate,
  ExternalDatasetProvenanceCreate,
  ExternalDatasetVersionRead,
} from '../api/types';
import { lazyRecord, t } from '../i18n/core';

export type Finding = ExternalDatasetVersionRead['findings'][number];
export type Blocker = ExternalDatasetVersionRead['policy']['blockers'][number];
export type LawfulBasis = ExternalDatasetProvenanceCreate['lawful_basis'];
export type Purpose = ExternalDatasetProvenanceCreate['permitted_purposes'][number];

/** Форматы из ExternalDatasetAssetRead.asset_format. */
export const DATASET_FORMATS = ['csv', 'json', 'ndjson', 'parquet', 'xlsx'] as const;

export function checkDatasetFile(file: { name: string; size: number } | null): string | null {
  if (!file) return t('ml.fileChoose');
  if (file.size === 0) return t('ml.fileEmpty');
  const ext = file.name.toLowerCase().split('.').pop() ?? '';
  if (!(DATASET_FORMATS as readonly string[]).includes(ext)) return t('ml.fileFormat', { ext, formats: DATASET_FORMATS.join(', ') });
  return null;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} ${t('ml.unitB')}`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} ${t('ml.unitKB')}`;
  return `${(n / 1024 / 1024).toFixed(1)} ${t('ml.unitMB')}`;
}

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Решения, которые Backend примет для находки: секреты и номера карт — только false_positive. */
export function allowedDecisions(f: Pick<Finding, 'status' | 'acceptable'>): Array<ExternalDatasetFindingResolutionCreate['decision']> {
  if (f.status !== 'open') return [];
  return f.acceptable ? ['accepted', 'false_positive'] : ['false_positive'];
}

export function checkRationale(r: string): string | null {
  const text = r.trim();
  if (text.length < 10) return t('ml.rationaleShort');
  if (text.length > 2000) return t('ml.rationaleLong');
  return null;
}

export const BLOCKER_LABEL: Record<Blocker['reason'], string> = lazyRecord<Blocker['reason']>({
  'policy.version_not_reviewable': () => t('ml.bVersionNotReviewable'),
  'policy.profile_missing': () => t('ml.bProfileMissing'),
  'policy.provenance_missing': () => t('ml.bProvenanceMissing'),
  'policy.retention_expired': () => t('ml.bRetentionExpired'),
  'policy.finding_unresolved': () => t('ml.bFindingUnresolved'),
  'policy.finding_not_acceptable': () => t('ml.bFindingNotAcceptable'),
  'policy.personal_data_undeclared': () => t('ml.bPersonalUndeclared'),
});

export const FINDING_LABEL: Record<Finding['finding_type'], string> = lazyRecord<Finding['finding_type']>({
  personal_data: () => t('ml.fPersonal'),
  secret: () => t('ml.fSecret'),
  duplicate: () => t('ml.fDuplicate'),
  missing_value: () => t('ml.fMissing'),
  schema: () => t('ml.fSchema'),
  quality: () => t('ml.fQuality'),
  target_leakage: () => t('ml.fLeakage'),
});

export const PRIVACY_TYPES: ReadonlyArray<Finding['finding_type']> = ['personal_data', 'secret'];

export function splitFindings(findings: Finding[]): { privacy: Finding[]; quality: Finding[] } {
  return {
    privacy: findings.filter((f) => PRIVACY_TYPES.includes(f.finding_type)),
    quality: findings.filter((f) => !PRIVACY_TYPES.includes(f.finding_type)),
  };
}

/** Пары [код, подпись], где подпись вычисляется при каждом чтении — следует за языком интерфейса. */
function lazyPairs<K extends string>(defs: Array<[K, () => string]>): Array<[K, string]> {
  return defs.map(([key, label]) => {
    const pair = [key, ''] as [K, string];
    Object.defineProperty(pair, 1, { enumerable: true, get: label });
    return pair;
  });
}

export const LAWFUL_BASES: Array<[LawfulBasis, string]> = lazyPairs<LawfulBasis>([
  ['no_personal_data', () => t('ml.lbNoPersonal')],
  ['consent', () => t('ml.lbConsent')],
  ['contract', () => t('ml.lbContract')],
  ['legal_obligation', () => t('ml.lbLegal')],
  ['vital_interests', () => t('ml.lbVital')],
  ['public_task', () => t('ml.lbPublic')],
  ['legitimate_interests', () => t('ml.lbLegitimate')],
]);

export const PURPOSES: Array<[Purpose, string]> = lazyPairs<Purpose>([
  ['cyber_risk_modelling', () => t('ml.puRisk')],
  ['model_training', () => t('ml.puTraining')],
  ['model_validation', () => t('ml.puValidation')],
  ['reporting', () => t('ml.puReporting')],
  ['research', () => t('ml.puResearch')],
]);

export interface ProvenanceForm {
  source_owner: string;
  source_uri: string;
  lawful_basis: LawfulBasis;
  permitted_purposes: Purpose[];
  license_or_terms: string;
  contains_personal_data: boolean;
  retention_until: string;
}

/** Тело POST provenance строго по схеме; пустые необязательные поля → null. */
export function buildProvenance(f: ProvenanceForm): { body?: ExternalDatasetProvenanceCreate; errors: Partial<Record<keyof ProvenanceForm, string>> } {
  const errors: Partial<Record<keyof ProvenanceForm, string>> = {};
  const owner = f.source_owner.trim();
  const uri = f.source_uri.trim();
  const terms = f.license_or_terms.trim();
  if (!owner) errors.source_owner = t('ml.ownerRequired');
  else if (owner.length > 255) errors.source_owner = t('ml.maxLen', { n: 255 });
  if (uri.length > 2048) errors.source_uri = t('ml.maxLen', { n: 2048 });
  if (!terms) errors.license_or_terms = t('ml.termsRequired');
  else if (terms.length > 500) errors.license_or_terms = t('ml.maxLen', { n: 500 });
  if (f.retention_until && !/^\d{4}-\d{2}-\d{2}$/.test(f.retention_until)) errors.retention_until = t('ml.dateFormat');
  if (Object.keys(errors).length) return { errors };
  return {
    errors,
    body: {
      source_owner: owner,
      source_uri: uri || null,
      lawful_basis: f.lawful_basis,
      permitted_purposes: [...new Set(f.permitted_purposes)],
      license_or_terms: terms,
      contains_personal_data: f.contains_personal_data,
      retention_until: f.retention_until || null,
    },
  };
}
