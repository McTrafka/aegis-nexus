// Экспериментальный AI-черновик графа из текстового описания (локальная модель, Ollama).
// Результат визуально отделён от детерминированных данных: метка «AI», все элементы
// derived/unverified. Автоимпорта нет: человек проверяет каждую связь, подтверждает проверку,
// и только тогда пакет уходит в обычный импорт (загрузка → проверка → предпросмотр → commit).

import { useMemo, useState } from 'react';
import { localizeErrorText } from '../api/problem';
import { useImportUpload, useLlmDraftAccept, useLlmDraftCreate, useLlmDraftJob } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from './DataTable';
import { ErrorPanel } from './ErrorPanel';
import { Card, Field, Notice, Spinner } from './ui';
import { lazyRecord, t } from '../i18n/core';
import {
  applyEdit, dependencyActive, draftToFile, editCounts, emptyEdit, isDraftBatch, toggle,
  type DraftBatch, type DraftComponent, type DraftEdit,
} from '../lib/llmDraft';

const MIN_CHARS = 20;
const STATUS_LABEL: Record<string, string> = lazyRecord<string>({
  queued: () => t('sim.ldStQueued'),
  running: () => t('sim.ldStRunning'),
  succeeded: () => t('sim.ldStSucceeded'),
  failed: () => t('sim.ldStFailed'),
});

function AiBadge() {
  return <span className="badge badge--warn" title={t('sim.ldBadgeTitle')}>{t('sim.xpBadge')}</span>;
}

function Review({ jobId, draft, onImported }: { jobId: string; draft: DraftBatch; onImported: (importId: string) => void }) {
  const upload = useImportUpload();
  const accept = useLlmDraftAccept(jobId);
  const [edit, setEdit] = useState<DraftEdit>(emptyEdit);
  const [reviewed, setReviewed] = useState(false);
  const names = useMemo(() => Object.fromEntries(draft.components.map((c) => [c.external_key, c.name])), [draft]);
  const counts = editCounts(draft, edit);
  const busy = upload.isPending || accept.isPending;

  const componentCols: Column<DraftComponent>[] = [
    { key: 'keep', header: t('sim.ldKeep'), render: (c) => (
      <input type="checkbox" aria-label={t('sim.ldKeepComponent', { name: c.name })} checked={!edit.removedComponents.has(c.external_key)}
        onChange={() => { setReviewed(false); setEdit((e) => ({ ...e, removedComponents: toggle(e.removedComponents, c.external_key) })); }} />
    ) },
    { key: 'name', header: t('sim.ldColComponent'), render: (c) => c.name },
    { key: 'type', header: t('sim.ldColType'), render: (c) => c.component_type },
    { key: 'crit', header: t('sim.ldColCrit'), render: (c) => c.criticality },
  ];

  const rows = draft.dependencies.map((dep, index) => ({ dep, index }));
  type Row = (typeof rows)[number];
  const dependencyCols: Column<Row>[] = [
    { key: 'keep', header: t('sim.ldKeep'), render: ({ dep, index }) => (
      <input type="checkbox" aria-label={t('sim.ldKeepLink')} checked={dependencyActive(dep, index, edit)}
        disabled={edit.removedComponents.has(dep.provider_id) || edit.removedComponents.has(dep.dependent_id)}
        onChange={() => { setReviewed(false); setEdit((e) => ({ ...e, removedDependencies: toggle(e.removedDependencies, index) })); }} />
    ) },
    { key: 'link', header: t('sim.ldColLink'), render: ({ dep, index }) => {
      const reversed = edit.reversedDependencies.has(index);
      const from = reversed ? dep.dependent_id : dep.provider_id;
      const to = reversed ? dep.provider_id : dep.dependent_id;
      return <>{names[from] ?? from} → {names[to] ?? to}{reversed && <span className="muted small"> {t('sim.ldReversed')}</span>}</>;
    } },
    { key: 'type', header: t('sim.ldColType'), render: ({ dep }) => dep.dependency_type },
    { key: 'flip', header: '', render: ({ index }) => (
      <button type="button" className="btn btn--sm" onClick={() => { setReviewed(false); setEdit((e) => ({ ...e, reversedDependencies: toggle(e.reversedDependencies, index) })); }}>
        {t('sim.ldFlip')}
      </button>
    ) },
  ];

  const submit = () => {
    const file = draftToFile(applyEdit(draft, edit));
    upload.mutate([file], {
      onSuccess: (uploaded) => {
        // Аудит связывает черновик с импортом; сбой аудита не должен терять уже созданный импорт.
        accept.mutate({ import_id: uploaded.import_id, ...counts }, { onSettled: () => onImported(uploaded.import_id) });
      },
    });
  };

  return (
    <>
      <Notice tone="warn">
        <AiBadge /> {t('sim.ldNotice')}
      </Notice>
      <h3>{t('sim.ldComponentsH', { kept: counts.components_kept, total: draft.components.length })}</h3>
      <DataTable columns={componentCols} rows={draft.components} rowKey={(c) => c.external_key} caption={t('sim.ldComponentsCaption')} />
      <h3>{t('sim.ldDepsH', { kept: counts.dependencies_kept, total: draft.dependencies.length })}</h3>
      <DataTable columns={dependencyCols} rows={rows} rowKey={(r) => String(r.index)} empty={t('sim.ldNoDeps')} caption={t('sim.ldDepsCaption')} />
      <label className="checkline">
        <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
        <span>{t('sim.ldReviewed')}</span>
      </label>
      <ErrorPanel error={upload.error} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={!reviewed || busy || counts.components_kept === 0} onClick={submit}>
          {busy ? <Spinner inline label={t('sim.ldUploading')} /> : t('sim.ldUpload')}
        </button>
      </div>
      <p className="muted small">{t('sim.ldImportNote')}</p>
    </>
  );
}

