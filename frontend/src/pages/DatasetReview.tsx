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

type Version = ExternalDatasetVersionRead;
type Decision = ExternalDatasetReviewDecisionRead;

const OP_SUBMIT = 'POST /api/v1/ml/external-datasets/versions/{version_id}/review-submission' as const;
const OP_DECIDE = 'POST /api/v1/ml/external-datasets/versions/{version_id}/review-decisions' as const;

function Person({ id }: { id: string }) {
  const { user } = useAuth();
  return user?.id === id ? <strong>вы ({user.username})</strong> : <Id value={id} />;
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

const historyCols: Column<HistoryRow>[] = [
  { key: 'at', header: 'Когда', render: (r) => <DateTime value={r.at} /> },
  { key: 'event', header: 'Событие', render: (r) => <StatusBadge status={r.tone} label={r.event} /> },
  { key: 'by', header: 'Кто', render: (r) => <Person id={r.by} /> },
  { key: 'ck', header: 'Checksum профиля', render: (r) => <Checksum value={r.checksum} /> },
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
  if (h?.submission) rows.push({ key: h.submission.id, event: 'Отправлена на рассмотрение', by: h.submission.submitted_by, at: h.submission.submitted_at, checksum: h.submission.profile_checksum, tone: 'pending' });
  for (const d of h?.decisions ?? []) rows.push({ key: d.id, event: d.decision === 'approved' ? 'Одобрение' : 'Отклонение', by: d.decided_by, at: d.decided_at, checksum: d.profile_checksum, tone: d.decision });
  rows.sort((a, b) => a.at.localeCompare(b.at));

  const closeDialog = () => { setDialog(null); setRationale(''); submit.reset(); decide.reset(); };
  const approver = (d: Decision | null, waiting: string) => (d ? <><Person id={d.decided_by} /> · <DateTime value={d.decided_at} /></> : <span className="muted">{waiting}</span>);

  return (
    <Card title="Рассмотрение и утверждение" actions={<StatusBadge status={v.status} />}>
      <p className="muted small">Внешний датасет (dataset_mode: {v.dataset_mode}). Не относится к синтетическим данным встроенных ML-моделей.</p>
      {history.isLoading && <Spinner />}
      {history.error && (
        <>
          <ErrorPanel error={history.error} onRetry={() => history.refetch()} />
          {isApiError(history.error) && reviewErrorHint(history.error.status, history.error.code) && <Notice tone="warn">{reviewErrorHint(history.error.status, history.error.code)}</Notice>}
        </>
      )}

      <KeyValue items={[
        ['Этап', <strong key="s">{STAGE_LABEL[summary.stage]}</strong>],
        ['Одобрений', `${summary.approvals.length} из ${REQUIRED_APPROVALS}`],
        ['Первый approver', approver(summary.firstApprover, summary.stage === 'awaiting_first' ? 'ожидается' : '—')],
        ['Второй approver', approver(summary.secondApprover, summary.stage === 'awaiting_second' ? 'ожидается второе независимое решение' : '—')],
        ['Контрольная сумма профиля', <Checksum key="c" value={v.profile_checksum} />],
        ['Checksum в заявке', h?.submission ? <Checksum key="cs" value={h.submission.profile_checksum} /> : '—'],
        ['Пригодность для обучения', v.training_eligible ? 'да' : 'нет'],
        ['Политика допуска', v.policy.approvable ? 'блокеров нет' : `блокеров: ${v.policy.blockers.length}`],
      ]} />

      {summary.stage === 'awaiting_second' && (
        <Notice tone="info">Получено первое одобрение. Версия будет утверждена после второго решения другого администратора — не отправителя и не первого рецензента.</Notice>
      )}
      {summary.stage === 'rejected' && summary.rejection && (
        <Notice tone="error">
          Отклонено: <Person id={summary.rejection.decided_by} />, <DateTime value={summary.rejection.decided_at} />. Обоснование хранится в Backend и не возвращается API
          (review-history раскрывает только метаданные решений) — причина отклонения ожидает Backend.
        </Notice>
      )}
      {summary.stage === 'approved' && <Notice tone="ok">Версия утверждена двумя независимыми рецензентами и больше не изменяется.</Notice>}

      {v.policy.blockers.length > 0 && (
        <>
          <h3 className="card__subtitle">Блокеры политики</h3>
          <ul className="na__list">
            {v.policy.blockers.map((b, i) => <li key={`${b.reason}-${i}`}><Icon name="alert" size={14} /> {BLOCKER_LABEL[b.reason] ?? b.reason}{b.finding_id && <span className="muted small"> · находка <Id value={b.finding_id} /></span>}</li>)}
          </ul>
        </>
      )}

      <h3 className="card__subtitle">История рассмотрения</h3>
      <DataTable caption="История рассмотрения" columns={historyCols} rows={h ? rows : undefined} rowKey={(r) => r.key} loading={history.isLoading} empty="Версия ещё не отправлялась на рассмотрение" />

      {canSubmit && !h?.submission && (
        <div className="form__actions form__actions--start">
          <button type="button" className="btn btn--primary" disabled={!sGate.allowed} onClick={() => setDialog('submit')}>Отправить на рассмотрение</button>
          <Reasons gate={sGate} />
        </div>
      )}
      {canDecide && h?.submission && (
        <>
          <div className="form__actions form__actions--start">
            <button type="button" className="btn btn--primary" disabled={!dGates.approve.allowed} onClick={() => setDialog('approved')}>Одобрить</button>
            <button type="button" className="btn btn--danger" disabled={!dGates.reject.allowed} onClick={() => setDialog('rejected')}>Отклонить</button>
          </div>
          {dGates.selfReview && <Notice tone="warn">Self-approval запрещён: вы отправили эту версию, поэтому решение принимают два других администратора.</Notice>}
          {!dGates.selfReview && <Reasons gate={dGates.reject.allowed ? dGates.approve : dGates.reject} />}
        </>
      )}

      <ConfirmDialog
        open={dialog === 'submit'} title={`Отправить версию v${v.version_no} на рассмотрение?`} confirmLabel="Отправить" busy={submit.isPending}
        onCancel={closeDialog}
        onConfirm={() => submit.mutate(undefined, { onSuccess: () => { toast('Версия отправлена на рассмотрение'); closeDialog(); } })}
      >
        <p>Заявка фиксирует текущую контрольную сумму профиля <Checksum value={v.profile_checksum} />. Утверждение требует двух независимых администраторов; вы сами голосовать не сможете.</p>
        <ReviewError error={submit.error} />
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog === 'approved' || dialog === 'rejected'}
        title={dialog === 'rejected' ? `Отклонить версию v${v.version_no}?` : `Одобрить версию v${v.version_no}?`}
        confirmLabel={dialog === 'rejected' ? 'Отклонить окончательно' : 'Одобрить'}
        danger={dialog === 'rejected'} busy={decide.isPending} confirmDisabled={!rationale || !!rationaleError}
        onCancel={closeDialog}
        onConfirm={() => dialog && dialog !== 'submit' && decide.mutate({ decision: dialog, rationale: rationale.trim() }, {
          onSuccess: (res) => {
            const s = summarizeReview(res);
            toast(s.stage === 'approved' ? 'Версия утверждена' : s.stage === 'rejected' ? 'Версия отклонена' : 'Одобрение записано — ожидается второе решение');
            closeDialog();
          },
        })}
      >
        {dialog === 'rejected' && <p>Отклонение окончательно: версия перейдёт в статус rejected сразу, без второго решения.</p>}
        {dialog === 'approved' && (summary.approvals.length === 0
          ? <p>Это первое одобрение. Версия останется на рассмотрении до второго независимого решения.</p>
          : <p>Это второе одобрение: версия будет утверждена и станет неизменяемой.</p>)}
        <Field label="Обоснование" htmlFor="review-rationale" error={rationaleError ?? undefined} hint="10–2000 символов. Не вставляйте значения из датасета, персональные данные или секреты.">
          <textarea id="review-rationale" rows={4} maxLength={2000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ReviewError error={decide.error} />
      </ConfirmDialog>
    </Card>
  );
}
