// Внешние датасеты (V14): загрузка в карантин → проверка и профилирование → находки приватности
// и качества → provenance → политика допуска → версии. Только операции /api/v1/ml/external-datasets
// из OpenAPI 0.13.0-working. Списка загрузок и операции утверждения в контракте нет — эти блоки
// помечены «ожидает Backend». Состояние страницы в адресе: ?asset=<id>&version=<id>.

import { useState, type ChangeEvent } from 'react';
import { Link, useSearchParams } from 'react-router';
import { ApiError } from '../api/problem';
import {
  useDetectorRules, useExternalAsset, useExternalJobs, useExternalProfiles, useExternalProvenance, useExternalUpload,
  useExternalVersion, useRecordProvenance, useResolveFinding, useStartExternalValidation,
} from '../api/queries';
import type { ExternalDatasetDetectorRuleRead, ExternalDatasetValidationJobRead, ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { NotInApi } from '../components/blocks';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, DateTime, EmptyState, Field, Id, KeyValue, Modal, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { formatNumber, formatPercent } from '../lib/format';
import {
  allowedDecisions, BLOCKER_LABEL, buildProvenance, checkDatasetFile, checkRationale, DATASET_FORMATS, FINDING_LABEL, formatBytes,
  LAWFUL_BASES, PURPOSES, splitFindings, UUID_RE, type Finding, type ProvenanceForm,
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

function OpenCard({ onOpen }: { onOpen: (id: string) => void }) {
  const [id, setId] = useState('');
  const ok = UUID_RE.test(id.trim());
  return (
    <Card title="Открыть датасет">
      <Field label="ID актива" htmlFor="ext-open" hint="UUID, полученный при загрузке">
        <input id="ext-open" className="mono" value={id} onChange={(e) => setId(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" />
      </Field>
      <div className="form__actions"><button type="button" className="btn" disabled={!ok} onClick={() => onOpen(id.trim())}>Открыть</button></div>
      <NotInApi title="Список загрузок — ожидает Backend" needs={['GET-список внешних датасетов организации (в OpenAPI 0.13.0 есть только чтение по ID)']} />
    </Card>
  );
}

// ---------- карантин ----------
function QuarantineCard({ assetId }: { assetId: string }) {
  const asset = useExternalAsset(assetId);
  const a = asset.data;
  return (
    <Card title="Карантин" actions={a && <StatusBadge status={a.status} />}>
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
        ]} />
      )}
    </Card>
  );
}

// ---------- проверка и профилирование ----------
const jobCols: Column<ExternalDatasetValidationJobRead>[] = [
  { key: 'name', header: 'Датасет', render: (j) => <>{j.dataset_name}{j.target_column && <div className="muted small">target: {j.target_column}</div>}</> },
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
  const canStart = can('POST /api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs');
  const invalid = !name.trim() || name.length > 200 || target.length > 255;
  return (
    <Card title="Проверка и профилирование">
      {canStart && (
        <div className="form">
          <Field label="Название датасета" htmlFor="ext-name"><input id="ext-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Целевая колонка (необязательно)" htmlFor="ext-target"><input id="ext-target" value={target} maxLength={255} onChange={(e) => setTarget(e.target.value)} /></Field>
          <div className="form__actions">
            <button
              type="button" className="btn btn--primary" disabled={invalid || start.isPending}
              onClick={() => start.mutate({ dataset_name: name.trim(), target_column: target.trim() || null }, { onSuccess: () => toast('Проверка поставлена в очередь') })}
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

// ---------- политика и утверждение ----------
function ApprovalCard({ v }: { v: Version }) {
  return (
    <Card title="Утверждение" actions={<StatusBadge status={v.status} />}>
      <KeyValue items={[
        ['Политика допуска', v.policy.approvable ? <strong key="a">можно утверждать</strong> : 'есть блокеры'],
        ['Пригодность для обучения', v.training_eligible ? 'да' : 'нет'],
        ['Режим', v.dataset_mode],
        ['Детекторы / профайлер', `${v.detector_ruleset ?? '—'} / ${v.profiler_version ?? '—'}`],
        ['Контрольная сумма профиля', <Checksum key="c" value={v.profile_checksum} />],
      ]} />
      {v.policy.blockers.length > 0 && (
        <ul className="na__list">
          {v.policy.blockers.map((b, i) => <li key={`${b.reason}-${i}`}><Icon name="alert" size={14} /> {BLOCKER_LABEL[b.reason] ?? b.reason}{b.finding_id && <span className="muted small"> · находка <Id value={b.finding_id} /></span>}</li>)}
        </ul>
      )}
      <NotInApi title="Утверждение версии — ожидает Backend (V14.5)" needs={['Операция утверждения / отклонения версии внешнего датасета — в OpenAPI 0.13.0 отсутствует']} />
    </Card>
  );
}

function VersionDetail({ versionId }: { versionId: string }) {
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
      <div className="grid-2">
        <ApprovalCard v={v} />
        <ProvenanceCard versionId={v.id} />
      </div>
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
  { key: 'type', header: 'Тип', render: (r) => r.finding_type },
  { key: 'sev', header: 'Уровень', render: (r) => <StatusBadge status={r.severity} /> },
  { key: 'acc', header: 'Можно принять', render: (r) => (r.acceptable ? 'да' : 'только false positive') },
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
function AssetView({ assetId, versionId, onVersion }: { assetId: string; versionId: string; onVersion: (id: string) => void }) {
  const asset = useExternalAsset(assetId);
  const jobs = useExternalJobs(assetId);
  const doneJobs = jobs.data?.filter((j) => j.status === 'completed' || j.status === 'error').length ?? 0;
  const defaultName = asset.data?.original_filename.replace(/\.[^.]+$/, '') ?? '';
  return (
    <>
      <div className="grid-2">
        <QuarantineCard assetId={assetId} />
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
  const open = (asset: string, version = '') => setParams(Object.fromEntries(Object.entries({ asset, version }).filter(([, v]) => v)));

  return (
    <>
      <PageHeader
        title="Внешние датасеты"
        subtitle="Карантин, проверка, приватность и происхождение внешних данных"
        actions={assetId ? <Link className="btn" to="/risks/datasets">Все датасеты</Link> : undefined}
      />
      <Notice tone="info">ML-модели платформы по-прежнему обучаются только на синтетических данных. Внешний датасет проходит карантин и проверку; использование в обучении возможно лишь после утверждения, которое ожидает Backend.</Notice>
      {assetId ? (
        <AssetView assetId={assetId} versionId={versionId} onVersion={(v) => open(assetId, v)} />
      ) : (
        <>
          <div className="grid-2">
            <UploadCard onUploaded={(id) => open(id)} />
            <OpenCard onOpen={(id) => open(id)} />
          </div>
          <RulesCard />
        </>
      )}
    </>
  );
}