export function LlmDraftPanel({ onImported }: { onImported: (importId: string) => void }) {
  const { can } = useAuth();
  const create = useLlmDraftCreate();
  const [text, setText] = useState('');
  const jobId = create.data?.job_id ?? '';
  const job = useLlmDraftJob(jobId);

  if (!can('POST /api/v1/imports/llm-draft')) return null;

  const data = job.data;
  const running = !!jobId && (!data || data.status === 'queued' || data.status === 'running');
  const draft = data?.status === 'succeeded' && isDraftBatch(data.result?.draft) ? data.result.draft : null;
  const tooShort = text.trim().length < MIN_CHARS;

  return (
    <Card title={<>{t('sim.ldTitle')} <AiBadge /></>}>
      <p className="muted">
        {t('sim.ldIntro')}
      </p>
      <Field label={t('sim.ldFieldLabel')} htmlFor="llm-draft-text" hint={t('sim.ldMinChars', { n: MIN_CHARS })}>
        <textarea id="llm-draft-text" rows={6} maxLength={12000} value={text} onChange={(e) => setText(e.target.value)} disabled={running} />
      </Field>
      <ErrorPanel error={create.error ?? job.error} />
      <div className="form__actions">
        <button type="button" className="btn" disabled={tooShort || running || create.isPending} onClick={() => create.mutate({ text })}>
          {create.isPending ? <Spinner inline label={t('sim.xpQueueing')} /> : draft || data?.status === 'failed' ? t('sim.ldGenerateAgain') : t('sim.ldGenerate')}
        </button>
      </div>
      {running && <Spinner label={t('sim.ldStatus', { s: STATUS_LABEL[data?.status ?? 'queued'] })} />}
      {data?.status === 'failed' && <Notice tone="error">{t('sim.ldFailed')} {localizeErrorText(data.error) ?? data.error?.code ?? t('sim.ldModelError')}</Notice>}
      {draft && <Review key={jobId} jobId={jobId} draft={draft} onImported={onImported} />}
    </Card>
  );
}
