// V14.6a: черновик feature mapping в интерфейсе.
// Окончательное решение принимает Backend (API + триггеры PostgreSQL): покрытие колонок, классы
// чувствительности, совместимость типов, пропуски, target, split, два независимых голоса.
// Здесь — предложение начального сопоставления по профилю и подсказки, чтобы не отправлять
// заведомо отклоняемое. Значения ячеек датасета интерфейс не получает и не показывает.

import type {
  ExternalDatasetColumnRead,
  ExternalDatasetFindingRead,
  ExternalDatasetVersionRead,
  FeatureMappingColumn,
  FeatureMappingCreate,
  FeatureMappingRead,
  FeatureMappingSplit,
} from '../api/types';
import { lazyRecord, t, tIn } from '../i18n/core';

export type Role = FeatureMappingColumn['role'];
export type FeatureType = NonNullable<FeatureMappingColumn['feature_type']>;
export type Transform = NonNullable<FeatureMappingColumn['transform']>;
export type TargetKind = FeatureMappingCreate['target']['kind'];

export const FEATURE_SCHEMA_VERSION = 'ext-fs-1';
export const MAX_FEATURES = 32;
export const MAX_MISSING_RATIO = 0.5;
export const REQUIRED_MAPPING_APPROVALS = 2;

/** В API роль называется `ignore`; в интерфейсе — «ignored» (не используется). */
export const ROLE_LABEL: Record<Role, string> = lazyRecord<Role>({
  feature: () => t('ml.roleFeature'),
  target: () => t('ml.roleTarget'),
  identifier: () => t('ml.roleIdentifier'),
  group: () => t('ml.roleGroup'),
  time: () => t('ml.roleTime'),
  ignore: () => t('ml.roleIgnore'),
});

export const STATUS_LABEL: Record<FeatureMappingRead['status'], string> = lazyRecord<FeatureMappingRead['status']>({
  draft: () => t('ml.msDraft'),
  submitted: () => t('ml.msSubmitted'),
  approved: () => t('ml.msApproved'),
  rejected: () => t('ml.msRejected'),
  superseded: () => t('ml.msSuperseded'),
  revoked: () => t('ml.msRevoked'),
});

type Column = Pick<ExternalDatasetColumnRead, 'normalized_name' | 'source_name' | 'inferred_type' | 'missing_ratio' | 'distinct_count_lower_bound' | 'distinct_count_capped' | 'out_of_range_count' | 'sensitivity' | 'ordinal_no'>;
type Finding = Pick<ExternalDatasetFindingRead, 'column_name' | 'code' | 'finding_type' | 'status'>;
type Version = Pick<ExternalDatasetVersionRead, 'columns' | 'findings' | 'target_column' | 'row_count'>;

/** Технические поля и переводы (*_ru) по умолчанию не используются. */
const IGNORE_NAME = [
  /_ru$/i,
  /^(row|line|record)_?(no|num|number|index|id)$/i,
  /^(index|idx|row)$/i,
  /(^|_)(created|updated|modified|loaded|ingested|imported|exported|generated|extracted)_(at|on|by|ts|time|date)$/i,
  /^(source|src)_(file|row|line|sheet|system|path)$/i,
  /(^|_)(checksum|hash|sha256|md5)$/i,
  /^(batch|load|import|etl|ingest)_(id|no|ts|run|time)$/i,
  /^(schema|dataset|file)_(version|name)$/i,
];
const GROUP_NAME = /(^|_)group(_id|_key)?$/i;

/** Каноническое имя для сравнения: camelCase → snake_case, регистр и разделители (-, пробел, .) → `_`. */
export function canonicalColumnName(name: string): string {
  return name.trim().replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
}

/**
 * Технические параметры прогона (issue #40): никогда не предлагаются признаком.
 * Подтверждённые имена: `random_seed` (датасет №2 — backend/tests/test_ml_prepare.py, утверждённый mapping: ignore),
 * `rng_seed` (#40), `master_seed` и `seeds` (OpenAPI RunCreate), `seed`.
 */
