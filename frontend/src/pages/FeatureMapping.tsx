// V14.6a: допуск версии внешнего датасета к обучению и feature mapping.
// Операции /api/v1/ml/external-training (OpenAPI 0.17.0-working): eligibility, список версий
// mapping, создание и правка черновика (PUT с If-Match), отправка (If-Match), approve/reject.
// Обучение на внешних данных в V14.6a отключено: здесь нет запуска обучения, моделей,
// inference и публикации. Значения ячеек датасета не запрашиваются и не показываются.

import { useMemo, useState } from 'react';
import { isApiError } from '../api/problem';
import {
  useCreateExperimentalMapping, useCreateFeatureMapping, useDecideFeatureMapping, useFeatureMapping, useFeatureMappings,
  useSubmitFeatureMapping, useTrainingEligibility, useUpdateFeatureMapping,
} from '../api/queries';
import type { ExternalDatasetVersionRead, FeatureMappingRead, FeatureMappingSummary } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, Spinner, StatusBadge } from '../components/ui';
import { checkReviewRationale } from '../lib/datasetReview';
import { formatPercent } from '../lib/format';
import {
  ALLOWED_ROLES, checkDraft, codeLabel, columnClass, draftFromMapping, mappingDecisionGate, mappingErrorHint, REQUIRED_MAPPING_APPROVALS,
  ROLE_LABEL, roleCounts, setFeatureType, setRole, setTransform, STATUS_LABEL, suggestMapping, toPayload, violationIndex,
  type FeatureType, type MappingDraft, type Role, type Transform,
} from '../lib/featureMapping';
import { t } from '../i18n/core';

type Version = ExternalDatasetVersionRead;

const OP_EDIT = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/mappings' as const;
const OP_DECIDE = 'POST /api/v1/ml/external-training/mappings/{mapping_id}/decisions' as const;
const OP_READ = 'GET /api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility' as const;

const ROLES: Role[] = ['feature', 'target', 'identifier', 'group', 'time', 'ignore'];

function Person({ id }: { id: string | null | undefined }) {
  const { user } = useAuth();
  if (!id) return <span className="muted">—</span>;
  return user?.id === id ? <strong>{t('ml.you', { name: user.username })}</strong> : <Id value={id} />;
}

/** Ошибка действия: стандартная панель, пояснение и нарушения mapping (только коды и указатели). */
function ActionError({ error, rows }: { error: unknown; rows?: string[] }) {
  if (!error) return null;
  const hint = isApiError(error) ? mappingErrorHint(error.status, error.code) : null;
  const problem = isApiError(error) ? (error.problem as unknown as { violations?: { pointer: string; code: string }[]; blockers?: { code: string }[] }) : null;
  return (
    <>
      <ErrorPanel error={error} compact />
      {hint && <Notice tone="warn">{hint}</Notice>}
      {problem?.violations && problem.violations.length > 0 && (
        <ul className="na__list">
          {problem.violations.map((v) => {
            const i = violationIndex(v.pointer);
            return <li key={`${v.pointer}-${v.code}`}><Icon name="alert" size={14} /> {i !== null && rows?.[i] ? <code>{rows[i]}</code> : <code>{v.pointer}</code>}: {codeLabel(v.code)}</li>;
          })}
        </ul>
      )}
      {problem?.blockers && problem.blockers.length > 0 && (
        <ul className="na__list">{problem.blockers.map((b) => <li key={b.code}><Icon name="alert" size={14} /> {codeLabel(b.code)}</li>)}</ul>
      )}
    </>
  );
}

// ---------- допуск к обучению ----------
function EligibilityPanel({ versionId }: { versionId: string }) {
  const q = useTrainingEligibility(versionId);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} compact />;
  const e = q.data;
  if (!e) return null;
  return (
    <>
      <KeyValue items={[
        [t('ml.fmEligibility'), e.eligible ? <strong key="e">{t('ml.fmEligibleYes')}</strong> : <span key="e">{t('ml.fmEligibleNo', { n: e.blockers.length })}</span>],
        [t('ml.fmApprovedMapping'), e.approved_mapping ? <span key="m">v{e.approved_mapping.version_no} · <Checksum value={e.approved_mapping.mapping_checksum} />{e.approved_mapping.snapshot_valid ? '' : t('ml.fmSnapshotChanged')}</span> : '—'],
        [t('ml.fmRules'), <code key="r">{e.rule_version}</code>],
        [t('ml.fmChecked'), <DateTime key="t" value={e.evaluated_at} />],
      ]} />
      {e.blockers.length > 0 && <ul className="na__list">{e.blockers.map((b) => <li key={b.code}><Icon name="alert" size={14} /> {codeLabel(b.code)} <span className="muted small">({b.code})</span></li>)}</ul>}
      <Notice tone="info">{t('ml.fmTrainingOff')}</Notice>
    </>
  );
}

