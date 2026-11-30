// Импорт инфраструктуры (ТЗ 5.3): загрузка JSON / CSV-пакета → проверка → предпросмотр
// отчёта → создание draft-модели. Только операции /api/v1/imports из OpenAPI.
// Дополнительно: экспериментальный AI-черновик из текста (/imports/llm-draft) с обязательной проверкой человеком.
// Импорт можно продолжить по ссылке ?import=<import_id>.

import { useMemo, useState, type ChangeEvent } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useImportCommit, useImportPreview, useImportUpload, useImportValidate } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { Kpi } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, ConfirmDialog, EmptyState, Id, KeyValue, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { LlmDraftPanel } from '../components/LlmDraftPanel';
import { useToast } from '../components/Toast';
import { downloadJson } from '../lib/download';
import { formatNumber } from '../lib/format';
import { checkImportSelection, countLabel, normalizeImportReport, type ImportIssue } from '../lib/importReport';

const STEPS = ['Загрузка', 'Проверка', 'Предпросмотр', 'Создание модели'];

function Steps({ current }: { current: number }) {
  return (
    <ol className="steps" aria-label="Этапы импорта">
      {STEPS.map((s, i) => (
        <li key={s} className={`steps__item ${i < current ? 'steps__item--done' : i === current ? 'steps__item--current' : ''}`} aria-current={i === current ? 'step' : undefined}>
          <span className="steps__dot">{i < current ? <Icon name="check" size={16} /> : i + 1}</span>
          {s}
        </li>
      ))}
    </ol>
  );
}

const issueCols: Column<ImportIssue>[] = [
  { key: 'sev', header: 'Уровень', render: (i) => <StatusBadge status={i.severity === 'error' ? 'failed' : i.severity === 'warning' ? 'degraded' : i.severity} /> },
  { key: 'code', header: 'Код', render: (i) => <code>{i.code}</code> },
  { key: 'msg', header: 'Описание', render: (i) => <>{i.message}{i.cyclePath.length > 0 && <div className="muted small mono">цикл: {i.cyclePath.join(' → ')}</div>}</> },
  { key: 'where', header: 'Объект', render: (i) => <span className="mono small">{i.where || '—'}</span> },
];

function UploadStep({ onUploaded }: { onUploaded: (id: string) => void }) {
  const upload = useImportUpload();
  const { can } = useAuth();
  const [files, setFiles] = useState<File[]>([]);
  const check = checkImportSelection(files.map((f) => f.name));

  if (!can('POST /api/v1/imports')) return <Notice tone="warn">У вашей роли нет разрешения на загрузку импорта (backend: import:upload).</Notice>;

  return (
    <>
      <p className="muted">Один JSON-файл инфраструктуры или CSV-пакет: <code>manifest.json</code>, <code>business_services.csv</code>, <code>components.csv</code>, <code>dependencies.csv</code> и, при необходимости, <code>service_components.csv</code>, <code>redundancy_groups.csv</code>, <code>provenance.csv</code>.</p>
      <label className="dropzone">
        <Icon name="layers" size={28} />
        <span>{files.length ? files.map((f) => f.name).join(', ') : 'Выберите файлы'}</span>
        <input type="file" multiple accept=".json,.csv,application/json,text/csv" onChange={(e: ChangeEvent<HTMLInputElement>) => setFiles(Array.from(e.target.files ?? []))} />
      </label>
      {files.length > 0 && (check.error ? <Notice tone="error">{check.error}</Notice> : <Notice tone="ok">Формат: {check.format?.toUpperCase()} · файлов: {files.length} · {formatNumber(files.reduce((a, f) => a + f.size, 0) / 1024, 1)} КБ</Notice>)}
      <ErrorPanel error={upload.error} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={!!check.error || upload.isPending} onClick={() => upload.mutate(files, { onSuccess: (r) => onUploaded(r.import_id) })}>
          {upload.isPending ? <Spinner inline label="Загрузка…" /> : 'Загрузить'}
        </button>
      </div>
    </>
  );
}