const SEED_NAME = /(^|_)((random|rng|master)_?)?seeds?$/;

/**
 * Подтверждённые post-simulation исходы датасета №2 (issue #40): считаются той же симуляцией, что и target
 * `impact_score`, поэтому как признак дают target leakage. Закрытый список точных имён — без эвристик по
 * отдельным словам (ложные срабатывания по токенам — отдельная issue #39). Пользователь может явно вернуть роль feature.
 */
export const POST_SIMULATION_OUTCOMES: ReadonlySet<string> = new Set([
  'affected_component_count',
  'failed_component_count',
  'degraded_component_count',
  'affected_service_count',
  'cascade_end_step',
  'max_service_recovery_minutes',
  'mean_service_availability',
  'recovery_capped_flag',
]);

const columnNames = (column: Pick<Column, 'normalized_name' | 'source_name'>) =>
  [canonicalColumnName(column.normalized_name), canonicalColumnName(column.source_name)];

/** Колонка — seed прогона (любой регистр и разделители). */
export function isSeedColumn(column: Pick<Column, 'normalized_name' | 'source_name'>): boolean {
  return columnNames(column).some((n) => SEED_NAME.test(n));
}

/** Колонка — подтверждённый post-simulation исход (любой регистр и разделители). */
export function isPostSimulationOutcome(column: Pick<Column, 'normalized_name' | 'source_name'>): boolean {
  return columnNames(column).some((n) => POST_SIMULATION_OUTCOMES.has(n));
}

/** Русские эталоны подсказок предложения (для сверки в тестах); в интерфейсе подсказка берётся через t(). */
export const SEED_REASON = tIn('ru', 'ml.seedReason');
export const OUTCOME_REASON = tIn('ru', 'ml.outcomeReason');
const IDENTIFIER_NAME = /(^|_)(id|uuid)$/i;
const UNUSABLE_QUALITY = new Set(['quality.missing_all', 'quality.constant_column', 'quality.mixed_types']);
const PRIVACY_TYPES = new Set(['secret', 'personal_data', 'target_leakage']);

export type ColumnClass = 'secret' | 'restricted' | 'personal' | 'leakage' | 'none';

/** Оценка класса колонки по находкам (как ml_column_training_class; окончательно решает Backend). */
export function columnClass(column: Column, findings: Finding[]): ColumnClass {
  let rank = 0;
  for (const f of findings) {
    if (f.status === 'false_positive' || !PRIVACY_TYPES.has(f.finding_type)) continue;
    if (f.column_name !== column.source_name && f.column_name !== column.normalized_name) continue;
    if (f.finding_type === 'secret') rank = Math.max(rank, 4);
    else if (f.code === 'pii.payment_card') rank = Math.max(rank, 3);
    else if (f.finding_type === 'personal_data') rank = Math.max(rank, 2);
    else rank = Math.max(rank, 1);
  }
  return (['none', 'leakage', 'personal', 'restricted', 'secret'] as const)[rank];
}

export const ALLOWED_ROLES: Record<ColumnClass, Role[]> = {
  secret: ['ignore'],
  restricted: ['ignore', 'identifier', 'group'],
  personal: ['ignore', 'identifier', 'group'],
  leakage: ['ignore', 'identifier', 'group'],
  none: ['feature', 'target', 'identifier', 'group', 'time', 'ignore'],
};

const qualityCodes = (column: Column, findings: Finding[]) =>
  new Set(findings.filter((f) => f.code && (f.column_name === column.source_name || f.column_name === column.normalized_name)).map((f) => f.code as string));

export function defaultTransform(type: FeatureType, column?: Pick<Column, 'out_of_range_count'>): Transform | null {
  if (type === 'numeric') return { kind: 'numeric', missing: 'median', scale: 'zscore', outliers: column && column.out_of_range_count > 0 ? 'clip' : 'none' };
  if (type === 'categorical') return { kind: 'categorical', missing: 'category', max_categories: 20, min_frequency: 5 };
  if (type === 'boolean') return { kind: 'boolean', missing: 'category' };
  return null;
}

