// Подписи для значений, которые API передаёт кодами (роли, уровни риска, статусы), на языке интерфейса.
// Неизвестное значение возвращается как есть — без догадок.

import type { RoleName } from '../api/types';
import { lazyRecord, locale, t } from '../i18n/core';

export const ROLE_LABEL: Record<RoleName, string> = lazyRecord<RoleName>({
  Admin: () => t('common.roleAdmin'),
  Modeler: () => t('common.roleModeler'),
  Analyst: () => t('common.roleAnalyst'),
  Viewer: () => t('common.roleViewer'),
});

export const BAND_LABEL: Record<string, string> = lazyRecord<string>({
  critical: () => t('common.stCritical'),
  high: () => t('common.stHigh'),
  medium: () => t('common.stMedium'),
  low: () => t('common.stLow'),
});

export const RUN_STATUS_LABEL: Record<string, string> = lazyRecord<string>({
  queued: () => t('common.stQueued'),
  running: () => t('common.stRunning'),
  cancel_requested: () => t('common.stCancelRequested'),
  completed: () => t('common.stCompleted'),
  failed: () => t('common.stFailed'),
  cancelled: () => t('common.stCancelled'),
});

/** Состояния активов в результате моделирования. */
export const COMPONENT_STATE_LABEL: Record<string, string> = lazyRecord<string>({
  failed: () => t('common.lblFailedState'),
  recovered: () => t('common.stRecovered'),
  recovering: () => t('common.stRecovering'),
  degraded: () => t('common.stDegraded'),
});

/** Окружение сервера (VersionResponse.environment). */
export const ENVIRONMENT_LABEL: Record<string, string> = lazyRecord<string>({
  test: () => t('common.envTest'),
  local: () => t('common.envLocal'),
  development: () => t('common.envDevelopment'),
  staging: () => t('common.envStaging'),
  production: () => t('common.envProduction'),
});

export const MODEL_STATUS_LABEL: Record<string, string> = lazyRecord<string>({
  draft: () => t('common.stDraft'),
  validating: () => t('common.lblValidating'),
  published: () => t('common.lblPublishedFem'),
  archived: () => t('common.stArchived'),
});

export const RISK_STATUS_LABEL: Record<string, string> = lazyRecord<string>({
  identified: () => t('common.stIdentified'),
  assessed: () => t('common.stAssessed'),
  treatment_planned: () => t('common.stTreatmentPlanned'),
  accepted: () => t('common.lblAcceptedMasc'),
  closed: () => t('common.stClosed'),
});

/** Категории риска — только значения из OpenAPI (RiskCreate/RiskUpdate.category и фильтр GET /risks). */
export const RISK_CATEGORY_LABEL: Record<string, string> = lazyRecord<string>({
  cyber: () => t('common.catCyber'),
  availability: () => t('common.catAvailability'),
  confidentiality: () => t('common.catConfidentiality'),
  integrity: () => t('common.catIntegrity'),
  third_party: () => t('common.catThirdParty'),
  compliance: () => t('common.catCompliance'),
  operational: () => t('common.catOperational'),
});

/** Тип ответа на риск (ActionCreate.action_type). */
export const ACTION_TYPE_LABEL: Record<string, string> = lazyRecord<string>({
  mitigate: () => t('common.actMitigate'),
  transfer: () => t('common.actTransfer'),
  accept: () => t('common.actAccept'),
  avoid: () => t('common.actAvoid'),
});

/** Статус меры реагирования (ActionUpdate.status). */
export const ACTION_STATUS_LABEL: Record<string, string> = lazyRecord<string>({
  planned: () => t('common.stPlanned'),
  in_progress: () => t('common.stRunning'),
  completed: () => t('common.lblCompletedFem'),
  cancelled: () => t('common.lblCancelledFem'),
});

/** Критичность актива (ComponentRead.criticality) — те же уровни, что у риска. */
export const CRITICALITY_LABEL: Record<string, string> = BAND_LABEL;

/** Вид связи между активами (DependencyRead.dependency_type). */
export const DEPENDENCY_TYPE_LABEL: Record<string, string> = lazyRecord<string>({
  hard: () => t('common.depHard'),
  soft: () => t('common.depSoft'),
  data: () => t('common.depData'),
  control: () => t('common.depControl'),
  capacity: () => t('common.depCapacity'),
});

export function label(map: Record<string, string>, value: string | null | undefined): string {
  if (!value) return '—';
  return map[value] ?? value;
}

export function roleLabel(role: RoleName): string {
  return ROLE_LABEL[role] ?? role;
}

/** Подпись с заглавной буквы — для бейджей и заголовков («Высокий», «Выявлен»). */
export function labelCap(map: Record<string, string>, value: string | null | undefined): string {
  const text = label(map, value);
  return text.charAt(0).toLocaleUpperCase(locale()) + text.slice(1);
}

/** Возможности ML-сервиса (ml-capabilities): ключ API остаётся в подсказке. */
export const ML_CAPABILITY_LABEL: Record<string, string> = lazyRecord<string>({
  synthetic_only: () => t('common.mlSyntheticOnly'),
  local_execution: () => t('common.mlLocalExec'),
});

/** Подпись возможности; неизвестный ключ возвращается как есть. */
export const capabilityLabel = (key: string): string => ML_CAPABILITY_LABEL[key] ?? key;
