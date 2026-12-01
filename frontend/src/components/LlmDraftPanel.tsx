// Экспериментальный AI-черновик графа из текстового описания (локальная модель, Ollama).
// Результат визуально отделён от детерминированных данных: метка «AI», все элементы
// derived/unverified. Автоимпорта нет: человек проверяет каждую связь, подтверждает проверку,
// и только тогда пакет уходит в обычный импорт (загрузка → проверка → предпросмотр → commit).

import { useMemo, useState } from 'react';
import { useImportUpload, useLlmDraftAccept, useLlmDraftCreate, useLlmDraftJob } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from './DataTable';
import { ErrorPanel } from './ErrorPanel';
import { Card, Field, Notice, Spinner } from './ui';
import {
  applyEdit, dependencyActive, draftToFile, editCounts, emptyEdit, isDraftBatch, toggle,
  type DraftBatch, type DraftComponent, type DraftEdit,
} from '../lib/llmDraft';

const MIN_CHARS = 20;
const STATUS_LABEL: Record<string, string> = { queued: 'в очереди', running: 'модель работает (обычно 1–2 минуты)', succeeded: 'готово', failed: 'ошибка' };

function AiBadge() {
  return <span className="badge badge--warn" title="Сгенерировано моделью, не проверено">AI · не проверено</span>;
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
    { key: 'keep', header: 'Оставить', render: (c) => (
      <input type="checkbox" aria-label={`Оставить компонент ${c.name}`} checked={!edit.removedComponents.has(c.external_key)}
        onChange={() => { setReviewed(false); setEdit((e) => ({ ...e, removedComponents: toggle(e.removedComponents, c.external_key) })); }} />
    ) },
    { key: 'name', header: 'Компонент', render: (c) => c.name },
    { key: 'type', header: 'Тип', render: (c) => c.component_type },
    { key: 'crit', header: 'Критичность', render: (c) => c.criticality },
  ];

  const rows = draft.dependencies.map((dep, index) => ({ dep, index }));
  type Row = (typeof rows)[number];
  const dependencyCols: Column<Row>[] = [
    { key: 'keep', header: 'Оставить', render: ({ dep, index }) => (
      <input type="checkbox" aria-label="Оставить связь" checked={dependencyActive(dep, index, edit)}
        disabled={edit.removedComponents.has(dep.provider_id) || edit.removedComponents.has(dep.dependent_id)}
        onChange={() => { setReviewed(false); setEdit((e) => ({ ...e, removedDependencies: toggle(e.removedDependencies, index) })); }} />
    ) },
    { key: 'link', header: 'Поставщик → зависимый', render: ({ dep, index }) => {
      const reversed = edit.reversedDependencies.has(index);
      const from = reversed ? dep.dependent_id : dep.provider_id;
      const to = reversed ? dep.provider_id : dep.dependent_id;
      return <>{names[from] ?? from} → {names[to] ?? to}{reversed && <span className="muted small"> (направление изменено)</span>}</>;
    } },
    { key: 'type', header: 'Тип', render: ({ dep }) => dep.dependency_type },
    { key: 'flip', header: '', render: ({ index }) => (
      <button type="button" className="btn btn--sm" onClick={() => { setReviewed(false); setEdit((e) => ({ ...e, reversedDependencies: toggle(e.reversedDependencies, index) })); }}>
        Развернуть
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
        <AiBadge /> Черновик построен моделью по тексту. Связи надёжны слабо: на синтетических тестах полнота зависимостей около 46%,
        часть стрелок развёрнута. Проверьте каждую связь, лишнее уберите, неверное направление разверните.
      </Notice>
      <h3>Компоненты ({counts.components_kept} из {draft.components.length})</h3>
      <DataTable columns={componentCols} rows={draft.components} rowKey={(c) => c.external_key} caption="Компоненты AI-черновика" />
      <h3>Зависимости ({counts.dependencies_kept} из {draft.dependencies.length})</h3>
      <DataTable columns={dependencyCols} rows={rows} rowKey={(r) => String(r.index)} empty="Модель не нашла зависимостей" caption="Зависимости AI-черновика" />
      <label className="checkline">
        <input type="checkbox" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} />
        <span>Я проверил компоненты и направление каждой связи</span>
      </label>
      <ErrorPanel error={upload.error} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={!reviewed || busy || counts.components_kept === 0} onClick={submit}>
          {busy ? <Spinner inline label="Загрузка…" /> : 'Загрузить как импорт'}
        </button>
      </div>
      <p className="muted small">Пакет попадёт в обычный импорт: дальше проверка, предпросмотр и создание черновика модели. Модель не создаётся автоматически.</p>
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
    <Card title={<>Черновик из текста <AiBadge /></>}>
      <p className="muted">
        Экспериментально. Опишите инфраструктуру словами: локальная модель предложит компоненты и зависимости. Данные не покидают контур.
        Если функция выключена на сервере, запрос вернёт ошибку 503.
      </p>
      <Field label="Описание инфраструктуры" htmlFor="llm-draft-text" hint={`Не короче ${MIN_CHARS} символов`}>
        <textarea id="llm-draft-text" rows={6} maxLength={12000} value={text} onChange={(e) => setText(e.target.value)} disabled={running} />
      </Field>
      <ErrorPanel error={create.error ?? job.error} />
      <div className="form__actions">
        <button type="button" className="btn" disabled={tooShort || running || create.isPending} onClick={() => create.mutate({ text })}>
          {create.isPending ? <Spinner inline label="Постановка в очередь…" /> : draft || data?.status === 'failed' ? 'Сгенерировать заново' : 'Сгенерировать черновик'}
        </button>
      </div>
      {running && <Spinner label={`Статус: ${STATUS_LABEL[data?.status ?? 'queued']}`} />}
      {data?.status === 'failed' && <Notice tone="error">Не удалось построить черновик: {data.error?.detail ?? data.error?.code ?? 'ошибка модели'}</Notice>}
      {draft && <Review key={jobId} jobId={jobId} draft={draft} onImported={onImported} />}
    </Card>
  );
}