export function featureTypeFor(inferred: Column['inferred_type']): FeatureType | null {
  if (inferred === 'integer' || inferred === 'number') return 'numeric';
  if (inferred === 'boolean') return 'boolean';
  if (inferred === 'string') return 'categorical';
  return null;
}

export function targetKindFor(column: Column | undefined): TargetKind {
  if (!column) return 'continuous';
  const binary = !column.distinct_count_capped && column.distinct_count_lower_bound === 2;
  if (binary && ['integer', 'boolean', 'string'].includes(column.inferred_type)) return 'binary';
  return 'continuous';
}

export interface Suggestion {
  role: Role;
  reason: string;
}

const isTargetColumn = (column: Pick<Column, 'normalized_name' | 'source_name'>, target: string | null | undefined) =>
  !!target && (column.normalized_name === target || column.source_name === target);

/**
 * Предлагаемая роль одной колонки без учёта лимита признаков (пользователь может изменить; Backend проверит).
 * Лимит MAX_FEATURES применяет suggestMapping — после того, как опасные колонки уже исключены.
 */
export function suggestRole(column: Column, version: Version, taken: { group: boolean; time: boolean }): Suggestion {
  const name = column.normalized_name;
  const cls = columnClass(column, version.findings);
  const quality = qualityCodes(column, version.findings);
  if (isTargetColumn(column, version.target_column)) {
    return { role: 'target', reason: t('ml.reasonTarget') };
  }
  if (cls === 'secret') return { role: 'ignore', reason: t('ml.reasonSecret') };
  if (isSeedColumn(column)) return { role: 'ignore', reason: t('ml.seedReason') };
  if (isPostSimulationOutcome(column)) return { role: 'ignore', reason: t('ml.outcomeReason') };
  if (GROUP_NAME.test(name) && !taken.group) return { role: 'group', reason: t('ml.reasonGroup') };
  if (IDENTIFIER_NAME.test(name)) return { role: 'identifier', reason: t('ml.reasonIdentifier') };
  if (IGNORE_NAME.some((re) => re.test(name))) return { role: 'ignore', reason: name.toLowerCase().endsWith('_ru') ? t('ml.reasonTranslation') : t('ml.reasonTechnical') };
  if (cls !== 'none') return { role: 'ignore', reason: cls === 'leakage' ? t('ml.reasonLeakage') : t('ml.reasonPersonal') };
  if ([...quality].some((c) => UNUSABLE_QUALITY.has(c))) return { role: 'ignore', reason: t('ml.reasonQuality') };
  if (column.missing_ratio > MAX_MISSING_RATIO) return { role: 'ignore', reason: t('ml.reasonMissing', { pct: MAX_MISSING_RATIO * 100 }) };
  if ((column.inferred_type === 'date' || column.inferred_type === 'datetime') && !taken.time) return { role: 'time', reason: t('ml.reasonDateTime') };
  const type = featureTypeFor(column.inferred_type);
  if (!type) return { role: 'ignore', reason: t('ml.reasonTypeUnsupported') };
  if (type === 'categorical' && (column.distinct_count_capped || column.distinct_count_lower_bound > 100)) {
    return { role: 'ignore', reason: t('ml.reasonManyDistinct') };
  }
  return { role: 'feature', reason: t('ml.reasonFeature') };
}

export interface DraftColumn extends FeatureMappingColumn {
  /** Подсказка предложения (только интерфейс, в API не отправляется). */
  reason?: string;
}

export interface MappingDraft {
  feature_schema_version: string;
  target: FeatureMappingCreate['target'];
  split: FeatureMappingSplit;
  columns: DraftColumn[];
  based_on_mapping_id?: string | null;
  /** Предупреждения предложения (только интерфейс, в API не отправляются). */
  notices?: string[];
}

export const limitReason = () => t('ml.limitReason', { max: MAX_FEATURES });

