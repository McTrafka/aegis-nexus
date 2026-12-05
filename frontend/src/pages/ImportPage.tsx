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
import { t } from '../i18n/core';

const steps = () => [t('infra.ipStepUpload'), t('infra.ipStepValidate'), t('infra.ipStepPreview'), t('infra.ipStepCreate')];

function Steps({ current }: { current: number }) {
  return (
    <ol className="steps" aria-label={t('infra.ipStepsAria')}>
      {steps().map((s, i) => (
        <li key={s} className={`steps__item ${i < current ? 'steps__item--done' : i === current ? 'steps__item--current' : ''}`} aria-current={i === current ? 'step' : undefined}>
          <span className="steps__dot">{i < current ? <Icon name="check" size={16} /> : i + 1}</span>
          {s}
        </li>
      ))}
    </ol>
  );
}

const issueCols = (): Column<ImportIssue>[] => [
  { key: 'sev', header: t('infra.ipColLevel'), render: (i) => <StatusBadge status={i.severity === 'error' ? 'failed' : i.severity === 'warning' ? 'degraded' : i.severity} /> },
  { key: 'code', header: t('infra.ipColCode'), render: (i) => <code>{i.code}</code> },
  { key: 'msg', header: t('infra.ipColDesc'), render: (i) => <>{i.message}{i.cyclePath.length > 0 && <div className="muted small mono">{t('infra.ipCycle', { path: i.cyclePath.join(' → ') })}</div>}</> },
  { key: 'where', header: t('infra.ipColObject'), render: (i) => <span className="mono small">{i.where || '—'}</span> },
];

