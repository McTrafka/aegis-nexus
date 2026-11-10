import { describe, expect, it } from 'vitest';
import type { ExternalDatasetReviewHistoryRead } from '../api/types';
import { approvalLabel, checkReviewRationale, decisionGates, reviewErrorHint, submitGate, summarizeReview } from './datasetReview';

const SUB = 'u-submitter';
const A1 = 'u-admin-1';
const A2 = 'u-admin-2';
const CK = 'c'.repeat(64);

const sub = (status: 'pending' | 'approved' | 'rejected' | 'superseded' = 'pending') => ({
  id: 's1', dataset_version_id: 'v1', submitted_by: SUB, profile_checksum: CK, status, submitted_at: '2026-11-10T08:00:00Z', decided_at: null,
});
const vote = (by: string, decision: 'approved' | 'rejected', at: string, checksum = CK) => ({ id: `d-${by}-${at}`, decided_by: by, decision, decided_at: at, profile_checksum: checksum });
const hist = (s: ReturnType<typeof sub> | null, decisions: ReturnType<typeof vote>[] = []): ExternalDatasetReviewHistoryRead => ({ submission: s, decisions });
const clean = { status: 'review_required' as const, profile_checksum: CK, policy: { approvable: true, blockers: [] } };
const blocked = { status: 'profiled' as const, profile_checksum: CK, policy: { approvable: false, blockers: [{ reason: 'policy.provenance_missing' as const, finding_id: null }] } };

describe('lifecycle рассмотрения', () => {
  it('этапы: не отправлена → ожидает первого → ожидает второго → утверждена', () => {
    expect(summarizeReview(hist(null)).stage).toBe('not_submitted');
    expect(summarizeReview(hist(sub())).stage).toBe('awaiting_first');
    const one = summarizeReview(hist(sub(), [vote(A1, 'approved', '2026-11-10T09:00:00Z')]));
    expect(one.stage).toBe('awaiting_second');
    expect(one.firstApprover?.decided_by).toBe(A1);
    expect(one.secondApprover).toBeNull();
    const two = summarizeReview(hist(sub('approved'), [vote(A2, 'approved', '2026-11-10T10:00:00Z'), vote(A1, 'approved', '2026-11-10T09:00:00Z')]));
    expect(two.stage).toBe('approved');
    expect([two.firstApprover?.decided_by, two.secondApprover?.decided_by]).toEqual([A1, A2]);
  });
  it('отклонение и замена заявки', () => {
    const r = summarizeReview(hist(sub('rejected'), [vote(A1, 'rejected', '2026-11-10T09:00:00Z')]));
    expect(r.stage).toBe('rejected');
    expect(r.rejection?.decided_by).toBe(A1);
    expect(summarizeReview(hist(sub('superseded'))).stage).toBe('superseded');
  });
  it('одобрения за старый checksum и повтор одного рецензента не считаются', () => {
    const s = summarizeReview(hist(sub(), [vote(A1, 'approved', '2026-11-10T09:00:00Z', 'x'.repeat(64)), vote(A2, 'approved', '2026-11-10T09:30:00Z'), vote(A2, 'approved', '2026-11-10T09:40:00Z')]));
    expect(s.approvals.map((d) => d.decided_by)).toEqual([A2]);
    expect(s.stage).toBe('awaiting_second');
  });
  it('submitGate: право, блокеры, повторная отправка', () => {
    expect(submitGate({ version: { ...clean, status: 'profiled' }, history: hist(null), canSubmit: true }).allowed).toBe(true);
    expect(submitGate({ version: clean, history: hist(null), canSubmit: false }).reasons[0]).toMatch(/нет права/);
    expect(submitGate({ version: blocked, history: hist(null), canSubmit: true }).reasons.join(' ')).toMatch(/блокеры политики: 1/);
    expect(submitGate({ version: clean, history: hist(sub()), canSubmit: true }).reasons.join(' ')).toMatch(/уже отправлена/);
    expect(submitGate({ version: { ...clean, status: 'approved' }, history: hist(null), canSubmit: true }).allowed).toBe(false);
  });
  it('self-approval заблокирован и объяснён', () => {
    const g = decisionGates({ version: clean, history: hist(sub()), userId: SUB, canDecide: true });
    expect(g.selfReview).toBe(true);
    expect(g.approve.allowed).toBe(false);
    expect(g.reject.allowed).toBe(false);
    expect(g.approve.reasons.join(' ')).toMatch(/Вы отправили эту версию/);
  });
  it('первый рецензент не может проголосовать второй раз; второй — может', () => {
    const h = hist(sub(), [vote(A1, 'approved', '2026-11-10T09:00:00Z')]);
    const g1 = decisionGates({ version: clean, history: h, userId: A1, canDecide: true });
    expect(g1.alreadyVoted?.decided_by).toBe(A1);
    expect(g1.approve.allowed).toBe(false);
    const g2 = decisionGates({ version: clean, history: h, userId: A2, canDecide: true });
    expect([g2.approve.allowed, g2.reject.allowed]).toEqual([true, true]);
  });
  it('без права, без заявки, после решения, при смене checksum — действий нет', () => {
    expect(decisionGates({ version: clean, history: hist(sub()), userId: A1, canDecide: false }).approve.allowed).toBe(false);
    expect(decisionGates({ version: clean, history: hist(null), userId: A1, canDecide: true }).reject.allowed).toBe(false);
    expect(decisionGates({ version: { ...clean, status: 'approved' }, history: hist(sub('approved')), userId: A1, canDecide: true }).reject.allowed).toBe(false);
    expect(decisionGates({ version: { ...clean, profile_checksum: 'z'.repeat(64) }, history: hist(sub()), userId: A1, canDecide: true }).approve.reasons.join(' ')).toMatch(/контрольная сумма/);
  });
  it('блокеры запрещают approve, но не reject', () => {
    const v = { ...clean, policy: { approvable: false, blockers: [{ reason: 'policy.finding_unresolved' as const, finding_id: 'f' }] } };
    const g = decisionGates({ version: v, history: hist(sub()), userId: A1, canDecide: true });
    expect([g.approve.allowed, g.reject.allowed]).toEqual([false, true]);
  });
  it('approvalLabel для реестра', () => {
    expect(approvalLabel('review_required', summarizeReview(hist(sub(), [vote(A1, 'approved', '2026-11-10T09:00:00Z')])))).toBe('1 из 2 одобрений');
    expect(approvalLabel('approved')).toBe('утверждён');
    expect(approvalLabel('quarantined')).toBe('не отправлен');
  });
  it('ошибки 403/404/409/412/428/422 и коды Backend', () => {
    expect(reviewErrorHint(403, 'ml.dataset.review.submit_forbidden')).toMatch(/только пользователь, создавший/);
    expect(reviewErrorHint(409, 'ml.dataset.review.duplicate_vote')).toMatch(/уже голосовали/);
    expect(reviewErrorHint(409, 'ml.dataset.policy_violation')).toMatch(/правилам допуска/);
    for (const s of [403, 404, 409, 412, 428, 422]) expect(reviewErrorHint(s, undefined)).not.toBeNull();
    expect(reviewErrorHint(500, undefined)).toBeNull();
  });
  it('обоснование 10..2000', () => {
    expect(checkReviewRationale('  проверено вручную  ')).toBeNull();
    expect(checkReviewRationale('   короткое ')).not.toBeNull();
    expect(checkReviewRationale('мало')).not.toBeNull();
    expect(checkReviewRationale('x'.repeat(2001))).not.toBeNull();
  });
});