/**
 * Начальный черновик по профилю версии: target из профиля, group/identifier по именам; *_ru, технические поля,
 * seed и подтверждённые post-simulation исходы — ignored.
 * Порядок (issue #40): сначала каждая колонка классифицируется (target, секреты, seed, исходы, качество, тип —
 * всё исключается до лимита), затем лимит MAX_FEATURES применяется только к оставшимся кандидатам, по порядку
 * колонок (ordinal_no, затем имя) — детерминированно и с явным предупреждением.
 */
export function suggestMapping(version: Version): MappingDraft {
  const ordered = [...version.columns].sort((a, b) => a.ordinal_no - b.ordinal_no || (a.normalized_name < b.normalized_name ? -1 : a.normalized_name > b.normalized_name ? 1 : 0));
  const taken = { group: false, time: false };
  // 1. filter: роль каждой колонки без лимита
  const suggestions = ordered.map((column) => {
    const s = suggestRole(column, version, taken);
    if (s.role === 'group') taken.group = true;
    if (s.role === 'time') taken.time = true;
    return s;
  });
  // 2. limit: только кандидаты в признаки, оставшиеся после фильтра
  const candidates = suggestions.filter((s) => s.role === 'feature').length;
  let features = 0;
  const columns: DraftColumn[] = ordered.map((column, i) => {
    let s = suggestions[i];
    if (s.role === 'feature') {
      features += 1;
      if (features > MAX_FEATURES) s = { role: 'ignore', reason: limitReason() };
    }
    const featureType = s.role === 'feature' ? featureTypeFor(column.inferred_type) : s.role === 'time' ? 'datetime' : null;
    return {
      column: column.normalized_name,
      role: s.role,
      feature_type: featureType,
      transform: s.role === 'feature' && featureType ? defaultTransform(featureType, column) : null,
      reason: s.reason,
    };
  });
  const notices: string[] = [];
  if (candidates > MAX_FEATURES) {
    notices.push(t('ml.noticeLimit', { count: candidates, max: MAX_FEATURES, extra: candidates - MAX_FEATURES }));
  }
  const groupColumn = columns.find((c) => c.role === 'group');
  if (groupColumn) {
    notices.push(t('ml.noticeGroup', { col: groupColumn.column }));
  }
  const targetColumn = ordered.find((c) => c.normalized_name === version.target_column || c.source_name === version.target_column);
  const kind = targetKindFor(targetColumn);
  const hasGroup = columns.some((c) => c.role === 'group');
  return {
    feature_schema_version: FEATURE_SCHEMA_VERSION,
    target: {
      column: targetColumn?.normalized_name ?? version.target_column ?? '',
      kind,
      positive_label: kind === 'binary' ? (targetColumn?.inferred_type === 'boolean' ? 'true' : '1') : null,
    },
    split: {
      strategy: hasGroup ? 'group' : 'random_stratified',
      fractions_percent: { train: 70, validation: 15, test: 15 },
      embargo_seconds: 0,
      min_rows: { train: 30, validation: 10, test: 10 },
      min_positive: kind === 'binary' ? { train: 5, validation: 2, test: 2 } : null,
      dedup: 'none',
      justification: null,
    },
    columns,
    notices,
  };
}

/** Черновик из сохранённого mapping (редактирование draft или новая версия на его основе). */
export function draftFromMapping(m: Pick<FeatureMappingRead, 'mapping_document' | 'id'>, asNewVersion: boolean): MappingDraft {
  const doc = m.mapping_document as unknown as Omit<MappingDraft, 'based_on_mapping_id'>;
  return {
    feature_schema_version: doc.feature_schema_version,
    target: { ...doc.target },
    split: { ...doc.split },
    columns: doc.columns.map((c) => ({ column: c.column, role: c.role, feature_type: c.feature_type ?? null, transform: c.transform ?? null })),
    based_on_mapping_id: asNewVersion ? m.id : undefined,
  };
}

