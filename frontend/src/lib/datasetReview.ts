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
import { lazyRecord, t } from '../i18n/core';

export type ReviewStage =
  | 'not_submitted'
  | 'awaiting_first'
  | 'awaiting_second'
  | 'approved'
  | 'rejected'
  | 'superseded';

export const STAGE_LABEL: Record<ReviewStage, string> = lazyRecord<ReviewStage>({
  not_submitted: () => t('ml.stNotSubmitted'),
  awaiting_first: () => t('ml.stAwaitingFirst'),
  awaiting_second: () => t('ml.stAwaitingSecond'),
  approved: () => t('ml.stApproved'),
  rejected: () => t('ml.stRejected'),
  superseded: () => t('ml.stSuperseded'),
});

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
  if (!canSubmit) r.push(t('ml.gNoSubmitRight'));
  if (history?.submission) r.push(t('ml.gAlreadySubmitted'));
  else if (version.status !== 'profiled' && version.status !== 'review_required') r.push(t('ml.gStatusNoSubmit', { status: version.status }));
  if (!version.profile_checksum) r.push(t('ml.gNoChecksum'));
  if (!history?.submission && version.policy.blockers.length > 0) r.push(t('ml.gFixBlockers', { n: version.policy.blockers.length }));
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
  if (!canDecide) common.push(t('ml.gAdminOnly'));
  if (!sub) common.push(t('ml.gNotSubmitted'));
  else if (sub.status !== 'pending' || version.status !== 'review_required') common.push(t('ml.gReviewDone'));
  const selfReview = !!sub && !!userId && sub.submitted_by === userId;
  if (selfReview) common.push(t('ml.gSelfSubmitted'));
  const alreadyVoted = (userId && history?.decisions.find((d) => d.decided_by === userId)) || null;
  if (alreadyVoted) common.push(t('ml.gAlreadyVoted'));
  if (sub && version.profile_checksum !== sub.profile_checksum) common.push(t('ml.gProfileChanged'));
  const approveOnly = version.policy.blockers.length > 0 ? [t('ml.gApproveBlocked')] : [];
  return { approve: gate([...common, ...approveOnly]), reject: gate(common), selfReview, alreadyVoted };
}

/** Состояние approval для строки реестра — по статусу актива/версии и истории (если загружена). */
export function approvalLabel(status: ExternalDatasetAssetStatus | ExternalDatasetVersionRead['status'], summary?: ReviewSummary | null): string {
  if (summary) {
    if (summary.stage === 'awaiting_second') return t('ml.approvalsOf', { n: 1, total: REQUIRED_APPROVALS });
    if (summary.stage === 'awaiting_first') return t('ml.approvalsOf', { n: 0, total: REQUIRED_APPROVALS });
    if (summary.stage === 'approved') return t('ml.approvedLc');
    if (summary.stage === 'rejected') return t('ml.rejectedLc');
    if (summary.stage === 'superseded') return t('ml.supersededLc');
  }
  if (status === 'approved') return t('ml.approvedLc');
  if (status === 'rejected') return t('ml.rejectedLc');
  return t('ml.notSubmittedLc');
}

export const ASSET_STATUSES: ExternalDatasetAssetStatus[] = ['quarantined', 'validating', 'profiled', 'review_required', 'approved', 'rejected', 'failed'];
export const PAGE_SIZES = [20, 50, 100, 200] as const;

/** Сообщения для кодов ошибок рассмотрения (Backend присылает code в problem+json). */
export function reviewErrorHint(status: number, code: string | undefined): string | null {
  if (code === 'ml.dataset.review.submit_forbidden') return t('ml.hintSubmitForbidden');
  if (code === 'ml.dataset.review.duplicate_vote') return t('ml.hintDuplicateVote');
  if (code === 'ml.dataset.policy_violation') return t('ml.hintPolicyViolation');
  if (status === 404) return t('ml.hint404');
  if (status === 403) return t('ml.hint403');
  if (status === 409) return t('ml.hint409');
  if (status === 412 || status === 428) return t('ml.hint412');
  if (status === 422) return t('ml.hint422');
  return null;
}

export function checkReviewRationale(r: string): string | null {
  const text = r.trim();
  if (text.length < 10) return t('ml.rationaleShort');
  if (r.length > 2000) return t('ml.rationaleLong');
  return null;
}
