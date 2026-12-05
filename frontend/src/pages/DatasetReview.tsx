// V14.5: рассмотрение версии внешнего датасета.
// Операции: review-history (GET), review-submission (POST без тела), review-decisions (POST
// {decision, rationale}). Кнопки показываются только при наличии права из permissions.json;
// если право есть, но Backend заведомо откажет (self-review, повторный голос, блокеры) —
// кнопка неактивна и причина написана рядом. Обоснования решений API не возвращает.

import { useState } from 'react';
import { isApiError } from '../api/problem';
import { useDecideReview, useReviewHistory, useSubmitReview } from '../api/queries';
import type { ExternalDatasetReviewDecisionRead, ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Notice, Spinner, StatusBadge } from '../components/ui';
import {
  checkReviewRationale, decisionGates, REQUIRED_APPROVALS, reviewErrorHint, STAGE_LABEL, submitGate, summarizeReview, type Gate,
} from '../lib/datasetReview';
import { BLOCKER_LABEL } from '../lib/externalDatasets';
import { t } from '../i18n/core';

type Version = ExternalDatasetVersionRead;
type Decision = ExternalDatasetReviewDecisionRead;

const OP_SUBMIT = 'POST /api/v1/ml/external-datasets/versions/{version_id}/review-submission' as const;
const OP_DECIDE = 'POST /api/v1/ml/external-datasets/versions/{version_id}/review-decisions' as const;

function Person({ id }: { id: string }) {
  const { user } = useAuth();
  return user?.id === id ? <strong>{t('ml.you', { name: user.username })}</strong> : <Id value={id} />;
}

/** Ошибка действия: стандартная панель + пояснение по коду Backend. */
function ReviewError({ error }: { error: unknown }) {
  if (!error) return null;
  const hint = isApiError(error) ? reviewErrorHint(error.status, error.code) : null;
  return (
    <>
      <ErrorPanel error={error} compact />
      {hint && <Notice tone="warn">{hint}</Notice>}
    </>
  );
}

function Reasons({ gate }: { gate: Gate }) {
  if (gate.allowed) return null;
  return <ul className="na__list">{gate.reasons.map((r) => <li key={r}><Icon name="alert" size={14} /> {r}</li>)}</ul>;
}

type HistoryRow = { key: string; event: string; by: string; at: string; checksum: string; tone: string };

const buildHistoryCols = (): Column<HistoryRow>[] => [
  { key: 'at', header: t('ml.revWhen'), render: (r) => <DateTime value={r.at} /> },
  { key: 'event', header: t('ml.revEvent'), render: (r) => <StatusBadge status={r.tone} label={r.event} /> },
  { key: 'by', header: t('ml.revWho'), render: (r) => <Person id={r.by} /> },
  { key: 'ck', header: t('ml.revProfileChecksum'), render: (r) => <Checksum value={r.checksum} /> },
];

