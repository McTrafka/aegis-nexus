// 0.20.0 (issue #83): одобрение версии внешнего набора для цели infrastructure_model.
// Независимо от ML-рассмотрения (V14.5): ML-одобрение не разрешает импорт инфраструктуры.
// Окончательное решение принимает Backend (триггеры БД: схема CSV, provenance с
// cyber_risk_modelling, находки, организация, два разных одобряющих — не загрузчик, не создатель
// и не отправитель). Здесь — только подписи этапов и подсказки UI.

import type { ComponentProvenanceRead, InfrastructureApprovalRead } from '../api/types';

export type InfraStage = 'not_submitted' | 'awaiting_first' | 'awaiting_second' | 'approved' | 'inactive' | 'rejected' | 'revoked';

export const INFRA_STAGE_LABEL: Record<InfraStage, string> = {
  not_submitted: 'Не отправлена на одобрение',
  awaiting_first: 'Ожидает первого решения',
  awaiting_second: 'Одно одобрение — ожидает второго независимого решения',
  approved: 'Одобрена двумя рецензентами — импорт разрешён',
  inactive: 'Одобрена, но не действует: изменились профиль, файл или появились блокеры',
  rejected: 'Отклонена',
  revoked: 'Одобрение отозвано — новые импорты запрещены',
};

export const INFRA_REQUIRED_APPROVALS = 2;

export interface InfraSummary {
  stage: InfraStage;
  approvals: number;
  /** Пользователь уже голосовал по текущей заявке или сам её отправил. */
  userVoted: boolean;
  userSubmitted: boolean;
}

export function summarizeInfrastructure(state: InfrastructureApprovalRead | null | undefined, userId?: string | null): InfraSummary {
  const review = state?.review ?? null;
  const decisions = state?.decisions ?? [];
  const approvals = new Set(decisions.filter((d) => d.decision === 'approved').map((d) => d.decided_by)).size;
  let stage: InfraStage;
  if (!review) stage = 'not_submitted';
  else if (review.status === 'pending') stage = approvals === 0 ? 'awaiting_first' : 'awaiting_second';
  else if (review.status === 'approved') stage = state?.active ? 'approved' : 'inactive';
  else stage = review.status;
  return {
    stage,
    approvals,
    userVoted: !!userId && decisions.some((d) => d.decided_by === userId),
    userSubmitted: !!userId && review?.submitted_by === userId,
  };
}

/** Пояснение к коду ошибки Backend; null — показать только стандартную панель. */
export function infrastructureErrorHint(status: number, code: string | undefined): string | null {
  switch (code) {
    case 'infrastructure_dataset.schema_invalid':
      return 'Файл не соответствует схеме infrastructure-records-1.0 или не проходит проверку импорта. Значения из файла в ответе не показываются.';
    case 'infrastructure_dataset.not_approved':
      return 'Нет действующего одобрения именно для infrastructure_model. ML-одобрение не считается; после отзыва нужен новый цикл одобрения.';
    case 'infrastructure_dataset.policy_violation':
      return 'Политика одобрения не выполнена: нужны provenance с целью cyber_risk_modelling, решённые находки и рецензент — не загрузчик, не создатель и не отправитель.';
    case 'infrastructure_dataset.submit_forbidden':
      return 'Отправить версию может только её создатель.';
    case 'infrastructure_dataset.duplicate':
      return 'Открытая заявка уже есть, или вы уже голосовали.';
    case 'infrastructure_dataset.no_pending_review':
      return 'Нет заявки, ожидающей решения.';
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
      label: fromDataset ? 'Внешний набор данных, одобренный для модели инфраструктуры' : SOURCE_TYPE[p.source_type] ?? p.source_type,
      fromDataset,
      sha256: sha,
      shortSha: sha ? `${sha.slice(0, 8)}…${sha.slice(-4)}` : null,
      datasetVersionId: p.source_dataset_version_id ?? null,
      observedAt: p.observed_at,
      verified: VERIFICATION[p.verification_status] ?? p.verification_status,
    };
  });
}
