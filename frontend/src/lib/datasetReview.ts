// V14.5: жизненный цикл рассмотрения версии внешнего датасета.
// Окончательное решение принимает Backend: триггеры БД повторяют все проверки (создатель,
// self-review, checksum, provenance, блокеры, уникальность голоса). Здесь — только подсказка UI,
// чтобы не предлагать действие, которое заведомо будет отклонено, и объяснить почему.

import type {
  ExternalDatasetAssetStatus,
  ExternalDatasetReviewDecisionRead,
  ExternalDatasetReviewHistoryRead,
  ExternalDatasetVersionRead,
} from '../api/types';

export type ReviewStage =
  | 'not_submitted'
  | 'awaiting_first'
  | 'awaiting_second'
  | 'approved'
  | 'rejected'
  | 'superseded';

export const STAGE_LABEL: Record<ReviewStage, string> = {
  not_submitted: 'Не отправлена на рассмотрение',
  awaiting_first: 'Ожидает первого решения',
  awaiting_second: 'Одобрена одним рецензентом — ожидает второго независимого решения',
  approved: 'Утверждена двумя рецензентами',
  rejected: 'Отклонена',
  superseded: 'Заявка заменена',
};

export const REQUIRED_APPROVALS = 2;

type Decision = ExternalDatasetReviewDecisionRead;
type Version = Pick<ExternalDatasetVersionRead, 'status' | 'profile_checksum' | 'policy'>;

export interface ReviewSummary {
  stage: ReviewStage;
  /** Голоса approve за текущий checksum заявки, по одному на рецензента, в порядке времени. */
  approvals: Decision[];
  firstApprover: Decision | null;
  secondApprover: Decision | null;
  rejection: Decision | null;
}

export function summarizeReview(history: ExternalDatasetReviewHistoryRead | null | undefined): ReviewSummary {
  const sub = history?.submission ?? null;
  const decisions = [...(history?.decisions ?? [])].sort((a, b) => a.decided_at.localeCompare(b.decided_at));
  const seen = new Set<string>();
  const approvals = sub
    ? decisions.filter((d) => {
        if (d.decision !== 'approved' || d.profile_checksum !== sub.profile_checksum || seen.has(d.decided_by)) return false;
        seen.add(d.decided_by);
        return true;
      })
    : [];
  const rejection = decisions.find((d) => d.decision === 'rejected') ?? null;
  let stage: ReviewStage;
  if (!sub) stage = 'not_submitted';
  else if (sub.status === 'approved') stage = 'approved';
  else if (sub.status === 'rejected') stage = 'rejected';
  else if (sub.status === 'superseded') stage = 'superseded';
  else stage = approvals.length === 0 ? 'awaiting_first' : 'awaiting_second';
  return { stage, approvals, firstApprover: approvals[0] ?? null, secondApprover: approvals[1] ?? null, rejection };
}

export interface Gate {
  allowed: boolean;
  /** Почему действие недоступно — показывается пользователю рядом с кнопкой. */
  reasons: string[];
}

const gate = (reasons: string[]): Gate => ({ allowed: reasons.length === 0, reasons });

export function submitGate(input: { version: Version; history: ExternalDatasetReviewHistoryRead | null | undefined; canSubmit: boolean }): Gate {
  const { version, history, canSubmit } = input;
  const r: string[] = [];
  if (!canSubmit) r.push('У вашей роли нет права на отправку (ml_external_dataset:validate).');
  if (history?.submission) r.push('Версия уже отправлена на рассмотрение.');
  else if (version.status !== 'profiled' && version.status !== 'review_required') r.push(`Статус версии «${version.status}» не допускает отправку.`);
  if (!version.profile_checksum) r.push('Нет контрольной суммы профиля.');
  if (!history?.submission && version.policy.blockers.length > 0) r.push(`Сначала устраните блокеры политики: ${version.policy.blockers.length}.`);
  return gate(r);
}