export function ImportPage() {
  const [params, setParams] = useSearchParams();
  const importId = params.get('import') ?? '';
  const preview = useImportPreview(importId);
  const validate = useImportValidate(importId);
  const commit = useImportCommit(importId);
  const { can } = useAuth();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);

  const p = preview.data;
  const report = useMemo(() => normalizeImportReport(p?.validation_report), [p]);
  const committedId = commit.data?.model_id ?? p?.committed_model_id ?? null;
  const step = !importId ? 0 : committedId ? 4 : !report ? 1 : report.status === 'valid' ? 3 : 2;

  const setImport = (id: string | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set('import', id);
    else next.delete('import');
    setParams(next, { replace: false });
  };

  return (
    <>
      <PageHeader
        title="Импорт инфраструктуры"
        subtitle="JSON или CSV-пакет → проверка → предпросмотр → черновик модели"
        actions={importId ? <button type="button" className="btn" onClick={() => { validate.reset(); commit.reset(); setImport(null); }}>Новый импорт</button> : undefined}
      />
      <Steps current={step} />

      {!importId ? (
        <>
          <Card title="Загрузка файлов">
            <UploadStep onUploaded={(id) => { toast('Файлы загружены'); setImport(id); }} />
          </Card>
          <LlmDraftPanel onImported={(id) => { toast('Проверенный AI-черновик загружен как импорт'); setImport(id); }} />
        </>
      ) : preview.isLoading ? (
        <Spinner label="Загрузка импорта…" />
      ) : preview.error || !p ? (
        <ErrorPanel error={preview.error} onRetry={() => preview.refetch()} />
      ) : (
        <>
          <div className="kpis">
            <Kpi icon="layers" label="Компоненты" value={report?.counts.find(([k]) => k === 'components')?.[1] ?? '—'} />
            <Kpi icon="link" label="Зависимости" tone="steel" value={report?.counts.find(([k]) => k === 'dependencies')?.[1] ?? '—'} />
            <Kpi icon="alert" label="Ошибки" tone="coral" value={report ? report.errors : '—'} hint={report ? undefined : 'проверка не запускалась'} />
            <Kpi icon="info" label="Предупреждения" tone="amber" value={report ? report.warnings : '—'} />
          </div>

          <div className="grid-main">
            <Card
              title="Отчёт проверки"
              actions={report && <button type="button" className="btn btn--sm" onClick={() => downloadJson({ import_id: p.import_id, content_sha256: p.content_sha256, ...p.validation_report }, `aegis-import-report-${p.import_id}.json`)}><Icon name="arrowRight" size={16} /> Скачать отчёт</button>}
            >
              {!report ? (
                <EmptyState>Проверка ещё не выполнялась</EmptyState>
              ) : (
                <>
                  <Notice tone={report.status === 'valid' ? 'ok' : 'error'}>
                    {report.status === 'valid' ? 'Пакет без ошибок — можно создать черновик модели.' : `Пакет невалиден: ошибок ${report.errors}. Исправьте файлы и загрузите заново.`}
                  </Notice>
                  <DataTable columns={issueCols} rows={report.issues} rowKey={(i, n) => `${i.code}-${n}`} empty="Замечаний нет" caption="Замечания проверки" />
                </>
              )}
              <ErrorPanel error={validate.error ?? commit.error} />
              <div className="form__actions">
                {!committedId && can('POST /api/v1/imports/{import_id}/validate') && (
                  <button type="button" className={report ? 'btn' : 'btn btn--primary'} disabled={validate.isPending} onClick={() => validate.mutate(undefined, { onSuccess: (r) => toast(`Проверка: ${r.validation_status}, замечаний ${r.issue_count}`) })}>
                    {validate.isPending ? <Spinner inline label="Проверка…" /> : report ? 'Проверить повторно' : 'Проверить'}
                  </button>
                )}
                {!committedId && report?.status === 'valid' && can('POST /api/v1/imports/{import_id}/commit') && (
                  <button type="button" className="btn btn--primary" disabled={commit.isPending} onClick={() => setConfirm(true)}>Создать черновик модели</button>
                )}
              </div>
              {committedId && (
                <Notice tone="ok">
                  Draft-модель создана. <Link to={`/console/infrastructure/models/${committedId}`}>Открыть модель</Link>
                </Notice>
              )}
            </Card>

            <Card title="Пакет">
              <KeyValue
                items={[
                  ['Import ID', <Id value={p.import_id} />],
                  ['Статус', <StatusBadge status={p.status} />],
                  ['Формат', p.format.toUpperCase()],
                  ['Файл', p.original_filename],
                  ['Размер', `${formatNumber(p.size_bytes / 1024, 1)} КБ`],
                  ['SHA-256', <Checksum value={p.content_sha256} />],
                  ['Версия схемы', report?.schemaVersion ?? '—'],
                  ...(report?.counts ?? []).map(([k, v]) => [countLabel(k), v] as [string, number]),
                ]}
              />
            </Card>
          </div>
        </>
      )}

      <ConfirmDialog
        open={confirm}
        title="Создать черновик модели из импорта?"
        busy={commit.isPending}
        confirmLabel="Создать"
        onCancel={() => setConfirm(false)}
        onConfirm={() => commit.mutate(undefined, { onSuccess: () => toast('Draft-модель создана'), onSettled: () => setConfirm(false) })}
      >
        <p>Компоненты, зависимости и сервисы из пакета будут записаны в новую модель в статусе draft. Публикация — отдельным шагом.</p>
      </ConfirmDialog>
    </>
  );
}