function UploadStep({ onUploaded }: { onUploaded: (id: string) => void }) {
  const upload = useImportUpload();
  const { can } = useAuth();
  const [files, setFiles] = useState<File[]>([]);
  const check = checkImportSelection(files.map((f) => f.name));

  if (!can('POST /api/v1/imports')) return <Notice tone="warn">{t('infra.ipNoPermission')}</Notice>;

  return (
    <>
      <p className="muted">{t('infra.ipIntro')} <code>manifest.json</code>, <code>business_services.csv</code>, <code>components.csv</code>, <code>dependencies.csv</code> {t('infra.ipIntroOptional')} <code>service_components.csv</code>, <code>redundancy_groups.csv</code>, <code>provenance.csv</code>.</p>
      <label className="dropzone">
        <Icon name="layers" size={28} />
        <span>{files.length ? files.map((f) => f.name).join(', ') : t('infra.importSelectFiles')}</span>
        <input type="file" multiple accept=".json,.csv,application/json,text/csv" onChange={(e: ChangeEvent<HTMLInputElement>) => setFiles(Array.from(e.target.files ?? []))} />
      </label>
      {files.length > 0 && (check.error ? <Notice tone="error">{check.error}</Notice> : <Notice tone="ok">{t('infra.ipFormatLine', { fmt: check.format?.toUpperCase() ?? '', n: files.length, size: formatNumber(files.reduce((a, f) => a + f.size, 0) / 1024, 1) })}</Notice>)}
      <ErrorPanel error={upload.error} />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={!!check.error || upload.isPending} onClick={() => upload.mutate(files, { onSuccess: (r) => onUploaded(r.import_id) })}>
          {upload.isPending ? <Spinner inline label={t('infra.ipUploading')} /> : t('infra.ipUploadBtn')}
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
        title={t('infra.ipTitle')}
        subtitle={t('infra.ipSubtitle')}
        actions={importId ? <button type="button" className="btn" onClick={() => { validate.reset(); commit.reset(); setImport(null); }}>{t('infra.ipNewImport')}</button> : undefined}
      />
      <Steps current={step} />

      {!importId ? (
        <>
          <Card title={t('infra.ipUploadCard')}>
            <UploadStep onUploaded={(id) => { toast(t('infra.ipFilesUploaded')); setImport(id); }} />
          </Card>
          <LlmDraftPanel onImported={(id) => { toast(t('infra.ipAiLoaded')); setImport(id); }} />
        </>
      ) : preview.isLoading ? (
        <Spinner label={t('infra.ipLoadingImport')} />
      ) : preview.error || !p ? (
        <ErrorPanel error={preview.error} onRetry={() => preview.refetch()} />
      ) : (
        <>
          <div className="kpis">
            <Kpi icon="layers" label={t('infra.importCountComponents')} value={report?.counts.find(([k]) => k === 'components')?.[1] ?? '—'} />
            <Kpi icon="link" label={t('infra.pgDependencies')} tone="steel" value={report?.counts.find(([k]) => k === 'dependencies')?.[1] ?? '—'} />
            <Kpi icon="alert" label={t('infra.ipKpiErrors')} tone="coral" value={report ? report.errors : '—'} hint={report ? undefined : t('infra.ipNotValidated')} />
            <Kpi icon="info" label={t('infra.ipKpiWarnings')} tone="amber" value={report ? report.warnings : '—'} />
          </div>

          <div className="grid-main">
            <Card
              title={t('infra.ipReportTitle')}
              actions={report && <button type="button" className="btn btn--sm" onClick={() => downloadJson({ import_id: p.import_id, content_sha256: p.content_sha256, ...p.validation_report }, `aegis-import-report-${p.import_id}.json`)}><Icon name="arrowRight" size={16} /> {t('infra.ipDownloadReport')}</button>}
            >
              {!report ? (
                <EmptyState>{t('infra.ipNotValidatedYet')}</EmptyState>
              ) : (
                <>
                  <Notice tone={report.status === 'valid' ? 'ok' : 'error'}>
                    {report.status === 'valid' ? t('infra.ipPackageOk') : t('infra.ipPackageInvalid', { n: report.errors })}
                  </Notice>
                  <DataTable columns={issueCols()} rows={report.issues} rowKey={(i, n) => `${i.code}-${n}`} empty={t('infra.ipNoIssues')} caption={t('infra.ipIssuesCaption')} />
                </>
              )}
              <ErrorPanel error={validate.error ?? commit.error} />
              <div className="form__actions">
                {!committedId && can('POST /api/v1/imports/{import_id}/validate') && (
                  <button type="button" className={report ? 'btn' : 'btn btn--primary'} disabled={validate.isPending} onClick={() => validate.mutate(undefined, { onSuccess: (r) => toast(t('infra.ipValidateToast', { status: r.validation_status, n: r.issue_count })) })}>
                    {validate.isPending ? <Spinner inline label={t('infra.mdChecking')} /> : report ? t('infra.ipRevalidate') : t('infra.ipValidate')}
                  </button>
                )}
                {!committedId && report?.status === 'valid' && can('POST /api/v1/imports/{import_id}/commit') && (
                  <button type="button" className="btn btn--primary" disabled={commit.isPending} onClick={() => setConfirm(true)}>{t('infra.ipCreateDraft')}</button>
                )}
              </div>
              {committedId && (
                <Notice tone="ok">
                  {t('infra.ipDraftCreated')} <Link to={`/console/infrastructure/models/${committedId}`}>{t('infra.ipOpenModel')}</Link>
                </Notice>
              )}
            </Card>

            <Card title={t('infra.ipPackageCard')}>
              <KeyValue
                items={[
                  ['Import ID', <Id value={p.import_id} />],
                  [t('infra.mpStatus'), <StatusBadge status={p.status} />],
                  [t('infra.ipFormat'), p.format.toUpperCase()],
                  [t('infra.ipFile'), p.original_filename],
                  [t('infra.ipSize'), t('infra.ipSizeValue', { v: formatNumber(p.size_bytes / 1024, 1) })],
                  ['SHA-256', <Checksum value={p.content_sha256} />],
                  [t('infra.ipSchemaVersion'), report?.schemaVersion ?? '—'],
                  ...(report?.counts ?? []).map(([k, v]) => [countLabel(k), v] as [string, number]),
                ]}
              />
            </Card>
          </div>
        </>
      )}

      <ConfirmDialog
        open={confirm}
        title={t('infra.ipConfirmTitle')}
        busy={commit.isPending}
        confirmLabel={t('infra.ipConfirmCreate')}
        onCancel={() => setConfirm(false)}
        onConfirm={() => commit.mutate(undefined, { onSuccess: () => toast(t('infra.ipDraftToast')), onSettled: () => setConfirm(false) })}
      >
        <p>{t('infra.ipConfirmBody')}</p>
      </ConfirmDialog>
    </>
  );
}