export interface DecisionGates {
  approve: Gate;
  reject: Gate;
  /** Пользователь — отправитель заявки: голосовать за свою версию нельзя. */
  selfReview: boolean;
  alreadyVoted: Decision | null;
}

export function decisionGates(input: {
  version: Version;
  history: ExternalDatasetReviewHistoryRead | null | undefined;
  userId: string | null | undefined;
  canDecide: boolean;
}): DecisionGates {
  const { version, history, userId, canDecide } = input;
  const sub = history?.submission ?? null;
  const common: string[] = [];
  if (!canDecide) common.push('Решения принимает Admin (ml_external_dataset:approve).');
  if (!sub) common.push('Версия ещё не отправлена на рассмотрение.');
  else if (sub.status !== 'pending' || version.status !== 'review_required') common.push('Рассмотрение завершено — новые решения не принимаются.');
  const selfReview = !!sub && !!userId && sub.submitted_by === userId;
  if (selfReview) common.push('Вы отправили эту версию: собственную заявку рассматривают два других администратора.');
  const alreadyVoted = (userId && history?.decisions.find((d) => d.decided_by === userId)) || null;
  if (alreadyVoted) common.push('Вы уже проголосовали по этой заявке; второе решение принимает другой рецензент.');
  if (sub && version.profile_checksum !== sub.profile_checksum) common.push('Профиль изменился после отправки — контрольная сумма не совпадает.');
  const approveOnly = version.policy.blockers.length > 0 ? ['Одобрение невозможно: есть блокеры политики.'] : [];
  return { approve: gate([...common, ...approveOnly]), reject: gate(common), selfReview, alreadyVoted };
}

/** Состояние approval для строки реестра — по статусу актива/версии и истории (если загружена). */
export function approvalLabel(status: ExternalDatasetAssetStatus | ExternalDatasetVersionRead['status'], summary?: ReviewSummary | null): string {
  if (summary) {
    if (summary.stage === 'awaiting_second') return `1 из ${REQUIRED_APPROVALS} одобрений`;
    if (summary.stage === 'awaiting_first') return `0 из ${REQUIRED_APPROVALS} одобрений`;
    if (summary.stage === 'approved') return 'утверждён';
    if (summary.stage === 'rejected') return 'отклонён';
    if (summary.stage === 'superseded') return 'заявка заменена';
  }
  if (status === 'approved') return 'утверждён';
  if (status === 'rejected') return 'отклонён';
  return 'не отправлен';
}

export const ASSET_STATUSES: ExternalDatasetAssetStatus[] = ['quarantined', 'validating', 'profiled', 'review_required', 'approved', 'rejected', 'failed'];
export const PAGE_SIZES = [20, 50, 100, 200] as const;

/** Сообщения для кодов ошибок рассмотрения (Backend присылает code в problem+json). */
export function reviewErrorHint(status: number, code: string | undefined): string | null {
  if (code === 'ml.dataset.review.submit_forbidden') return 'Отправить версию может только пользователь, создавший её (запустивший проверку).';
  if (code === 'ml.dataset.review.duplicate_vote') return 'Вы уже голосовали по этой версии. Второе решение должен принять другой администратор.';
  if (code === 'ml.dataset.policy_violation') return 'Backend отклонил действие по правилам допуска (см. описание). Обновите данные: возможно, статус или блокеры изменились.';
  if (status === 404) return 'Версия не найдена в вашей организации или была удалена.';
  if (status === 403) return 'Недостаточно прав или истёк CSRF-токен — обновите страницу.';
  if (status === 409) return 'Состояние рассмотрения изменилось — обновите данные.';
  if (status === 412 || status === 428) return 'Данные устарели — обновите страницу и повторите действие.';
  if (status === 422) return 'Проверьте обоснование: 10–2000 символов.';
  return null;
}

export function checkReviewRationale(r: string): string | null {
  const t = r.trim();
  if (t.length < 10) return 'Обоснование — не короче 10 символов';
  if (r.length > 2000) return 'Обоснование — не длиннее 2000 символов';
  return null;
}
