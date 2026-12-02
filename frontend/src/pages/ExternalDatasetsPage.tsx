// Внешние датасеты (V14–V14.6a): реестр загрузок → карантин → проверка и профилирование → находки
// приватности и качества → provenance → рассмотрение двумя независимыми администраторами →
// (V14.6a) допуск к внешнему обучению и feature mapping. Обучение на внешних данных отключено.
// Только операции /api/v1/ml/external-datasets из OpenAPI 0.17.0-working.
// Состояние страницы в адресе: ?asset=<id>&version=<id> (реестр: ?status=&sort=&limit=&offset=).

import { useEffect, useRef, useState, type ChangeEvent, type Ref } from 'react';
import { Link, useSearchParams } from 'react-router';
import { ApiError } from '../api/problem';
import {
  useDetectorRules, useExternalAsset, useExternalJobs, useExternalProfiles, useExternalProvenance, useExternalUpload,
  useExternalVersion, useRecordProvenance, useReprofileExternalVersion, useResolveFinding, useStartExternalValidation,
} from '../api/queries';
import type { ExternalDatasetDetectorRuleRead, ExternalDatasetValidationJobRead, ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, DateTime, EmptyState, Field, Id, KeyValue, Modal, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { DatasetRegistry } from './DatasetRegistry';
import { ReviewCard } from './DatasetReview';
import { InfrastructureReadinessCard } from './InfrastructureReadiness';
import { FeatureMappingCard } from './FeatureMapping';
import { PreparationJobsCard } from './PreparationJobs';
import { ExperimentalTrainingCard } from './ExperimentalTraining';
import { formatNumber, formatPercent } from '../lib/format';
import { HEADER_REQUIREMENTS, initialValidation } from '../lib/datasetValidation';
import {
  allowedDecisions, buildProvenance, checkDatasetFile, checkRationale, DATASET_FORMATS, FINDING_LABEL, formatBytes,
  LAWFUL_BASES, PURPOSES, splitFindings, type Finding, type ProvenanceForm,
} from '../lib/externalDatasets';

type Version = ExternalDatasetVersionRead;
type Column_ = Version['columns'][number];

// ---------- загрузка и открытие ----------
function UploadCard({ onUploaded }: { onUploaded: (id: string) => void }) {
  const { can } = useAuth();
  const upload = useExternalUpload();
  const [file, setFile] = useState<File | null>(null);
  const err = file ? checkDatasetFile(file) : null;
  if (!can('POST /api/v1/ml/external-datasets/uploads')) {
    return <Card title="Загрузка датасета"><Notice tone="warn">У вашей роли нет разрешения на загрузку (backend: ml_external_dataset:upload).</Notice></Card>;
  }
  return (
    <Card title="Загрузка датасета">
      <p className="muted small">Файл помещается в карантин и не используется до проверки. Форматы: {DATASET_FORMATS.join(', ')}.</p>
      <label className="dropzone">
        <Icon name="layers" size={28} />
        <span>{file ? `${file.name} · ${formatBytes(file.size)}` : 'Выберите файл'}</span>
        <input type="file" aria-label="Файл датасета" accept={DATASET_FORMATS.map((f) => `.${f}`).join(',')} onChange={(e: ChangeEvent<HTMLInputElement>) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      {err && <Notice tone="error">{err}</Notice>}
      <ErrorPanel error={upload.error} compact />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={!file || !!err || upload.isPending} onClick={() => file && upload.mutate(file, { onSuccess: (a) => onUploaded(a.id) })}>
          {upload.isPending ? <Spinner inline label="Загрузка…" /> : 'Загрузить в карантин'}
        </button>
      </div>
    </Card>
  );
}

// ---------- карантин ----------
function QuarantineCard({ assetId, titleRef }: { assetId: string; titleRef?: Ref<HTMLHeadingElement> }) {
  const asset = useExternalAsset(assetId);
  const a = asset.data;
  return (
    <Card title="Карантин" titleRef={titleRef} actions={a && <StatusBadge status={a.status} />}>
      {asset.isLoading && <Spinner />}
      <ErrorPanel error={asset.error} onRetry={() => asset.refetch()} />
      {a && (
        <KeyValue items={[
          ['Файл', <strong key="f">{a.original_filename}</strong>],
          ['ID актива', <Id key="i" value={a.id} />],
          ['Формат', a.asset_format.toUpperCase()],
          ['MIME (заявлен / определён)', `${a.declared_media_type ?? '—'} / ${a.detected_media_type}`],
          ['Размер', formatBytes(a.byte_size)],
          ['SHA-256', <Checksum key="c" value={a.sha256} />],
          ['Загружен', <DateTime key="d" value={a.created_at} />],
          ['Загрузил', <span key="u" className="muted small" title="Сервер не передаёт автора загрузки в ExternalDatasetAssetRead">сервер не передаёт</span>],
        ]} />
      )}
    </Card>
  );
}

// ---------- проверка и профилирование ----------
const jobCols: Column<ExternalDatasetValidationJobRead>[] = [
  { key: 'name', header: 'Датасет', render: (j) => <>{j.dataset_name}{j.target_column && <div className="muted small">target: {j.target_column}</div>}{j.based_on_version_id && <div className="muted small">новая версия того же файла</div>}</> },
  { key: 'status', header: 'Статус', render: (j) => <StatusBadge status={j.status} /> },
  { key: 'outcome', header: 'Итог', render: (j) => j.outcome ? <StatusBadge status={j.outcome} /> : '—' },
  { key: 'fail', header: 'Код ошибки', render: (j) => j.failure_code ? <code>{j.failure_code}</code> : '—' },
  { key: 'prof', header: 'Профайлер', render: (j) => <span className="mono small">{j.profiler_version} · ≤{formatNumber(j.max_rows, 0)} строк</span> },
  { key: 'time', header: 'Создано', render: (j) => <DateTime value={j.created_at} /> },
];

function ValidationCard({ assetId, defaultName }: { assetId: string; defaultName: string }) {
  const { can } = useAuth();
  const jobs = useExternalJobs(assetId);
  const start = useStartExternalValidation(assetId);
  const toast = useToast();
  const [name, setName] = useState(defaultName);
  const [target, setTarget] = useState('');
  const [noTarget, setNoTarget] = useState(false);
  const canStart = can('POST /api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs');
  // Первичная проверка файла выполняется один раз; другая target — только новой версией (V14.6a.1).
  const initial = initialValidation(jobs.data);
  const initialDone = initial.done;
  const targetMissing = !target.trim();
  const invalid = !name.trim() || name.length > 200 || target.length > 255 || (targetMissing && !noTarget);
  return (
    <Card title="Проверка и профилирование">
      {initial.rejected && (
        <Notice tone="error">
          <strong>{initial.rejected.reason}.</strong>{initial.rejected.code && <> Код: <code>{initial.rejected.code}</code>.</>} {HEADER_REQUIREMENTS} Исправьте файл и загрузите его заново.
        </Notice>
      )}
      {canStart && initialDone && !initial.rejected && (
        <Notice tone="info">Файл уже проверен. Чтобы профилировать его с другой target-колонкой, откройте версию и нажмите «Новая версия с другой target-колонкой» — файл не загружается повторно.</Notice>
      )}
      {canStart && !initialDone && (
        <div className="form">
          <Field label="Название датасета" htmlFor="ext-name"><input id="ext-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Целевая колонка (target)" htmlFor="ext-target" hint="Точное имя колонки из заголовка файла, например impact_score."><input id="ext-target" value={target} maxLength={255} onChange={(e) => setTarget(e.target.value)} /></Field>
          {targetMissing && (
            <>
              <Notice tone="warn">Без target-колонки версия не будет допущена к обучению (policy.target_not_profiled), и feature mapping для неё создать нельзя.</Notice>
              <label className="check"><input type="checkbox" checked={noTarget} onChange={(e) => setNoTarget(e.target.checked)} /> Запустить проверку без target-колонки</label>
            </>
          )}
          <div className="form__actions">
            <button
              type="button" className="btn btn--primary" disabled={invalid || start.isPending}
              onClick={() => start.mutate({ dataset_name: name.trim(), target_column: targetMissing ? null : target.trim() }, { onSuccess: () => toast('Проверка поставлена в очередь') })}
            >
              {start.isPending ? <Spinner inline label="Запуск…" /> : 'Запустить проверку'}
            </button>
          </div>
        </div>
      )}
      <ErrorPanel error={start.error} compact />
      <DataTable columns={jobCols} rows={jobs.data} rowKey={(j) => j.id} loading={jobs.isLoading} error={jobs.error} onRetry={() => jobs.refetch()} empty="Проверок ещё не было" />
    </Card>
  );
}

// ---------- версии ----------
const versionCols: Column<Version>[] = [
  { key: 'no', header: 'Версия', render: (v) => <strong>v{v.version_no}</strong> },
  { key: 'name', header: 'Название', render: (v) => v.name },
  { key: 'status', header: 'Статус', render: (v) => <StatusBadge status={v.status} /> },
  { key: 'rows', header: 'Строк × колонок', align: 'right', render: (v) => `${formatNumber(v.row_count, 0)} × ${formatNumber(v.column_count, 0)}` },
  { key: 'miss', header: 'Пропуски / дубли', align: 'right', render: (v) => `${formatNumber(v.missing_cell_count, 0)} / ${formatNumber(v.duplicate_row_count, 0)}` },
  { key: 'find', header: 'Находки', align: 'right', render: (v) => v.findings.length },
  { key: 'pol', header: 'Политика', render: (v) => v.policy.approvable ? <StatusBadge status="approvable" /> : <span className="muted small">блокеров: {v.policy.blockers.length}</span> },
  { key: 'at', header: 'Профиль', render: (v) => <DateTime value={v.profiled_at ?? v.created_at} /> },
];

function VersionsCard({ assetId, doneJobs, selected, onSelect }: { assetId: string; doneJobs: number; selected: string; onSelect: (id: string) => void }) {
  const profiles = useExternalProfiles(assetId, doneJobs);
  return (
    <Card title="Версии датасета">
      <DataTable
        columns={versionCols} rows={profiles.data} rowKey={(v) => v.id} loading={profiles.isLoading} error={profiles.error} onRetry={() => profiles.refetch()}
        empty="Версия появится после завершения проверки" onRowClick={(v) => onSelect(v.id)}
      />
      {profiles.data && profiles.data.length > 0 && !selected && <p className="muted small">Выберите версию, чтобы открыть отчёт.</p>}
    </Card>
  );
}

// ---------- находки ----------
function ResolveDialog({ versionId, finding, onClose }: { versionId: string; finding: Finding; onClose: () => void }) {
  const resolve = useResolveFinding(versionId);
  const toast = useToast();
  const options = allowedDecisions(finding);
  const [decision, setDecision] = useState(options[0]);
  const [rationale, setRationale] = useState('');
  const err = rationale ? checkRationale(rationale) : null;
  return (
    <Modal open title={`Решение по находке: ${finding.title ?? FINDING_LABEL[finding.finding_type]}`} onClose={onClose}>
      <div className="form">
        {!finding.acceptable && <Notice tone="warn">Эту находку нельзя принять — допустимо только «ложное срабатывание».</Notice>}
        <Field label="Решение" htmlFor="res-decision">
          <select id="res-decision" value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}>
            {options.map((o) => <option key={o} value={o}>{o === 'accepted' ? 'Принять риск' : 'Ложное срабатывание'}</option>)}
          </select>
        </Field>
        <Field label="Обоснование" htmlFor="res-rationale" error={err ?? undefined} hint="10–2000 символов; решение окончательное для этой версии">
          <textarea id="res-rationale" rows={4} maxLength={2000} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ErrorPanel error={resolve.error} compact />
        <div className="form__actions">
          <button type="button" className="btn" onClick={onClose}>Отмена</button>
          <button
            type="button" className="btn btn--primary" disabled={!decision || !rationale || !!err || resolve.isPending}
            onClick={() => decision && resolve.mutate({ findingId: finding.id, body: { decision, rationale: rationale.trim() } }, { onSuccess: () => { toast('Решение записано'); onClose(); } })}
          >
            Записать решение
          </button>
        </div>
      </div>
    </Modal>
  );
}

function FindingsTable({ title, rows, versionId }: { title: string; rows: Finding[]; versionId: string }) {
  const { can } = useAuth();
  const canResolve = can('POST /api/v1/ml/external-datasets/versions/{version_id}/findings/{finding_id}/resolution');
  const [active, setActive] = useState<Finding | null>(null);
  const cols: Column<Finding>[] = [
    { key: 'sev', header: 'Уровень', render: (f) => <StatusBadge status={f.severity} /> },
    { key: 'type', header: 'Тип', render: (f) => <>{FINDING_LABEL[f.finding_type]}{f.code && <div className="mono small muted">{f.code}</div>}</> },
    { key: 'title', header: 'Описание', render: (f) => f.title ?? '—' },
    { key: 'col', header: 'Колонка', render: (f) => f.column_name ? <code>{f.column_name}</code> : '—' },
    { key: 'n', header: 'Случаев', align: 'right', render: (f) => formatNumber(f.occurrence_count, 0) },
    { key: 'st', header: 'Статус', render: (f) => <>{<StatusBadge status={f.status} />}{f.blocking && <span className="badge badge--error">блокирует</span>}{f.resolution && <div className="muted small">{f.resolution.rationale}</div>}</> },
    { key: 'act', header: '', render: (f) => canResolve && allowedDecisions(f).length > 0 ? <button type="button" className="btn btn--sm" onClick={() => setActive(f)}>Решение</button> : null },
  ];
  return (
    <Card title={title}>
      <DataTable columns={cols} rows={rows} rowKey={(f) => f.id} empty="Находок нет" />
      {!canResolve && rows.some((f) => f.status === 'open') && <p className="muted small">Решения по находкам принимает Admin (ml_external_dataset:approve).</p>}
      {active && <ResolveDialog versionId={versionId} finding={active} onClose={() => setActive(null)} />}
    </Card>
  );
}

// ---------- профиль колонок ----------
const columnCols: Column<Column_>[] = [
  { key: 'n', header: '#', render: (c) => c.ordinal_no },
  { key: 'name', header: 'Колонка', render: (c) => <><code>{c.source_name}</code>{c.normalized_name !== c.source_name && <div className="muted small">{c.normalized_name}</div>}</> },
  { key: 'type', header: 'Тип / роль', render: (c) => `${c.inferred_type} · ${c.column_role}` },
  { key: 'sens', header: 'Чувствительность', render: (c) => c.sensitivity === 'none' ? '—' : <StatusBadge status={c.sensitivity} /> },
  { key: 'miss', header: 'Пропуски', align: 'right', render: (c) => `${formatNumber(c.missing_count, 0)} (${formatPercent(c.missing_ratio, 1, true)})` },
  { key: 'dist', header: 'Различных', align: 'right', render: (c) => `${c.distinct_count_capped ? '≥' : ''}${formatNumber(c.distinct_count_lower_bound, 0)}` },
  { key: 'range', header: 'Вне диапазона', align: 'right', render: (c) => c.expected_min === null && c.expected_max === null ? '—' : formatNumber(c.out_of_range_count, 0) },
];

// ---------- provenance ----------
const EMPTY_PROV: ProvenanceForm = {
  source_owner: '', source_uri: '', lawful_basis: 'no_personal_data', permitted_purposes: ['cyber_risk_modelling'],
  license_or_terms: '', contains_personal_data: false, retention_until: '',
};

function ProvenanceCard({ versionId }: { versionId: string }) {
  const { can } = useAuth();
  const prov = useExternalProvenance(versionId);
  const record = useRecordProvenance(versionId);
  const toast = useToast();
  const [form, setForm] = useState<ProvenanceForm>(EMPTY_PROV);
  const [touched, setTouched] = useState(false);
  const notRecorded = prov.error instanceof ApiError && prov.error.status === 404;
  const built = buildProvenance(form);
  const set = <K extends keyof ProvenanceForm>(k: K, v: ProvenanceForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const err = (k: keyof ProvenanceForm) => (touched ? built.errors[k] : undefined);
  const p = prov.data;

  return (
    <Card title="Происхождение (provenance)">
      {prov.isLoading && <Spinner />}
      {prov.error && !notRecorded && <ErrorPanel error={prov.error} onRetry={() => prov.refetch()} />}
      {p && (
        <KeyValue items={[
          ['Владелец источника', p.source_owner],
          ['URI', p.source_uri ?? '—'],
          ['Правовое основание', LAWFUL_BASES.find(([k]) => k === p.lawful_basis)?.[1] ?? p.lawful_basis],
          ['Цели', p.permitted_purposes.map((x) => PURPOSES.find(([k]) => k === x)?.[1] ?? x).join(', ') || '—'],
          ['Лицензия / условия', p.license_or_terms],
          ['Персональные данные', p.contains_personal_data ? 'да' : 'нет'],
          ['Хранить до', p.retention_until ?? '—'],
          ['Записано', <DateTime key="d" value={p.recorded_at} />],
        ]} />
      )}
      {notRecorded && !can('POST /api/v1/ml/external-datasets/versions/{version_id}/provenance') && <EmptyState>Provenance не записан. Записать может Analyst или Admin.</EmptyState>}
      {notRecorded && can('POST /api/v1/ml/external-datasets/versions/{version_id}/provenance') && (
        <div className="form">
          <Notice tone="info">Provenance записывается один раз и далее не изменяется.</Notice>
          <Field label="Владелец источника" htmlFor="pv-owner" error={err('source_owner')}><input id="pv-owner" value={form.source_owner} maxLength={255} onChange={(e) => set('source_owner', e.target.value)} /></Field>
          <Field label="URI источника (необязательно)" htmlFor="pv-uri" error={err('source_uri')}><input id="pv-uri" value={form.source_uri} maxLength={2048} onChange={(e) => set('source_uri', e.target.value)} /></Field>
          <Field label="Правовое основание" htmlFor="pv-basis">
            <select id="pv-basis" value={form.lawful_basis} onChange={(e) => set('lawful_basis', e.target.value as ProvenanceForm['lawful_basis'])}>
              {LAWFUL_BASES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
          <fieldset className="rows">
            <legend>Разрешённые цели</legend>
            {PURPOSES.map(([k, l]) => (
              <label key={k} className="check">
                <input type="checkbox" checked={form.permitted_purposes.includes(k)} onChange={(e) => set('permitted_purposes', e.target.checked ? [...form.permitted_purposes, k] : form.permitted_purposes.filter((x) => x !== k))} /> {l}
              </label>
            ))}
          </fieldset>
          <Field label="Лицензия или условия использования" htmlFor="pv-terms" error={err('license_or_terms')}><input id="pv-terms" value={form.license_or_terms} maxLength={500} onChange={(e) => set('license_or_terms', e.target.value)} /></Field>
          <label className="check"><input type="checkbox" checked={form.contains_personal_data} onChange={(e) => set('contains_personal_data', e.target.checked)} /> Содержит персональные данные</label>
          <Field label="Хранить до (необязательно)" htmlFor="pv-ret" error={err('retention_until')}><input id="pv-ret" type="date" value={form.retention_until} onChange={(e) => set('retention_until', e.target.value)} /></Field>
          <ErrorPanel error={record.error} compact />
          <div className="form__actions">
            <button
              type="button" className="btn btn--primary" disabled={record.isPending}
              onClick={() => { setTouched(true); if (built.body) record.mutate(built.body, { onSuccess: () => toast('Provenance записан') }); }}
            >
              Записать provenance
            </button>
          </div>
        </div>
      )}
    </Card>
  );
}

// ---------- новая версия с другой target-колонкой (V14.6a.1) ----------
const OP_REPROFILE = 'POST /api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs' as const;
const REPROFILABLE: ReadonlyArray<Version['status']> = ['profiled', 'review_required', 'approved', 'rejected'];

function ReprofileDialog({ v, onClose }: { v: Version; onClose: () => void }) {
  const reprofile = useReprofileExternalVersion(v.id, v.asset_id);
  const toast = useToast();
  const candidates = v.columns.filter((c) => c.source_name !== v.target_column && c.normalized_name !== v.target_column);
  const [name, setName] = useState(v.name);
  const [target, setTarget] = useState('');
  const invalid = !name.trim() || name.length > 200 || !target;
  return (
    <div className="form">
      <Notice tone="info">
        Будет создана новая версия того же файла (без повторной загрузки) с target «{target || '—'}». Версия v{v.version_no} не изменится{v.status === 'approved' ? ' и останется утверждённой' : ''}.
        Новая версия проходит всё заново: проверка и профилирование → находки → provenance → отправка → два независимых одобрения. Решения по находкам, provenance и одобрения не копируются.
      </Notice>
      <Field label="Название датасета" htmlFor="rp-name"><input id="rp-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Target-колонка" htmlFor="rp-target">
        <select id="rp-target" value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">— выберите колонку —</option>
          {candidates.map((c) => <option key={c.ordinal_no} value={c.source_name}>{c.source_name} · {c.inferred_type}</option>)}
        </select>
      </Field>
      <ErrorPanel error={reprofile.error} compact />
      <div className="form__actions">
        <button type="button" className="btn" onClick={onClose}>Отмена</button>
        <button
          type="button" className="btn btn--primary" disabled={invalid || reprofile.isPending}
          onClick={() => reprofile.mutate({ dataset_name: name.trim(), target_column: target }, { onSuccess: () => { toast('Новая версия поставлена на проверку'); onClose(); } })}
        >
          {reprofile.isPending ? <Spinner inline label="Запуск…" /> : 'Создать новую версию'}
        </button>
      </div>
    </div>
  );
}

function VersionDetail({ versionId }: { versionId: string }) {
  const { can } = useAuth();
  const [reprofiling, setReprofiling] = useState(false);
  const version = useExternalVersion(versionId);
  const v = version.data;
  if (version.isLoading) return <Spinner />;
  if (version.error) return <ErrorPanel error={version.error} onRetry={() => version.refetch()} />;
  if (!v) return null;
  const { privacy, quality } = splitFindings(v.findings);
  return (
    <>
      <h2 className="section-title">Версия v{v.version_no} · {v.name}</h2>
      {v.failure_code && <Notice tone="error">Профилирование завершилось ошибкой: <code>{v.failure_code}</code></Notice>}
      {!v.target_column && v.status !== 'failed' && (
        <Notice tone="warn">Версия профилирована без target-колонки: к обучению она не допускается (policy.target_not_profiled). Укажите target в новой версии того же файла.</Notice>
      )}
      {can(OP_REPROFILE) && REPROFILABLE.includes(v.status) && (
        <div className="form__actions">
          <button type="button" className="btn" onClick={() => setReprofiling(true)}>Новая версия с другой target-колонкой</button>
        </div>
      )}
      <Modal open={reprofiling} title={`Новая версия v${v.version_no} с другой target-колонкой`} onClose={() => setReprofiling(false)}>
        {reprofiling && <ReprofileDialog v={v} onClose={() => setReprofiling(false)} />}
      </Modal>
      <div className="grid-2">
        <ReviewCard v={v} />
        <ProvenanceCard versionId={v.id} />
      </div>
      {v.status !== 'failed' && <InfrastructureReadinessCard v={v} />}
      {v.status !== 'failed' && <ExperimentalTrainingCard v={v} />}
      {v.status === 'approved' && <FeatureMappingCard v={v} />}
      {v.status === 'approved' && <PreparationJobsCard v={v} />}
      <FindingsTable title="Находки приватности" rows={privacy} versionId={v.id} />
      <FindingsTable title="Находки качества" rows={quality} versionId={v.id} />
      <Card title="Профиль колонок">
        <DataTable columns={columnCols} rows={v.columns} rowKey={(c) => String(c.ordinal_no)} empty="Колонки не профилированы" />
      </Card>
    </>
  );
}

// ---------- каталог правил ----------
const ruleCols: Column<ExternalDatasetDetectorRuleRead>[] = [
  { key: 'code', header: 'Код', render: (r) => <code>{r.code}</code> },
  { key: 'title', header: 'Правило', render: (r) => r.title },
  { key: 'type', header: 'Тип', render: (r) => (FINDING_LABEL as Record<string, string>)[r.finding_type] ?? r.finding_type },
  { key: 'sev', header: 'Уровень', render: (r) => <StatusBadge status={r.severity} /> },
  { key: 'acc', header: 'Можно принять', render: (r) => (r.acceptable ? 'да' : 'только ложное срабатывание') },
];

function RulesCard() {
  const rules = useDetectorRules();
  return (
    <Card title="Правила детекторов">
      <DataTable columns={ruleCols} rows={rules.data} rowKey={(r) => r.code} loading={rules.isLoading} error={rules.error} onRetry={() => rules.refetch()} empty="Каталог пуст" />
    </Card>
  );
}

// ---------- страница ----------
function AssetView({ assetId, versionId, onVersion, focusHeading }: { assetId: string; versionId: string; onVersion: (id: string) => void; focusHeading: boolean }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  // карточка открыта действием пользователя (клавиатура или мышь) — фокус на её заголовок, а не в body
  useEffect(() => {
    if (focusHeading) headingRef.current?.focus();
  }, [assetId, focusHeading]);
  const asset = useExternalAsset(assetId);
  const jobs = useExternalJobs(assetId);
  const doneJobs = jobs.data?.filter((j) => j.status === 'completed' || j.status === 'error').length ?? 0;
  const defaultName = asset.data?.original_filename.replace(/\.[^.]+$/, '') ?? '';
  return (
    <>
      <div className="grid-2">
        <QuarantineCard assetId={assetId} titleRef={headingRef} />
        {asset.data ? <ValidationCard key={assetId} assetId={assetId} defaultName={defaultName} /> : <Card title="Проверка и профилирование"><Spinner /></Card>}
      </div>
      <VersionsCard assetId={assetId} doneJobs={doneJobs} selected={versionId} onSelect={onVersion} />
      {versionId && <VersionDetail versionId={versionId} />}
    </>
  );
}

export function ExternalDatasetsPage() {
  const [params, setParams] = useSearchParams();
  const assetId = params.get('asset') ?? '';
  const versionId = params.get('version') ?? '';
  // фокус: открытие карточки → её заголовок; закрытие → кнопка строки, с которой открывали
  const [restoreId, setRestoreId] = useState('');
  const prevAsset = useRef(assetId);
  const userOpened = useRef(false);
  const open = (asset: string, version = '') => {
    userOpened.current = true;
    setParams(Object.fromEntries(Object.entries({ asset, version }).filter(([, v]) => v)));
  };
  // карточка закрыта («Все датасеты», «Назад») — запоминаем, какую строку вернуть в фокус
  useEffect(() => {
    if (prevAsset.current && !assetId && userOpened.current) setRestoreId(prevAsset.current);
    prevAsset.current = assetId;
  }, [assetId]);

  return (
    <>
      <PageHeader
        title="Внешние датасеты"
        subtitle="Загрузка в карантин, проверка, приватность, происхождение и утверждение внешних данных"
        actions={assetId ? <Link className="btn" to="/console/risks/datasets">Все датасеты</Link> : undefined}
      />
      <Notice tone="info">
        Здесь только внешние датасеты. Встроенные ML-модели обучены только на синтетических данных, они в разделе «Риски → Синтетическая ML-модель».
        Утверждение датасета обучение не запускает.
      </Notice>
      {assetId ? (
        <AssetView assetId={assetId} versionId={versionId} onVersion={(v) => open(assetId, v)} focusHeading={userOpened.current} />
      ) : (
        <>
          <DatasetRegistry onOpen={(id) => open(id)} restoreFocusId={restoreId} onFocusRestored={() => setRestoreId('')} />
          <div className="grid-2">
            <UploadCard onUploaded={(id) => open(id)} />
            <RulesCard />
          </div>
        </>
      )}
    </>
  );
}