// ---------- редактор черновика ----------
function TransformEditor({ value, onChange, id }: { value: Transform; onChange: (t: Transform) => void; id: string }) {
  if (value.kind === 'numeric') {
    return (
      <span className="inline-controls">
        <select aria-label={t('ml.fmMissing')} id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
          <option value="median">{t('ml.fmMissMedian')}</option><option value="mean">{t('ml.fmMissMean')}</option><option value="zero">{t('ml.fmMissZero')}</option>
        </select>
        <select aria-label={t('ml.fmScale')} value={value.scale} onChange={(e) => onChange({ ...value, scale: e.target.value as typeof value.scale })}>
          <option value="zscore">z-score</option><option value="minmax">min-max</option><option value="none">{t('ml.fmNoScale')}</option>
        </select>
        <select aria-label={t('ml.fmOutliers')} value={value.outliers} onChange={(e) => onChange({ ...value, outliers: e.target.value as typeof value.outliers })}>
          <option value="none">{t('ml.fmOutliersNone')}</option><option value="clip">clip</option><option value="winsorize">winsorize</option>
        </select>
      </span>
    );
  }
  if (value.kind === 'categorical') {
    return (
      <span className="inline-controls">
        <select aria-label={t('ml.fmMissing')} id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
          <option value="category">{t('ml.fmMissCategory')}</option><option value="mode">{t('ml.fmMissMode')}</option>
        </select>
        <input aria-label={t('ml.fmMaxCategories')} type="number" min={2} max={100} value={value.max_categories} onChange={(e) => onChange({ ...value, max_categories: Number(e.target.value) })} />
        <input aria-label={t('ml.fmMinFrequency')} type="number" min={1} max={100000} value={value.min_frequency} onChange={(e) => onChange({ ...value, min_frequency: Number(e.target.value) })} />
      </span>
    );
  }
  return (
    <select aria-label={t('ml.fmMissing')} id={`${id}-m`} value={value.missing} onChange={(e) => onChange({ ...value, missing: e.target.value as typeof value.missing })}>
      <option value="category">{t('ml.fmMissCategory')}</option><option value="false">{t('ml.fmMissFalse')}</option><option value="true">{t('ml.fmMissTrue')}</option>
    </select>
  );
}