/** Изменить роль колонки: тип и transform приводятся к допустимым для роли. */
export function setRole(draft: MappingDraft, name: string, role: Role, columns: Column[]): MappingDraft {
  const profile = columns.find((c) => c.normalized_name === name);
  const next = draft.columns.map((c): DraftColumn => {
    if (c.column !== name) return role === 'target' && c.role === 'target' ? { ...c, role: 'ignore' as Role, feature_type: null, transform: null } : c;
    if (role === 'feature') {
      const t = (profile && featureTypeFor(profile.inferred_type)) ?? 'categorical';
      return { ...c, role, feature_type: t, transform: defaultTransform(t, profile), reason: undefined };
    }
    return { ...c, role, feature_type: role === 'time' ? ('datetime' as FeatureType) : null, transform: null, reason: undefined };
  });
  let target = draft.target;
  if (role === 'target') {
    const kind = targetKindFor(profile);
    target = { column: name, kind, positive_label: kind === 'binary' ? (profile?.inferred_type === 'boolean' ? 'true' : '1') : null };
  }
  return { ...draft, columns: next, target, split: withKindDefaults(draft.split, target.kind) };
}

export function setFeatureType(draft: MappingDraft, name: string, type: FeatureType, columns: Column[]): MappingDraft {
  const profile = columns.find((c) => c.normalized_name === name);
  return { ...draft, columns: draft.columns.map((c) => (c.column === name ? { ...c, feature_type: type, transform: defaultTransform(type, profile) } : c)) };
}

export function setTransform(draft: MappingDraft, name: string, transform: Transform): MappingDraft {
  return { ...draft, columns: draft.columns.map((c) => (c.column === name ? { ...c, transform } : c)) };
}

export function withKindDefaults(split: FeatureMappingSplit, kind: TargetKind): FeatureMappingSplit {
  if (kind === 'binary') return { ...split, min_positive: split.min_positive ?? { train: 5, validation: 2, test: 2 } };
  return { ...split, min_positive: null };
}

/** Тело запроса: без полей интерфейса (reason). */
export function toPayload(draft: MappingDraft): FeatureMappingCreate {
  const body: FeatureMappingCreate = {
    feature_schema_version: draft.feature_schema_version,
    target: { column: draft.target.column, kind: draft.target.kind, positive_label: draft.target.kind === 'binary' ? draft.target.positive_label : null },
    split: { ...draft.split, justification: draft.split.strategy === 'random_stratified' ? (draft.split.justification?.trim() || null) : null },
    columns: draft.columns.map(({ column, role, feature_type, transform }) => ({ column, role, feature_type: feature_type ?? null, transform: transform ?? null })),
  };
  if (draft.based_on_mapping_id) body.based_on_mapping_id = draft.based_on_mapping_id;
  return body;
}

export interface DraftIssue {
  column?: string;
  message: string;
}

/** Быстрые проверки до отправки (Backend повторит все и добавит политику чувствительности по находкам). */
export function checkDraft(draft: MappingDraft, version: Version): DraftIssue[] {
  const issues: DraftIssue[] = [];
  const roles = draft.columns.map((c) => c.role);
  const count = (r: Role) => roles.filter((x) => x === r).length;
  if (count('target') !== 1) issues.push({ message: t('ml.issOneTarget') });
  const features = count('feature');
  if (features < 1 || features > MAX_FEATURES) issues.push({ message: t('ml.issFeatureCount', { max: MAX_FEATURES, n: features }) });
  if (count('group') > 1) issues.push({ message: t('ml.issOneGroup') });
  if (count('time') > 1) issues.push({ message: t('ml.issOneTime') });
  if (version.target_column && draft.target.column !== version.target_column && !version.columns.some((c) => c.source_name === version.target_column && c.normalized_name === draft.target.column)) {
    issues.push({ message: t('ml.issTargetMatch', { col: version.target_column }) });
  }
  if (!version.target_column) issues.push({ message: t('ml.issNoTargetProfiled') });
  for (const c of draft.columns) {
    const profile = version.columns.find((p) => p.normalized_name === c.column);
    if (!profile) {
      issues.push({ column: c.column, message: t('ml.issNotInProfile') });
      continue;
    }
    const cls = columnClass(profile, version.findings);
    if (!ALLOWED_ROLES[cls].includes(c.role) || (c.role === 'target' && cls !== 'none')) {
      issues.push({ column: c.column, message: t('ml.issClassRole', { cls, role: c.role }) });
    }
    if ((c.role === 'feature' || c.role === 'target') && profile.missing_ratio > MAX_MISSING_RATIO) {
      issues.push({ column: c.column, message: t('ml.issMissingRatio', { pct: Math.round(profile.missing_ratio * 100), max: MAX_MISSING_RATIO * 100 }) });
    }
  }
  const f = draft.split.fractions_percent;
  if (f.train + f.validation + f.test !== 100 || Math.min(f.train, f.validation, f.test) < 5) issues.push({ message: t('ml.issFractions') });
  const s = draft.split.strategy;
  if ((s === 'group' || s === 'group_time') && count('group') !== 1) issues.push({ message: t('ml.issNeedGroup') });
  if ((s === 'time' || s === 'group_time') && count('time') !== 1) issues.push({ message: t('ml.issNeedTime') });
  if (s === 'random_stratified' && (draft.split.justification?.trim().length ?? 0) < 20) issues.push({ message: t('ml.issJustification') });
  return issues;
}