export function ReviewCard({ v }: { v: Version }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const history = useReviewHistory(v.id);
  const submit = useSubmitReview(v.id);
  const decide = useDecideReview(v.id);
  const [dialog, setDialog] = useState<null | 'submit' | 'approved' | 'rejected'>(null);
  const [rationale, setRationale] = useState('');

  const canSubmit = can(OP_SUBMIT);
  const canDecide = can(OP_DECIDE);
  const h = history.data;
  const summary = summarizeReview(h);
  const sGate = submitGate({ version: v, history: h, canSubmit });
  const dGates = decisionGates({ version: v, history: h, userId: user?.id, canDecide });
  const rationaleError = rationale ? checkReviewRationale(rationale) : null;

  const rows: HistoryRow[] = [];
  if (h?.submission) rows.push({ key: h.submission.id, event: t('ml.revSubmittedEvent'), by: h.submission.submitted_by, at: h.submission.submitted_at, checksum: h.submission.profile_checksum, tone: 'pending' });
  for (const d of h?.decisions ?? []) rows.push({ key: d.id, event: d.decision === 'approved' ? t('ml.revApprovalEvent') : t('ml.revRejectionEvent'), by: d.decided_by, at: d.decided_at, checksum: d.profile_checksum, tone: d.decision });
  rows.sort((a, b) => a.at.localeCompare(b.at));

  const closeDialog = () => { setDialog(null); setRationale(''); submit.reset(); decide.reset(); };
  const approver = (d: Decision | null, waiting: string) => (d ? <><Person id={d.decided_by} /> · <DateTime value={d.decided_at} /></> : <span className="muted">{waiting}</span>);

  return (
    <Card title={t('ml.revTitle')} actions={<StatusBadge status={v.status} />}>
      <p className="muted small">{t('ml.revExternalNote', { mode: v.dataset_mode })}</p>
      {history.isLoading && <Spinner />}
      {history.error && (
        <>
          <ErrorPanel error={history.error} onRetry={() => history.refetch()} />
          {isApiError(history.error) && reviewErrorHint(history.error.status, history.error.code) && <Notice tone="warn">{reviewErrorHint(history.error.status, history.error.code)}</Notice>}
        </>
      )}

      <KeyValue items={[
        [t('ml.revStage'), <strong key="s">{STAGE_LABEL[summary.stage]}</strong>],
        [t('ml.revApprovals'), t('ml.ofCount', { n: summary.approvals.length, total: REQUIRED_APPROVALS })],
        [t('ml.revFirstApprover'), approver(summary.firstApprover, summary.stage === 'awaiting_first' ? t('ml.revWaiting') : '—')],
        [t('ml.revSecondApprover'), approver(summary.secondApprover, summary.stage === 'awaiting_second' ? t('ml.revWaitingSecond') : '—')],
        [t('ml.revProfileSum'), <Checksum key="c" value={v.profile_checksum} />],
        [t('ml.revSubmissionChecksum'), h?.submission ? <Checksum key="cs" value={h.submission.profile_checksum} /> : '—'],
        [t('ml.revTrainingEligible'), v.training_eligible ? t('ml.yes') : t('ml.no')],
        [t('ml.revPolicy'), v.policy.approvable ? t('ml.revNoBlockers') : t('ml.extBlockersN', { n: v.policy.blockers.length })],
      ]} />

      {summary.stage === 'awaiting_second' && (
        <Notice tone="info">{t('ml.revFirstApprovalNote')}</Notice>
      )}
      {summary.stage === 'rejected' && summary.rejection && (
        <Notice tone="error">
          {t('ml.revRejected')} <Person id={summary.rejection.decided_by} />, <DateTime value={summary.rejection.decided_at} />. {t('ml.revRejectedNote')}
        </Notice>
      )}
      {summary.stage === 'approved' && <Notice tone="ok">{t('ml.revApprovedNote')}</Notice>}

      {v.policy.blockers.length > 0 && (
        <>
          <h3 className="card__subtitle">{t('ml.revPolicyBlockers')}</h3>
          <ul className="na__list">
            {v.policy.blockers.map((b, i) => <li key={`${b.reason}-${i}`}><Icon name="alert" size={14} /> {BLOCKER_LABEL[b.reason] ?? b.reason}{b.finding_id && <span className="muted small">{t('ml.revFinding')}<Id value={b.finding_id} /></span>}</li>)}
          </ul>
        </>
      )}

      <h3 className="card__subtitle">{t('ml.revHistory')}</h3>
      <DataTable caption={t('ml.revHistory')} columns={buildHistoryCols()} rows={h ? rows : undefined} rowKey={(r) => r.key} loading={history.isLoading} empty={t('ml.revHistoryEmpty')} />

      {canSubmit && !h?.submission && (
        <div className="form__actions form__actions--start">
          <button type="button" className="btn btn--primary" disabled={!sGate.allowed} onClick={() => setDialog('submit')}>{t('ml.revSubmitBtn')}</button>
          <Reasons gate={sGate} />
        </div>
      )}
      {canDecide && h?.submission && (
        <>
          <div className="form__actions form__actions--start">
            <button type="button" className="btn btn--primary" disabled={!dGates.approve.allowed} onClick={() => setDialog('approved')}>{t('ml.revApprove')}</button>
            <button type="button" className="btn btn--danger" disabled={!dGates.reject.allowed} onClick={() => setDialog('rejected')}>{t('ml.revReject')}</button>
          </div>
          {dGates.selfReview && <Notice tone="warn">{t('ml.revSelfApproval')}</Notice>}
          {!dGates.selfReview && <Reasons gate={dGates.reject.allowed ? dGates.approve : dGates.reject} />}
        </>
      )}

      <ConfirmDialog
        open={dialog === 'submit'} title={t('ml.revSubmitTitle', { no: v.version_no })} confirmLabel={t('ml.revSend')} busy={submit.isPending}
        onCancel={closeDialog}
        onConfirm={() => submit.mutate(undefined, { onSuccess: () => { toast(t('ml.revSubmitted')); closeDialog(); } })}
      >
        <p>{t('ml.revSubmitA')} <Checksum value={v.profile_checksum} />. {t('ml.revSubmitB')}</p>
        <ReviewError error={submit.error} />
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog === 'approved' || dialog === 'rejected'}
        title={dialog === 'rejected' ? t('ml.revRejectTitle', { no: v.version_no }) : t('ml.revApproveTitle', { no: v.version_no })}
        confirmLabel={dialog === 'rejected' ? t('ml.revRejectFinal') : t('ml.revApprove')}
        danger={dialog === 'rejected'} busy={decide.isPending} confirmDisabled={!rationale || !!rationaleError}
        onCancel={closeDialog}
        onConfirm={() => dialog && dialog !== 'submit' && decide.mutate({ decision: dialog, rationale: rationale.trim() }, {
          onSuccess: (res) => {
            const s = summarizeReview(res);
            toast(s.stage === 'approved' ? t('ml.revToastApproved') : s.stage === 'rejected' ? t('ml.revToastRejected') : t('ml.revVoteRecorded'));
            closeDialog();
          },
        })}
      >
        {dialog === 'rejected' && <p>{t('ml.revRejectFinalNote')}</p>}
        {dialog === 'approved' && (summary.approvals.length === 0
          ? <p>{t('ml.revFirstApproval')}</p>
          : <p>{t('ml.revSecondApproval')}</p>)}
        <Field label={t('ml.rationale')} htmlFor="review-rationale" error={rationaleError ?? undefined} hint={t('ml.revRationaleHint')}>
          <textarea id="review-rationale" rows={4} maxLength={2000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ReviewError error={decide.error} />
      </ConfirmDialog>
    </Card>
  );
}