/** ``holder``: mapping держателя права experimental_ml (issue #93) — создаётся и утверждается им одним. */
export function MappingEditor({ v, initial, mapping, etag, onDone, holder = false }: {
  v: Version; initial: MappingDraft; mapping: FeatureMappingRead | null; etag: string | null; onDone: (id: string) => void;
  holder?: boolean;
}) {
  const toast = useToast();
  const createTwoPerson = useCreateFeatureMapping(v.id);
  const createHolder = useCreateExperimentalMapping(v.id);
  const create = holder ? createHolder : createTwoPerson;
  const update = useUpdateFeatureMapping(v.id);
  const [draft, setDraft] = useState<MappingDraft>(initial);
  const issues = useMemo(() => checkDraft(draft, v), [draft, v]);
  const busy = create.isPending || update.isPending;
  const error = create.error ?? update.error;
  const byName = new Map(v.columns.map((c) => [c.normalized_name, c]));
  const split = draft.split;
  const setSplit = (patch: Partial<typeof split>) => setDraft({ ...draft, split: { ...split, ...patch } });

  const save = () => {
    const body = toPayload(draft);
    if (mapping) {
      update.mutate({ id: mapping.id, body, etag }, { onSuccess: (r) => { toast(t('ml.fmDraftSaved', { no: r.data.version_no })); onDone(r.data.id); } });
    } else {
      create.mutate(body, { onSuccess: (r) => {
        toast(holder ? t('ml.fmHolderApproved', { no: r.data.version_no }) : t('ml.fmDraftCreated', { no: r.data.version_no }));
        onDone(r.data.id);
      } });
    }
  };

  return (
    <div className="form">
      <p className="muted small">
        {t('ml.fmEditorIntro')}
      </p>
      {draft.notices && draft.notices.length > 0 && (
        <ul className="na__list" aria-label={t('ml.fmNoticesAria')}>
          {draft.notices.map((n) => <li key={n}><Icon name="alert" size={14} /> {n}</li>)}
        </ul>
      )}
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>{t('ml.fmThColumn')}</th><th>{t('ml.fmThProfileType')}</th><th>{t('ml.fmThMissing')}</th><th>{t('ml.fmThClass')}</th><th>{t('ml.fmThRole')}</th><th>{t('ml.fmThTypeTransform')}</th></tr></thead>
          <tbody>
            {draft.columns.map((c, i) => {
              const p = byName.get(c.column);
              const cls = p ? columnClass(p, v.findings) : 'none';
              const issue = issues.find((x) => x.column === c.column);
              return (
                <tr key={c.column} className={issue ? 'row--warn' : undefined}>
                  <td><code>{c.column}</code>{c.reason && <div className="muted small">{c.reason}</div>}{issue && <div className="field__error">{issue.message}</div>}</td>
                  <td>{p?.inferred_type ?? '—'}</td>
                  <td>{p ? formatPercent(p.missing_ratio, 1, true) : '—'}</td>
                  <td>{cls === 'none' ? <span className="muted">—</span> : <StatusBadge status={cls === 'secret' ? 'critical' : 'warn'} label={cls} />}</td>
                  <td>
                    <select aria-label={t('ml.fmRoleAria', { col: c.column })} value={c.role} onChange={(e) => setDraft(setRole(draft, c.column, e.target.value as Role, v.columns))}>
                      {ROLES.map((r) => <option key={r} value={r} disabled={!ALLOWED_ROLES[cls].includes(r) || (r === 'target' && cls !== 'none')}>{ROLE_LABEL[r]}</option>)}
                    </select>
                  </td>
                  <td>
                    {c.role === 'feature' && (
                      <span className="inline-controls">
                        <select aria-label={t('ml.fmFeatureTypeAria', { col: c.column })} value={c.feature_type ?? 'categorical'} onChange={(e) => setDraft(setFeatureType(draft, c.column, e.target.value as FeatureType, v.columns))}>
                          <option value="numeric">numeric</option><option value="categorical">categorical</option><option value="boolean">boolean</option>
                        </select>
                        {c.transform && <TransformEditor id={`tr-${i}`} value={c.transform} onChange={(t) => setDraft(setTransform(draft, c.column, t))} />}
                      </span>
                    )}
                    {c.role === 'time' && <span className="muted small">datetime</span>}
                    {c.role === 'target' && (
                      <span className="inline-controls">
                        <select aria-label={t('ml.fmTargetKindAria')} value={draft.target.kind} onChange={(e) => {
                          const kind = e.target.value as MappingDraft['target']['kind'];
                          setDraft({ ...draft, target: { ...draft.target, kind, positive_label: kind === 'binary' ? (draft.target.positive_label ?? '1') : null }, split: { ...split, min_positive: kind === 'binary' ? (split.min_positive ?? { train: 5, validation: 2, test: 2 }) : null } });
                        }}>
                          <option value="continuous">{t('ml.fmKindContinuous')}</option><option value="binary">{t('ml.fmKindBinary')}</option>
                        </select>
                        {draft.target.kind === 'binary' && (
                          <select aria-label={t('ml.fmPositiveAria')} value={draft.target.positive_label ?? '1'} onChange={(e) => setDraft({ ...draft, target: { ...draft.target, positive_label: e.target.value as '1' | 'true' } })}>
                            <option value="1">{t('ml.fmPositive1')}</option><option value="true">{t('ml.fmPositiveTrue')}</option>
                          </select>
                        )}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <h3 className="card__subtitle">{t('ml.fmSplitTitle')}</h3>
      <div className="inline-form">
        <Field label={t('ml.fmStrategy')} htmlFor="sp-strategy">
          <select id="sp-strategy" value={split.strategy} onChange={(e) => setSplit({ strategy: e.target.value as typeof split.strategy, embargo_seconds: 0 })}>
            <option value="group">{t('ml.fmStrategyGroup')}</option><option value="group_time">group_time</option><option value="time">time</option><option value="random_stratified">{t('ml.fmStrategyRandom')}</option>
          </select>
        </Field>
        {(['train', 'validation', 'test'] as const).map((k) => (
          <Field key={k} label={t('ml.fmFraction', { k })} htmlFor={`sp-${k}`}>
            <input id={`sp-${k}`} type="number" min={5} max={90} value={split.fractions_percent[k]} onChange={(e) => setSplit({ fractions_percent: { ...split.fractions_percent, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        {(['train', 'validation', 'test'] as const).map((k) => (
          <Field key={`r-${k}`} label={t('ml.fmMinRows', { k })} htmlFor={`sp-r-${k}`}>
            <input id={`sp-r-${k}`} type="number" min={1} value={split.min_rows[k]} onChange={(e) => setSplit({ min_rows: { ...split.min_rows, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        {split.min_positive && (['train', 'validation', 'test'] as const).map((k) => (
          <Field key={`p-${k}`} label={t('ml.fmMinPositive', { k })} htmlFor={`sp-p-${k}`}>
            <input id={`sp-p-${k}`} type="number" min={1} value={split.min_positive![k]} onChange={(e) => setSplit({ min_positive: { ...split.min_positive!, [k]: Number(e.target.value) } })} />
          </Field>
        ))}
        <Field label={t('ml.fmDedup')} htmlFor="sp-dedup">
          <select id="sp-dedup" value={split.dedup} onChange={(e) => setSplit({ dedup: e.target.value as typeof split.dedup })}>
            <option value="none">{t('ml.fmDedupNone')}</option><option value="exact">{t('ml.fmDedupExact')}</option>
          </select>
        </Field>
        {(split.strategy === 'time' || split.strategy === 'group_time') && (
          <Field label={t('ml.fmEmbargo')} htmlFor="sp-embargo">
            <input id="sp-embargo" type="number" min={0} max={31536000} value={split.embargo_seconds} onChange={(e) => setSplit({ embargo_seconds: Number(e.target.value) })} />
          </Field>
        )}
      </div>
      {split.strategy === 'random_stratified' && (
        <Field label={t('ml.fmJustificationLabel')} htmlFor="sp-just" hint={t('ml.fmJustificationHint')}>
          <textarea id="sp-just" rows={3} maxLength={2000} value={split.justification ?? ''} onChange={(e) => setSplit({ justification: e.target.value })} />
        </Field>
      )}

      {issues.filter((x) => !x.column).length > 0 && (
        <ul className="na__list">{issues.filter((x) => !x.column).map((x) => <li key={x.message}><Icon name="alert" size={14} /> {x.message}</li>)}</ul>
      )}
      <ActionError error={error} rows={draft.columns.map((c) => c.column)} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={busy || issues.length > 0} onClick={save}>
          {mapping ? t('ml.fmSaveDraft') : holder ? t('ml.fmApproveHolder') : t('ml.fmCreateDraft')}
        </button>
      </div>
    </div>
  );
}

// ---------- карточка mapping ----------
const buildDecisionCols = (): Column<FeatureMappingRead['decisions'][number]>[] => [
  { key: 'at', header: t('ml.revWhen'), render: (d) => <DateTime value={d.decided_at} /> },
  { key: 'd', header: t('ml.fmDecisionHdr'), render: (d) => <StatusBadge status={d.decision === 'approve' ? 'approved' : 'rejected'} label={d.decision === 'approve' ? t('ml.fmApprovalDecision') : t('ml.fmRejectionDecision')} /> },
  { key: 'by', header: t('ml.revWho'), render: (d) => <Person id={d.voter_id} /> },
];

function MappingDetail({ v, mappingId, onEdit, onNewVersion }: { v: Version; mappingId: string; onEdit: (m: FeatureMappingRead, etag: string | null) => void; onNewVersion: (m: FeatureMappingRead) => void }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const q = useFeatureMapping(mappingId);
  const submit = useSubmitFeatureMapping(v.id);
  const decide = useDecideFeatureMapping(v.id);
  const [dialog, setDialog] = useState<null | 'submit' | 'approve' | 'reject'>(null);
  const [rationale, setRationale] = useState('');
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} />;
  const m = q.data?.data;
  const etag = q.data?.etag ?? null;
  if (!m) return null;
  const isAuthor = user?.id === m.created_by;
  const canEdit = can(OP_EDIT);
  const gate = mappingDecisionGate(m, user?.id, can(OP_DECIDE));
  const counts = roleCounts((m.mapping_document as { columns: { role: Role }[] }).columns ?? []);
  const rationaleError = rationale ? checkReviewRationale(rationale) : null;
  const close = () => { setDialog(null); setRationale(''); submit.reset(); decide.reset(); };

  return (
    <>
      <KeyValue items={[
        [t('ml.status'), <StatusBadge key="s" status={m.status} label={STATUS_LABEL[m.status]} />],
        [t('ml.fmMappingVersion'), `v${m.version_no}${m.based_on_mapping_id ? t('ml.fmBasedOnPrevious') : ''}`],
        ['Target', <span key="t"><code>{m.target_column}</code> · {m.target_kind}{m.positive_label ? t('ml.fmPositiveClass', { label: m.positive_label }) : ''}</span>],
        [t('ml.fmRolesHdr'), `feature ${counts.feature} · group ${counts.group} · identifier ${counts.identifier} · time ${counts.time} · ignored ${counts.ignore}`],
        ['Split', m.split_strategy],
        [t('ml.fmApprovals'), t('ml.ofCount', { n: m.approvals_count, total: REQUIRED_MAPPING_APPROVALS })],
        [t('ml.fmAuthor'), <Person key="a" id={m.created_by} />],
        [t('ml.fmMappingChecksum'), <Checksum key="mc" value={m.mapping_checksum} />],
        [t('ml.fmProfileChecksum'), <Checksum key="pc" value={m.profile_checksum} />],
        [t('ml.fmPolicySnapshot'), <Checksum key="ps" value={m.policy_snapshot_checksum} />],
        [t('ml.fmSubmittedAt'), <DateTime key="sa" value={m.submitted_at} />],
        [t('ml.fmDecisionHdr'), <DateTime key="da" value={m.decided_at} />],
      ]} />
      {m.status === 'submitted' && m.approvals_count === 1 && <Notice tone="info">{t('ml.fmFirstApprovalNote')}</Notice>}
      {m.status === 'approved' && <Notice tone="ok">{t('ml.fmApprovedNote')}</Notice>}
      {m.status === 'superseded' && <Notice tone="info">{t('ml.fmSupersededNote')}</Notice>}
      {m.status === 'revoked' && <Notice tone="error">{t('ml.fmRevokedNote')}</Notice>}
      <h3 className="card__subtitle">{t('ml.fmDecisions')}</h3>
      <DataTable caption={t('ml.fmDecisionsCaption')} columns={buildDecisionCols()} rows={m.decisions} rowKey={(d) => d.id} empty={t('ml.fmNoDecisions')} />

      <div className="form__actions form__actions--start">
        {m.status === 'draft' && isAuthor && canEdit && <button type="button" className="btn" onClick={() => onEdit(m, etag)}>{t('ml.fmEditDraft')}</button>}
        {m.status === 'draft' && isAuthor && canEdit && <button type="button" className="btn btn--primary" onClick={() => setDialog('submit')}>{t('ml.revSubmitBtn')}</button>}
        {m.status !== 'draft' && canEdit && <button type="button" className="btn" onClick={() => onNewVersion(m)}>{t('ml.fmNewVersionBased')}</button>}
        {m.status === 'submitted' && can(OP_DECIDE) && (
          <>
            <button type="button" className="btn btn--primary" disabled={!gate.allowed} onClick={() => setDialog('approve')}>{t('ml.revApprove')}</button>
            <button type="button" className="btn btn--danger" disabled={!gate.allowed} onClick={() => setDialog('reject')}>{t('ml.revReject')}</button>
          </>
        )}
      </div>
      {m.status === 'submitted' && can(OP_DECIDE) && !gate.allowed && <ul className="na__list">{gate.reasons.map((r) => <li key={r}><Icon name="alert" size={14} /> {r}</li>)}</ul>}
      {m.status === 'draft' && !isAuthor && <p className="muted small">{t('ml.fmDraftAuthorOnly')}</p>}

      <ConfirmDialog open={dialog === 'submit'} title={t('ml.fmSubmitTitle', { no: m.version_no })} confirmLabel={t('ml.revSend')} busy={submit.isPending} onCancel={close}
        onConfirm={() => submit.mutate({ id: m.id, etag }, { onSuccess: () => { toast(t('ml.fmSubmitted')); close(); } })}>
        <p>{t('ml.fmSubmitA')} <Checksum value={m.mapping_checksum} /> {t('ml.fmSubmitB')}</p>
        <ActionError error={submit.error} rows={(m.mapping_document as { columns: { column: string }[] }).columns?.map((c) => c.column)} />
      </ConfirmDialog>

      <ConfirmDialog open={dialog === 'approve' || dialog === 'reject'} title={dialog === 'reject' ? t('ml.fmRejectTitle', { no: m.version_no }) : t('ml.fmApproveTitle', { no: m.version_no })}
        confirmLabel={dialog === 'reject' ? t('ml.revRejectFinal') : t('ml.revApprove')} danger={dialog === 'reject'} busy={decide.isPending} confirmDisabled={!rationale || !!rationaleError}
        onCancel={close}
        onConfirm={() => dialog && dialog !== 'submit' && decide.mutate({
          id: m.id,
          body: { decision: dialog, rationale: rationale.trim(), mapping_checksum: m.mapping_checksum, policy_snapshot_checksum: m.policy_snapshot_checksum ?? '' },
        }, { onSuccess: (r) => { toast(r.data.status === 'approved' ? t('ml.fmToastApproved') : r.data.status === 'rejected' ? t('ml.fmToastRejected') : t('ml.revVoteRecorded')); close(); } })}>
        {dialog === 'reject' ? <p>{t('ml.fmRejectNote')}</p>
          : <p>{m.approvals_count === 0 ? t('ml.fmFirstApproval') : t('ml.fmSecondApproval')}</p>}
        <p className="small">{t('ml.fmBoundA')} <Checksum value={m.mapping_checksum} /> {t('ml.fmBoundB')} <Checksum value={m.policy_snapshot_checksum} />.</p>
        <Field label={t('ml.rationale')} htmlFor="fm-rationale" error={rationaleError ?? undefined} hint={t('ml.fmRationaleHint')}>
          <textarea id="fm-rationale" rows={4} maxLength={2000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ActionError error={decide.error} />
      </ConfirmDialog>
    </>
  );
}

const buildListCols = (): Column<FeatureMappingSummary>[] => [
  { key: 'v', header: t('ml.version'), render: (m) => `v${m.version_no}` },
  { key: 's', header: t('ml.status'), render: (m) => <StatusBadge status={m.status} label={STATUS_LABEL[m.status]} /> },
  { key: 'sp', header: 'Split', render: (m) => m.split_strategy },
  { key: 'c', header: 'Checksum', render: (m) => <Checksum value={m.mapping_checksum} /> },
  { key: 'by', header: t('ml.fmAuthor'), render: (m) => <Person id={m.created_by} /> },
  { key: 'at', header: t('ml.created'), render: (m) => <DateTime value={m.created_at} /> },
];

export function FeatureMappingCard({ v }: { v: Version }) {
  const { can } = useAuth();
  const list = useFeatureMappings(v.id);
  const eligibility = useTrainingEligibility(v.id);
  const [selected, setSelected] = useState<string | null>(null);
  const [editor, setEditor] = useState<null | { draft: MappingDraft; mapping: FeatureMappingRead | null; etag: string | null; title: string }>(null);
  if (!can(OP_READ)) return null;
  const canEdit = can(OP_EDIT);
  const eligible = eligibility.data?.eligible ?? false;
  const current = selected ?? list.data?.items[0]?.id ?? null;

  return (
    <Card title={t('ml.fmCardTitle')} actions={canEdit && eligible ? (
      <button type="button" className="btn btn--sm" onClick={() => setEditor({ draft: suggestMapping(v), mapping: null, etag: null, title: t('ml.fmNewMapping') })}>{t('ml.fmCreateMapping')}</button>
    ) : undefined}>
      <EligibilityPanel versionId={v.id} />
      <h3 className="card__subtitle">{t('ml.fmVersionsList')}</h3>
      <DataTable caption={t('ml.fmVersionsCaption')} columns={buildListCols()} rows={list.data?.items} rowKey={(m) => m.id} loading={list.isLoading} error={list.error}
        onRetry={() => list.refetch()} onRowClick={(m) => setSelected(m.id)}
        empty={eligible ? t('ml.fmEmptyEligible') : t('ml.fmEmptyNotEligible')} />
      {current && (
        <MappingDetail key={current} v={v} mappingId={current}
          onEdit={(m, etag) => setEditor({ draft: draftFromMapping(m, false), mapping: m, etag, title: t('ml.fmDraftEditorTitle', { no: m.version_no }) })}
          onNewVersion={(m) => setEditor({ draft: draftFromMapping(m, true), mapping: null, etag: null, title: t('ml.fmNewVersionTitle', { no: m.version_no }) })} />
      )}
      <Modal open={!!editor} title={editor?.title ?? ''} onClose={() => setEditor(null)}>
        {editor && <MappingEditor v={v} initial={editor.draft} mapping={editor.mapping} etag={editor.etag} onDone={(id) => { setSelected(id); setEditor(null); }} />}
      </Modal>
    </Card>
  );
}
