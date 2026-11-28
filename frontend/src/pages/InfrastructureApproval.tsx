// 0.20.0 (issue #83): одобрение версии внешнего набора для цели infrastructure_model и импорт.
// Отдельно от ML-рассмотрения (ReviewCard): ML-одобрение не разрешает построение модели
// инфраструктуры. Операции: infrastructure-approval (GET), …/submission (POST без тела),
// …/decisions ({decision, rationale}), …/revocation ({reason}), /imports/from-dataset-version.
// Импорт дальше идёт обычным путём validate → preview → commit на странице импорта.

import { useState } from 'react';
import { useNavigate } from 'react-router';
import { isApiError } from '../api/problem';
import {
  useDecideInfrastructure, useImportFromDataset, useInfrastructureApproval, useRevokeInfrastructure, useSubmitInfrastructure,
} from '../api/queries';
import type { ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Notice, Spinner, StatusBadge } from '../components/ui';
import { checkReviewRationale } from '../lib/datasetReview';
import { INFRA_REQUIRED_APPROVALS, INFRA_STAGE_LABEL, infrastructureErrorHint, summarizeInfrastructure } from '../lib/infrastructureApproval';
import { consoleUrl } from '../routes';

const OP_SUBMIT = 'POST /api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission' as const;
const OP_DECIDE = 'POST /api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions' as const;
const OP_REVOKE = 'POST /api/v1/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation' as const;
const OP_IMPORT = 'POST /api/v1/imports/from-dataset-version' as const;

function ActionError({ error }: { error: unknown }) {
  if (!error) return null;
  const hint = isApiError(error) ? infrastructureErrorHint(error.status, error.code) : null;
  return (
    <>
      <ErrorPanel error={error} compact />
      {hint && <Notice tone="warn">{hint}</Notice>}
    </>
  );
}

type Dialog = null | 'submit' | 'approved' | 'rejected' | 'revoke' | 'import';