/** Подписи кодов политики и нарушений mapping (коды без значений данных). */
export const CODE_LABEL: Record<string, string> = lazyRecord({
  'policy.version_not_found': () => t('ml.cVersionNotFound'),
  'policy.validation_incomplete': () => t('ml.cValidationIncomplete'),
  'policy.asset_checksum_mismatch': () => t('ml.cAssetChecksumMismatch'),
  'policy.version_not_approved': () => t('ml.cVersionNotApproved'),
  'policy.approval_insufficient': () => t('ml.cApprovalInsufficient'),
  'policy.review_checksum_mismatch': () => t('ml.cReviewChecksumMismatch'),
  'policy.review_rejected_or_revoked': () => t('ml.cReviewRejectedOrRevoked'),
  'policy.provenance_missing': () => t('ml.cProvenanceMissing'),
  'policy.purpose_not_permitted': () => t('ml.cPurposeNotPermitted'),
  'policy.retention_missing': () => t('ml.cRetentionMissing'),
  'policy.retention_expired': () => t('ml.cRetentionExpired'),
  'policy.finding_unresolved': () => t('ml.cFindingUnresolved'),
  'policy.finding_not_acceptable': () => t('ml.cFindingNotAcceptable'),
  'policy.personal_data_undeclared': () => t('ml.cPersonalUndeclared'),
  'policy.target_not_profiled': () => t('ml.cTargetNotProfiled'),
  'mapping.column_unknown': () => t('ml.cColumnUnknown'),
  'mapping.column_duplicate': () => t('ml.cColumnDuplicate'),
  'mapping.column_missing': () => t('ml.cColumnMissing'),
  'mapping.target_count': () => t('ml.cTargetCount'),
  'mapping.feature_count': () => t('ml.cFeatureCount', { max: MAX_FEATURES }),
  'mapping.group_count': () => t('ml.cGroupCount'),
  'mapping.time_count': () => t('ml.cTimeCount'),
  'mapping.target_mismatch': () => t('ml.cTargetMismatch'),
  'mapping.sensitive_column_role': () => t('ml.cSensitiveRole'),
  'mapping.type_incompatible': () => t('ml.cTypeIncompatible'),
  'mapping.feature_type_required': () => t('ml.cFeatureTypeRequired'),
  'mapping.feature_type_not_allowed': () => t('ml.cFeatureTypeNotAllowed'),
  'mapping.transform_required': () => t('ml.cTransformRequired'),
  'mapping.transform_mismatch': () => t('ml.cTransformMismatch'),
  'mapping.transform_not_allowed': () => t('ml.cTransformNotAllowed'),
  'mapping.quality_column_unusable': () => t('ml.cQualityUnusable'),
  'mapping.outlier_strategy_required': () => t('ml.cOutlierRequired'),
  'mapping.missing_ratio_excessive': () => t('ml.cMissingExcessive', { pct: MAX_MISSING_RATIO * 100 }),
  'mapping.target_not_binary': () => t('ml.cTargetNotBinary'),
  'mapping.target_not_continuous': () => t('ml.cTargetNotContinuous'),
  'mapping.target_type_incompatible': () => t('ml.cTargetTypeIncompatible'),
  'mapping.split_fractions': () => t('ml.cSplitFractions'),
  'mapping.split_columns_missing': () => t('ml.cSplitColumnsMissing'),
  'mapping.split_embargo_invalid': () => t('ml.cSplitEmbargoInvalid'),
  'mapping.split_strategy_not_allowed': () => t('ml.cSplitStrategyNotAllowed'),
  'mapping.split_justification_required': () => t('ml.cSplitJustificationRequired'),
  'mapping.split_justification_not_allowed': () => t('ml.cSplitJustificationNotAllowed'),
  'mapping.split_min_positive_required': () => t('ml.cSplitMinPositiveRequired'),
  'mapping.split_min_positive_not_allowed': () => t('ml.cSplitMinPositiveNotAllowed'),
  'mapping.dedup_required': () => t('ml.cDedupRequired'),
});

