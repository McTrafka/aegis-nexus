// Защитные контроли и Control Sets (ТЗ 5.6).
// API: создание и публикация мер и наборов, чтение меры по ID; списка мер в API нет, список — только опубликованных наборов
// Control Sets. Списка защитных контролей нет (ожидает Backend) — контроли этой сессии и найденные
// по ID собираются в локальный справочник страницы для эффектов набора.

import { useMemo, useState } from 'react';
import { api } from '../api/client';
import { useComponents, useControlSets, useCreateControlSet, useCreateProtectiveControl, useDependencies, useModels, useProtectiveControls } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { ControlEffectCreate, ControlSetRead, ProtectiveControlRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, DateTime, Field, Id, Modal, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { buildControlSet, type EffectRow } from '../lib/editors';
import { DraftCard, type Draft } from './SimulationEditors';

const PARAMS: Array<[ControlEffectCreate['parameter_name'], string]> = [
  ['failure_probability_multiplier', 'Вероятность отказа ×'],
  ['propagation_probability_multiplier', 'Вероятность распространения ×'],
  ['recovery_time_multiplier', 'Время восстановления ×'],
];

function ControlEditor({ onCreated }: { onCreated: (c: ProtectiveControlRead, etag: string | null) => void }) {
  const create = useCreateProtectiveControl();
  const [name, setName] = useState('');
  const [type, setType] = useState('');
  const [description, setDescription] = useState('');
  const invalid = !name.trim() || name.length > 200 || !type.trim() || type.length > 100 || description.length > 2000;
  return (
    <div className="form">
      <Field label="Название" htmlFor="pc-name"><input id="pc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Тип контроля" htmlFor="pc-type" hint="например: endpoint, backup, network, identity"><input id="pc-type" value={type} maxLength={100} onChange={(e) => setType(e.target.value)} /></Field>
      <Field label="Описание (необязательно)" htmlFor="pc-desc"><textarea id="pc-desc" rows={3} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
      <ErrorPanel error={create.error} compact />
      <div className="form__actions">
        <button
          type="button"
          className="btn btn--primary"
          disabled={invalid || create.isPending}
          onClick={() => create.mutate({ name: name.trim(), control_type: type.trim(), description: description.trim() || null }, { onSuccess: (r) => onCreated(r.data, r.etag) })}
        >
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать draft'}
        </button>
      </div>
    </div>
  );
}

function ControlLookup({ onFound }: { onFound: (c: ProtectiveControlRead) => void }) {
  const [id, setId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id.trim());
  return (
    <div className="toolbar">
      <label htmlFor="pc-lookup">Найти контроль по ID</label>
      <input id="pc-lookup" className="mono" placeholder="protective_control_id" value={id} onChange={(e) => setId(e.target.value)} size={38} />
      <button
        type="button"
        className="btn btn--sm"
        disabled={!valid || busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            onFound(await api.protectiveControls.get(id.trim()));
            setId('');
          } catch (e) {
            setError(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? <Spinner inline label="" /> : 'Найти'}
      </button>
      {error ? <ErrorPanel error={error} compact /> : null}
    </div>
  );
}

function ControlSetEditor({ controls, onCreated }: { controls: ProtectiveControlRead[]; onCreated: (c: ControlSetRead, etag: string | null) => void }) {
  const models = useModels();
  const published = (models.data?.items ?? []).filter((m) => m.status === 'published');
  const [modelId, setModelId] = useState('');
  const comps = useComponents(modelId);
  const deps = useDependencies(modelId);
  const create = useCreateControlSet();
  const [name, setName] = useState('');
  const [rows, setRows] = useState<EffectRow[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const publishedControls = controls.filter((c) => c.status === 'published');
  const compName = useMemo(() => new Map((comps.data?.items ?? []).map((c) => [c.id, c.name] as const)), [comps.data]);
  const upd = (i: number, patch: Partial<EffectRow>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const blank = (): EffectRow => ({ control_id: publishedControls[0]?.id ?? '', target_type: 'component', target_id: '', parameter_name: 'failure_probability_multiplier', multiplier: '0.5' });

  return (
    <div className="form">
      <div className="form--grid">
        <Field label="Модель (published)" htmlFor="cs-model">
          <select id="cs-model" value={modelId} onChange={(e) => { setModelId(e.target.value); setRows([]); }}>
            <option value="">— выберите —</option>
            {published.map((m) => <option key={m.id} value={m.id}>{m.name} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label="Название набора" htmlFor="cs-name"><input id="cs-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /></Field>
      </div>
      {!publishedControls.length && <Notice tone="warn">Нет опубликованных защитных контролей в справочнике страницы. Создайте и опубликуйте контроль или найдите его по ID — эффект может ссылаться только на опубликованный контроль.</Notice>}
      {modelId && (comps.isLoading || deps.isLoading) && <Spinner label="Состав модели…" />}
      {modelId && !comps.isLoading && !deps.isLoading && (
        <fieldset className="rows">
          <legend>Эффекты</legend>
          {rows.map((r, i) => (
            <div className="rows__block" key={i}>
              <div className="rows__row">
                <select aria-label={`Контроль эффекта ${i + 1}`} value={r.control_id} onChange={(e) => upd(i, { control_id: e.target.value })}>
                  <option value="">контроль</option>
                  {publishedControls.map((c) => <option key={c.id} value={c.id}>{c.name} · v{c.version_no}</option>)}
                </select>
                <select aria-label={`Тип цели ${i + 1}`} value={r.target_type} onChange={(e) => upd(i, { target_type: e.target.value as EffectRow['target_type'], target_id: '' })}>
                  <option value="component">компонент</option>
                  <option value="dependency">зависимость</option>
                  <option value="redundancy_group">группа резервирования</option>
                </select>
                <select aria-label={`Параметр эффекта ${i + 1}`} value={r.parameter_name} onChange={(e) => upd(i, { parameter_name: e.target.value as EffectRow['parameter_name'] })}>
                  {PARAMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
                <input aria-label={`Множитель ${i + 1}`} inputMode="decimal" value={r.multiplier} onChange={(e) => upd(i, { multiplier: e.target.value })} placeholder="0…10" />
                <button type="button" className="icon-btn" aria-label={`Удалить эффект ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>✕</button>
              </div>
              <div className="rows__row rows__row--wide">
                <span className="muted small">Цель</span>
                {r.target_type === 'component' ? (
                  <select aria-label={`Цель эффекта ${i + 1}`} value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })}>
                    <option value="">компонент</option>
                    {(comps.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.external_key})</option>)}
                  </select>
                ) : r.target_type === 'dependency' ? (
                  <select aria-label={`Цель эффекта ${i + 1}`} value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })}>
                    <option value="">зависимость</option>
                    {(deps.data?.items ?? []).map((d) => <option key={d.id} value={d.id}>{compName.get(d.provider_id) ?? '?'} → {compName.get(d.dependent_id) ?? '?'} · {d.dependency_type}</option>)}
                  </select>
                ) : (
                  <input aria-label={`Цель эффекта ${i + 1}`} className="mono" placeholder="redundancy_group_id (списка групп в API нет)" value={r.target_id} onChange={(e) => upd(i, { target_id: e.target.value })} />
                )}
              </div>
            </div>
          ))}
          <button type="button" className="btn btn--sm btn--ghost" disabled={!publishedControls.length} onClick={() => setRows([...rows, blank()])}><Icon name="plus" size={16} /> Эффект</button>
        </fieldset>
      )}
      {errors.length > 0 && <Notice tone="error"><ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul></Notice>}
      <ErrorPanel error={comps.error ?? deps.error ?? create.error} compact />
      <div className="form__actions">
        <button
          type="button"
          className="btn btn--primary"
          disabled={create.isPending || !modelId}
          onClick={() => {
            const { body, errors: e } = buildControlSet(modelId, name, rows);
            setErrors(e);
            if (body) create.mutate(body, { onSuccess: (r) => onCreated(r.data, r.etag) });
          }}
        >
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать draft'}
        </button>
      </div>
    </div>
  );
}

/** Типы мер защиты (control_type — свободная строка; известные значения переводятся). */
const CONTROL_TYPE_LABEL: Record<string, string> = {
  preventive: 'предупреждающая',
  detective: 'обнаруживающая',
  corrective: 'восстанавливающая',
  compensating: 'компенсирующая',
  deterrent: 'сдерживающая',
};

export function ControlsPage() {
  const q = useControlSets();
  const labels = useLabels();
  const { can } = useAuth();
  const [dialog, setDialog] = useState<'control' | 'set' | null>(null);
  const [sessionControls, setControls] = useState<ProtectiveControlRead[]>([]);
  const published = useProtectiveControls(can('GET /api/v1/protective-controls'));
  // опубликованные с сервера (0.22.0) + созданные или найденные в этом сеансе (в т.ч. черновики)
  const controls = useMemo(() => {
    const seen = new Set(sessionControls.map((c) => c.id));
    return [...sessionControls, ...(published.data?.items ?? []).filter((c) => !seen.has(c.id))];
  }, [sessionControls, published.data]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const upsertControl = (c: ProtectiveControlRead) => setControls((x) => [c, ...x.filter((y) => y.id !== c.id)]);
  const upsertDraft = (d: Draft) => {
    setDrafts((x) => [d, ...x.filter((y) => y.id !== d.id)]);
    if (d.kind === 'control') setControls((x) => x.map((c) => (c.id === d.id ? { ...c, status: d.status, checksum: d.checksum } : c)));
  };

  const ctrlCols: Column<ProtectiveControlRead>[] = [
    { key: 'n', header: 'Мера', render: (c) => c.name },
    { key: 't', header: 'Тип', render: (c) => CONTROL_TYPE_LABEL[c.control_type] ?? c.control_type },
    { key: 'v', header: 'Версия', render: (c) => `v${c.version_no}` },
    { key: 's', header: 'Статус', render: (c) => <StatusBadge status={c.status} /> },
    { key: 'd', header: 'Описание', render: (c) => c.description ?? '—' },
    { key: 'id', header: 'ID', render: (c) => <Id value={c.id} /> },
  ];
  const setCols: Column<ControlSetRead>[] = [
    { key: 'name', header: 'Набор мер', render: (x) => x.name },
    { key: 'v', header: 'Версия', render: (x) => `v${x.version_no}` },
    { key: 'status', header: 'Статус', render: (x) => <StatusBadge status={x.status} /> },
    { key: 'eff', header: 'Эффектов', align: 'right', render: (x) => x.effect_count },
    { key: 'model', header: 'Модель', render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: 'Checksum', render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'ID', render: (x) => <Id value={x.id} /> },
    { key: 'pub', header: 'Опубликован', render: (x) => <DateTime value={x.published_at} /> },
  ];

  return (
    <>
      <PageHeader
        title="Меры защиты"
        subtitle="Меры защиты и наборы мер: какие активы и связи они защищают; набор применяется в запуске «с мерами»"
        actions={
          <>
            {can('POST /api/v1/protective-controls') && <button type="button" className="btn" onClick={() => setDialog('control')}><Icon name="plus" /> Новая мера</button>}
            {can('POST /api/v1/control-sets') && <button type="button" className="btn btn--primary" onClick={() => setDialog('set')}><Icon name="plus" /> Новый набор мер</button>}
          </>
        }
      />

      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsertDraft} note={d.kind === 'control' ? 'Набор мер может ссылаться только на опубликованную меру.' : undefined} />)}

      <Card title="Меры защиты">
        <DataTable columns={ctrlCols} rows={controls} rowKey={(c) => c.id} loading={published.isLoading} error={published.error} onRetry={() => published.refetch()} empty="Опубликованных мер нет — создайте меру" caption="Меры защиты" />
        <p className="small muted">Показаны опубликованные меры и черновики, созданные в этом сеансе. Черновик другой сессии можно найти по ID.</p>
        <ControlLookup onFound={upsertControl} />
      </Card>

      <Card title="Опубликованные наборы мер">
        <DataTable columns={setCols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty="Наборов мер нет" />
      </Card>

      <Modal open={dialog === 'control'} title="Новая мера защиты (черновик)" onClose={() => setDialog(null)}>
        <ControlEditor
          onCreated={(c, etag) => {
            setDialog(null);
            upsertControl(c);
            upsertDraft({ kind: 'control', id: c.id, name: c.name, version: c.version_no, status: c.status, checksum: c.checksum, etag });
          }}
        />
      </Modal>
      <Modal open={dialog === 'set'} title="Новый набор мер (черновик)" onClose={() => setDialog(null)}>
        <ControlSetEditor
          controls={controls}
          onCreated={(c, etag) => {
            setDialog(null);
            upsertDraft({ kind: 'control_set', id: c.id, name: c.name, version: c.version_no, status: c.status, checksum: c.checksum, etag });
          }}
        />
      </Modal>
    </>
  );
}