export function InfrastructureApprovalCard({ v }: { v: ExternalDatasetVersionRead }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const state = useInfrastructureApproval(v.id);
  const submit = useSubmitInfrastructure(v.id);
  const decide = useDecideInfrastructure(v.id);
  const revoke = useRevokeInfrastructure(v.id);
  const importer = useImportFromDataset();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [text, setText] = useState('');
  const [modelName, setModelName] = useState('');

  const s = state.data;
  const summary = summarizeInfrastructure(s, user?.id);
  const pending = s?.review?.status === 'pending';
  const textError = text ? checkReviewRationale(text) : null;
  const close = () => { setDialog(null); setText(''); setModelName(''); submit.reset(); decide.reset(); revoke.reset(); importer.reset(); };

  return (
    <Card title="Одобрение для модели инфраструктуры" actions={<StatusBadge status={s?.active ? 'approved' : s?.review?.status ?? 'draft'} label={INFRA_STAGE_LABEL[summary.stage]} />}>
      <div data-testid="infra-approval">
        <p className="muted small">
          Цель <code>infrastructure_model</code>, схема <code>infrastructure-records-1.0</code>. Одобрение независимо от рассмотрения для ML:
          ML-одобрение не разрешает построение модели инфраструктуры. Каждый новый импорт требует действующего одобрения; отзыв блокирует новые импорты.
        </p>
        {state.isLoading && <Spinner />}
        {state.error && <ErrorPanel error={state.error} onRetry={() => state.refetch()} />}
        {s && (
          <KeyValue items={[
            ['Этап', <strong key="s" data-testid="infra-approval-stage">{INFRA_STAGE_LABEL[summary.stage]}</strong>],
            ['Одобрений', `${summary.approvals} из ${INFRA_REQUIRED_APPROVALS}`],
            ['Импорт разрешён', <span key="a" data-testid="infra-approval-active">{s.active ? 'да' : 'нет'}</span>],
            ['Контрольная сумма файла', s.review ? <Checksum key="f" value={s.review.source_sha256} /> : '—'],
            ['Записи', s.review ? `активов ${s.review.summary.component ?? 0}, связей ${s.review.summary.dependency ?? 0}, сервисов ${s.review.summary.business_service ?? 0}` : '—'],
            ['Отправлена', s.review ? <DateTime key="t" value={s.review.submitted_at} /> : '—'],
            ['Прежних заявок', String(s.previous_reviews)],
          ]} />
        )}
        {s?.review?.status === 'revoked' && s.review.revoked_at && (
          <Notice tone="error">Одобрение отозвано <DateTime value={s.review.revoked_at} />{s.review.revoked_by && <> (<Id value={s.review.revoked_by} />)</>}. Новые импорты из этой версии запрещены.</Notice>
        )}
        {summary.stage === 'inactive' && <Notice tone="warn">Одобрение не действует: профиль или файл изменились, либо появились блокирующие условия. Нужна новая заявка.</Notice>}

        <div className="form__actions form__actions--start">
          {can(OP_SUBMIT) && !pending && !s?.active && (
            <button type="button" className="btn btn--primary" data-testid="infra-submit" onClick={() => setDialog('submit')}>Отправить на одобрение</button>
          )}
          {can(OP_DECIDE) && pending && !summary.userVoted && !summary.userSubmitted && (
            <>
              <button type="button" className="btn btn--primary" data-testid="infra-approve" onClick={() => setDialog('approved')}>Одобрить</button>
              <button type="button" className="btn btn--danger" onClick={() => setDialog('rejected')}>Отклонить</button>
            </>
          )}
          {can(OP_REVOKE) && s?.review?.status === 'approved' && (
            <button type="button" className="btn btn--danger" data-testid="infra-revoke" onClick={() => setDialog('revoke')}>Отозвать одобрение</button>
          )}
          {can(OP_IMPORT) && s?.active && (
            <button type="button" className="btn btn--accent" data-testid="infra-import" onClick={() => setDialog('import')}>Создать модель из набора</button>
          )}
        </div>
        {pending && summary.userSubmitted && <Notice tone="info">Вы отправили заявку — решение принимают два других администратора.</Notice>}
        {pending && summary.userVoted && <Notice tone="info">Ваше решение записано — ожидается решение другого рецензента.</Notice>}
      </div>

      <ConfirmDialog open={dialog === 'submit'} title={`Отправить версию v${v.version_no} на одобрение для infrastructure_model?`} confirmLabel="Отправить" busy={submit.isPending}
        onCancel={close}
        onConfirm={() => submit.mutate(undefined, { onSuccess: () => { toast('Версия отправлена на одобрение'); close(); } })}>
        <p>Сервер проверит схему CSV, provenance (цель cyber_risk_modelling) и отсутствие открытых находок. Одобрение требует двух разных администраторов — не загрузчика и не отправителя.</p>
        <ActionError error={submit.error} />
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'approved' || dialog === 'rejected' || dialog === 'revoke'}
        title={dialog === 'revoke' ? 'Отозвать одобрение?' : dialog === 'rejected' ? 'Отклонить заявку?' : 'Одобрить для infrastructure_model?'}
        confirmLabel={dialog === 'revoke' ? 'Отозвать' : dialog === 'rejected' ? 'Отклонить' : 'Одобрить'}
        danger={dialog !== 'approved'} busy={decide.isPending || revoke.isPending} confirmDisabled={!text || !!textError}
        onCancel={close}
        onConfirm={() => {
          if (dialog === 'revoke') revoke.mutate({ reason: text.trim() }, { onSuccess: () => { toast('Одобрение отозвано'); close(); } });
          else if (dialog === 'approved' || dialog === 'rejected') decide.mutate({ decision: dialog, rationale: text.trim() }, {
            onSuccess: (res) => { toast(res.active ? 'Версия одобрена для модели инфраструктуры' : 'Решение записано'); close(); },
          });
        }}>
        {dialog === 'revoke' && <p>После отзыва новые импорты и commit ещё не завершённых импортов из этой версии будут запрещены.</p>}
        <Field label={dialog === 'revoke' ? 'Причина' : 'Обоснование'} htmlFor="infra-text" error={textError ?? undefined} hint="10–2000 символов. Не вставляйте значения из набора, персональные данные или секреты.">
          <textarea id="infra-text" rows={4} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <ActionError error={decide.error ?? revoke.error} />
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'import'} title="Создать модель из набора?" confirmLabel="Создать импорт" busy={importer.isPending}
        onCancel={close}
        onConfirm={() => importer.mutate({ dataset_version_id: v.id, model_name: modelName.trim() || null }, {
          onSuccess: (r) => { toast('Импорт создан — проверьте и подтвердите'); close(); navigate(consoleUrl.importJob(r.import_id)); },
        })}>
        <p>Создаётся обычный импорт: дальше проверка, предпросмотр и создание draft-модели. Источник каждого актива — эта версия набора и sha256 её файла.</p>
        <Field label="Название модели" htmlFor="infra-model-name" hint="Необязательно; до 200 символов.">
          <input id="infra-model-name" maxLength={200} value={modelName} onChange={(e) => setModelName(e.target.value)} />
        </Field>
        <ActionError error={importer.error} />
      </ConfirmDialog>
    </Card>
  );
}