export const codeLabel = (code: string) => CODE_LABEL[code] ?? code;

/** Номер колонки из JSON pointer нарушения: /columns/3/role → 3. */
export function violationIndex(pointer: string): number | null {
  const m = /^\/columns\/(\d+)(\/|$)/.exec(pointer);
  return m ? Number(m[1]) : null;
}

/** Пояснение к ответу Backend по коду (403/409/412/428). */
export function mappingErrorHint(status: number, code: string | null | undefined): string | null {
  switch (code) {
    case 'ml.external_mapping.self_review': return t('ml.mhSelfReview');
    case 'ml.external_mapping.creator_review': return t('ml.mhCreatorReview');
    case 'ml.external_mapping.duplicate_decision': return t('ml.mhDuplicateDecision');
    case 'ml.external_mapping.not_author': return t('ml.mhNotAuthor');
    case 'ml.external_mapping.invalid_state': return t('ml.mhInvalidState');
    case 'ml.external_mapping.submission_pending': return t('ml.mhSubmissionPending');
    case 'ml.external_mapping.checksum_mismatch': return t('ml.mhChecksumMismatch');
    case 'ml.external_mapping.policy_snapshot_mismatch': return t('ml.mhSnapshotMismatch');
    case 'ml.external_training.not_eligible': return t('ml.mhNotEligible');
    case 'resource.precondition_failed': return t('ml.mhPreconditionFailed');
    case 'resource.precondition_required': return t('ml.mhPreconditionRequired');
    default: return status === 403 ? t('ml.mhForbidden') : null;
  }
}

export interface DecisionGate {
  allowed: boolean;
  reasons: string[];
}

/** Можно ли голосовать (подсказка UI; Backend дополнительно проверяет создателя версии). */
export function mappingDecisionGate(m: Pick<FeatureMappingRead, 'status' | 'created_by' | 'submitted_by' | 'decisions'>, userId: string | undefined, canApprove: boolean): DecisionGate {
  const r: string[] = [];
  if (!canApprove) r.push(t('ml.mdNoApproveRight'));
  if (m.status !== 'submitted') r.push(t('ml.mdOnlySubmitted'));
  if (userId && (m.created_by === userId || m.submitted_by === userId)) r.push(t('ml.mdAuthorNoVote'));
  if (userId && m.decisions.some((d) => d.voter_id === userId)) r.push(t('ml.mdAlreadyVoted'));
  return { allowed: r.length === 0, reasons: r };
}

export function roleCounts(columns: Pick<FeatureMappingColumn, 'role'>[]): Record<Role, number> {
  const out: Record<Role, number> = { feature: 0, target: 0, identifier: 0, group: 0, time: 0, ignore: 0 };
  for (const c of columns) out[c.role] += 1;
  return out;
}
