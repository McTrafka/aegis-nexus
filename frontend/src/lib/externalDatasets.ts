// Внешние датасеты (V14): проверки форм по ограничениям OpenAPI и подписи для кодов Backend.
// Решения о допуске принимает Backend (policy.approvable / blockers); здесь только отображение.

import type {
  ExternalDatasetFindingResolutionCreate,
  ExternalDatasetProvenanceCreate,
  ExternalDatasetVersionRead,
} from '../api/types';

export type Finding = ExternalDatasetVersionRead['findings'][number];
export type Blocker = ExternalDatasetVersionRead['policy']['blockers'][number];
export type LawfulBasis = ExternalDatasetProvenanceCreate['lawful_basis'];
export type Purpose = ExternalDatasetProvenanceCreate['permitted_purposes'][number];

/** Форматы из ExternalDatasetAssetRead.asset_format. */
export const DATASET_FORMATS = ['csv', 'json', 'ndjson', 'parquet', 'xlsx'] as const;

export function checkDatasetFile(file: { name: string; size: number } | null): string | null {
  if (!file) return 'Выберите файл';
  if (file.size === 0) return 'Файл пустой';
  const ext = file.name.toLowerCase().split('.').pop() ?? '';
  if (!(DATASET_FORMATS as readonly string[]).includes(ext)) return `Формат .${ext} не поддерживается: ${DATASET_FORMATS.join(', ')}`;
  return null;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} Б`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} КБ`;
  return `${(n / 1024 / 1024).toFixed(1)} МБ`;
}

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Решения, которые Backend примет для находки: секреты и номера карт — только false_positive. */
export function allowedDecisions(f: Pick<Finding, 'status' | 'acceptable'>): Array<ExternalDatasetFindingResolutionCreate['decision']> {
  if (f.status !== 'open') return [];
  return f.acceptable ? ['accepted', 'false_positive'] : ['false_positive'];
}

export function checkRationale(r: string): string | null {
  const t = r.trim();
  if (t.length < 10) return 'Обоснование — не короче 10 символов';
  if (t.length > 2000) return 'Обоснование — не длиннее 2000 символов';
  return null;
}

export const BLOCKER_LABEL: Record<Blocker['reason'], string> = {
  'policy.version_not_reviewable': 'Версия не в статусе, допускающем рассмотрение',
  'policy.profile_missing': 'Нет профиля данных',
  'policy.provenance_missing': 'Не записано происхождение (provenance)',
  'policy.retention_expired': 'Истёк срок хранения',
  'policy.finding_unresolved': 'Есть нерешённые находки',
  'policy.finding_not_acceptable': 'Есть находка, которую нельзя принять',
  'policy.personal_data_undeclared': 'Персональные данные не заявлены в provenance',
};

export const FINDING_LABEL: Record<Finding['finding_type'], string> = {
  personal_data: 'Персональные данные',
  secret: 'Секрет',
  duplicate: 'Дубликаты',
  missing_value: 'Пропуски',
  schema: 'Схема',
  quality: 'Качество',
  target_leakage: 'Утечка целевой переменной',
};

export const PRIVACY_TYPES: ReadonlyArray<Finding['finding_type']> = ['personal_data', 'secret'];

export function splitFindings(findings: Finding[]): { privacy: Finding[]; quality: Finding[] } {
  return {
    privacy: findings.filter((f) => PRIVACY_TYPES.includes(f.finding_type)),
    quality: findings.filter((f) => !PRIVACY_TYPES.includes(f.finding_type)),
  };
}

export const LAWFUL_BASES: Array<[LawfulBasis, string]> = [
  ['no_personal_data', 'Нет персональных данных'],
  ['consent', 'Согласие'],
  ['contract', 'Договор'],
  ['legal_obligation', 'Обязанность по закону'],
  ['vital_interests', 'Жизненно важные интересы'],
  ['public_task', 'Публичная задача'],
  ['legitimate_interests', 'Законный интерес'],
];

export const PURPOSES: Array<[Purpose, string]> = [
  ['cyber_risk_modelling', 'Моделирование киберрисков'],
  ['model_training', 'Обучение моделей'],
  ['model_validation', 'Валидация моделей'],
  ['reporting', 'Отчётность'],
  ['research', 'Исследования'],
];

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
  if (!owner) errors.source_owner = 'Укажите владельца источника';
  else if (owner.length > 255) errors.source_owner = 'Не длиннее 255 символов';
  if (uri.length > 2048) errors.source_uri = 'Не длиннее 2048 символов';
  if (!terms) errors.license_or_terms = 'Укажите лицензию или условия';
  else if (terms.length > 500) errors.license_or_terms = 'Не длиннее 500 символов';
  if (f.retention_until && !/^\d{4}-\d{2}-\d{2}$/.test(f.retention_until)) errors.retention_until = 'Дата в формате ГГГГ-ММ-ДД';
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
