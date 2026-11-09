// Редакторы сценария и parameter set (ТЗ 5.4, 5.5). Только поля ScenarioCreate / ParameterSetCreate.
//
// Ограничение API: GET /scenarios и GET /parameter-sets возвращают только опубликованные версии,
// а GET отдельной draft-версии нет. Поэтому созданный draft показывается в карточке на странице
// до публикации или перезагрузки — дальше он доступен только после публикации (ожидает Backend).

import { useMemo, useState } from 'react';
import { useComponents, useCreateParameterSet, useCreateScenario, useModels, usePublishControlSet, usePublishParameterSet, usePublishProtectiveControl, usePublishScenario } from '../api/queries';
import type { ParameterSetRead, ScenarioVersionRead } from '../api/types';
import { buildParameterSet, buildScenario, type CcRow, type RecRow, type SeedRow } from '../lib/editors';
import { useAuth } from '../auth/AuthProvider';
import type { Operation } from '../auth/rbac';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { Card, Checksum, Field, Id, KeyValue, Notice, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';

function Errors({ list }: { list: string[] }) {
  if (!list.length) return null;
  return (
    <Notice tone="error">
      <ul>{list.map((e) => <li key={e}>{e}</li>)}</ul>
    </Notice>
  );
}

export function ScenarioEditor({ onCreated }: { onCreated: (v: ScenarioVersionRead, etag: string | null) => void }) {
  const models = useModels();
  const published = (models.data?.items ?? []).filter((m) => m.status === 'published');
  const [modelId, setModelId] = useState('');
  const comps = useComponents(modelId);
  const create = useCreateScenario();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [seeds, setSeeds] = useState<SeedRow[]>([{ component_id: '', initial_state: 'failed', start_step: '0', p: '' }]);
  const [recs, setRecs] = useState<RecRow[]>([]);
  const [ccs, setCcs] = useState<CcRow[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const components = comps.data?.items ?? [];
  const options = useMemo(() => components.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.external_key})</option>), [components]);

  const upd = <T,>(list: T[], set: (v: T[]) => void, i: number, patch: Partial<T>) => set(list.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  const submit = () => {
    const { body, errors: e } = buildScenario(name, description, modelId, seeds, recs, ccs);
    setErrors(e);
    if (body) create.mutate(body, { onSuccess: (r) => onCreated(r.data, r.etag) });
  };

  return (
    <div className="form">
      <div className="form--grid">
        <Field label="Модель (published)" htmlFor="sc-model" hint={!models.isLoading && !published.length ? 'Нет опубликованных моделей' : undefined}>
          <select id="sc-model" value={modelId} onChange={(e) => { setModelId(e.target.value); setSeeds([{ component_id: '', initial_state: 'failed', start_step: '0', p: '' }]); setRecs([]); setCcs([]); }}>
            <option value="">— выберите —</option>
            {published.map((m) => <option key={m.id} value={m.id}>{m.name} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label="Название" htmlFor="sc-name">
          <input id="sc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="form__full">
          <Field label="Описание (необязательно)" htmlFor="sc-desc">
            <input id="sc-desc" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
          </Field>
        </div>
      </div>

      {modelId && comps.isLoading && <Spinner label="Компоненты модели…" />}
      {modelId && !comps.isLoading && (
        <>
          <fieldset className="rows">
            <legend>Начальные отказы</legend>
            {seeds.map((s, i) => (
              <div className="rows__row" key={i}>
                <select aria-label={`Компонент отказа ${i + 1}`} value={s.component_id} onChange={(e) => upd(seeds, setSeeds, i, { component_id: e.target.value })}><option value="">компонент</option>{options}</select>
                <select aria-label={`Состояние ${i + 1}`} value={s.initial_state} onChange={(e) => upd(seeds, setSeeds, i, { initial_state: e.target.value as SeedRow['initial_state'] })}><option value="failed">failed</option><option value="degraded">degraded</option></select>
                <input aria-label={`Шаг отказа ${i + 1}`} inputMode="numeric" value={s.start_step} onChange={(e) => upd(seeds, setSeeds, i, { start_step: e.target.value })} placeholder="шаг" />
                <input aria-label={`Вероятность отказа ${i + 1}`} inputMode="decimal" value={s.p} onChange={(e) => upd(seeds, setSeeds, i, { p: e.target.value })} placeholder="P 0…1" />
                <button type="button" className="icon-btn" aria-label={`Удалить отказ ${i + 1}`} onClick={() => setSeeds(seeds.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setSeeds([...seeds, { component_id: '', initial_state: 'failed', start_step: '0', p: '' }])}><Icon name="plus" size={16} /> Отказ</button>
          </fieldset>

          <fieldset className="rows">
            <legend>Восстановление</legend>
            {recs.map((r, i) => (
              <div className="rows__row" key={i}>
                <select aria-label={`Компонент восстановления ${i + 1}`} value={r.component_id} onChange={(e) => upd(recs, setRecs, i, { component_id: e.target.value })}><option value="">компонент</option>{options}</select>
                <input aria-label={`Задержка ${i + 1}`} inputMode="numeric" value={r.delay} onChange={(e) => upd(recs, setRecs, i, { delay: e.target.value })} placeholder="задержка, шагов" />
                <input aria-label={`Длительность ${i + 1}`} inputMode="numeric" value={r.time} onChange={(e) => upd(recs, setRecs, i, { time: e.target.value })} placeholder="длительность, шагов" />
                <span />
                <button type="button" className="icon-btn" aria-label={`Удалить восстановление ${i + 1}`} onClick={() => setRecs(recs.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setRecs([...recs, { component_id: '', delay: '0', time: '1' }])}><Icon name="plus" size={16} /> Восстановление</button>
          </fieldset>

          <fieldset className="rows">
            <legend>Common-cause события</legend>
            {ccs.map((c, i) => (
              <div className="rows__block" key={i}>
                <div className="rows__row">
                  <input aria-label={`Ключ события ${i + 1}`} value={c.external_key} onChange={(e) => upd(ccs, setCcs, i, { external_key: e.target.value })} placeholder="external_key" />
                  <input aria-label={`Название события ${i + 1}`} value={c.name} onChange={(e) => upd(ccs, setCcs, i, { name: e.target.value })} placeholder="название" />
                  <input aria-label={`Шаг события ${i + 1}`} inputMode="numeric" value={c.start_step} onChange={(e) => upd(ccs, setCcs, i, { start_step: e.target.value })} placeholder="шаг" />
                  <input aria-label={`Сила воздействия ${i + 1}`} inputMode="decimal" value={c.shock} onChange={(e) => upd(ccs, setCcs, i, { shock: e.target.value })} placeholder="сила 0…1" />
                  <button type="button" className="icon-btn" aria-label={`Удалить событие ${i + 1}`} onClick={() => setCcs(ccs.filter((_, j) => j !== i))}>✕</button>
                </div>
                <div className="rows__row rows__row--wide">
                  <input aria-label={`Условная вероятность ${i + 1}`} inputMode="decimal" value={c.p} onChange={(e) => upd(ccs, setCcs, i, { p: e.target.value })} placeholder="условная P 0…1 (необяз.)" />
                  <select aria-label={`Целевые компоненты ${i + 1}`} multiple size={Math.min(5, Math.max(2, components.length))} value={c.targets} onChange={(e) => upd(ccs, setCcs, i, { targets: Array.from(e.target.selectedOptions, (o: HTMLOptionElement) => o.value) })}>{options}</select>
                </div>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setCcs([...ccs, { external_key: '', name: '', start_step: '0', p: '', shock: '0.5', targets: [] }])}><Icon name="plus" size={16} /> Событие</button>
          </fieldset>
        </>
      )}

      <Errors list={errors} />
      <ErrorPanel error={comps.error ?? create.error} compact />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={create.isPending || !modelId} onClick={submit}>
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать draft'}
        </button>
      </div>
    </div>
  );
}

export function ParameterSetEditor({ onCreated }: { onCreated: (v: ParameterSetRead, etag: string | null) => void }) {
  const models = useModels();
  const published = (models.data?.items ?? []).filter((m) => m.status === 'published');
  const create = useCreateParameterSet();
  const [f, setF] = useState({ model_id: '', name: '', mode: 'monte_carlo' as 'deterministic' | 'monte_carlo', max_steps: '10', step: '60', iterations: '1000', parameters: '{}' });
  const [errors, setErrors] = useState<string[]>([]);
  const set = (patch: Partial<typeof f>) => setF({ ...f, ...patch });
  return (
    <div className="form">
      <div className="form--grid">
        <Field label="Модель (published)" htmlFor="ps-model">
          <select id="ps-model" value={f.model_id} onChange={(e) => set({ model_id: e.target.value })}>
            <option value="">— выберите —</option>
            {published.map((m) => <option key={m.id} value={m.id}>{m.name} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label="Название" htmlFor="ps-name"><input id="ps-name" value={f.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} /></Field>
        <fieldset className="field">
          <legend>Режим</legend>
          <div className="radio-row">
            <label><input type="radio" name="ps-mode" checked={f.mode === 'deterministic'} onChange={() => set({ mode: 'deterministic' })} /> deterministic</label>
            <label><input type="radio" name="ps-mode" checked={f.mode === 'monte_carlo'} onChange={() => set({ mode: 'monte_carlo' })} /> monte_carlo</label>
          </div>
        </fieldset>
        <Field label="Максимум шагов (1…100)" htmlFor="ps-steps"><input id="ps-steps" inputMode="numeric" value={f.max_steps} onChange={(e) => set({ max_steps: e.target.value })} /></Field>
        <Field label="Длительность шага, минут" htmlFor="ps-step"><input id="ps-step" inputMode="decimal" value={f.step} onChange={(e) => set({ step: e.target.value })} /></Field>
        {f.mode === 'monte_carlo' && (
          <Field label="Итерации Monte Carlo (1…5000)" htmlFor="ps-iter"><input id="ps-iter" inputMode="numeric" value={f.iterations} onChange={(e) => set({ iterations: e.target.value })} /></Field>
        )}
        <div className="form__full">
          <Field label="Параметры вероятностей и ограничения нагрузки (JSON-объект)" htmlFor="ps-params" hint="Передаётся в поле parameters как есть; допустимые ключи проверяет backend">
            <textarea id="ps-params" className="code-editor" rows={5} spellCheck={false} value={f.parameters} onChange={(e) => set({ parameters: e.target.value })} />
          </Field>
        </div>
      </div>
      <Errors list={errors} />
      <ErrorPanel error={create.error} compact />
      <div className="form__actions">
        <button
          type="button"
          className="btn btn--primary"
          disabled={create.isPending}
          onClick={() => {
            const { body, errors: e } = buildParameterSet(f);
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

export interface Draft {
  kind: 'scenario' | 'parameter_set' | 'control' | 'control_set';
  id: string;
  scenarioId?: string;
  name: string;
  version: number;
  status: string;
  checksum: string | null;
  etag: string | null;
}

const KIND: Record<Draft['kind'], { title: string; idLabel: string; op: Operation; right: string }> = {
  scenario: { title: 'Сценарий', idLabel: 'scenario_version_id', op: 'POST /api/v1/scenarios/{scenario_id}/versions/{version_id}/publish', right: 'scenario:publish' },
  parameter_set: { title: 'Parameter set', idLabel: 'parameter_set_version_id', op: 'POST /api/v1/parameter-sets/{parameter_id}/publish', right: 'scenario:publish' },
  control: { title: 'Защитный контроль', idLabel: 'protective_control_id', op: 'POST /api/v1/protective-controls/{control_id}/publish', right: 'control:publish' },
  control_set: { title: 'Control Set', idLabel: 'control_set_id', op: 'POST /api/v1/control-sets/{control_set_id}/publish', right: 'control:publish' },
};

/** Карточка созданного draft с публикацией по ETag из ответа создания (If-Match). */
export function DraftCard({ draft, onPublished, note }: { draft: Draft; onPublished: (d: Draft) => void; note?: string }) {
  const { can } = useAuth();
  const toast = useToast();
  const pubS = usePublishScenario();
  const pubP = usePublishParameterSet();
  const pubC = usePublishProtectiveControl();
  const pubCs = usePublishControlSet();
  const k = KIND[draft.kind];
  const pub = { scenario: pubS, parameter_set: pubP, control: pubC, control_set: pubCs }[draft.kind];
  const done = (r: { data: { status: string; checksum: string | null }; etag: string | null }) => {
    toast('Опубликовано');
    onPublished({ ...draft, status: r.data.status, checksum: r.data.checksum, etag: r.etag });
  };
  const publish = () => {
    if (draft.kind === 'scenario') pubS.mutate({ scenarioId: draft.scenarioId!, versionId: draft.id, etag: draft.etag }, { onSuccess: done });
    else if (draft.kind === 'parameter_set') pubP.mutate({ id: draft.id, etag: draft.etag }, { onSuccess: done });
    else if (draft.kind === 'control') pubC.mutate({ id: draft.id, etag: draft.etag }, { onSuccess: done });
    else pubCs.mutate({ id: draft.id, etag: draft.etag }, { onSuccess: done });
  };
  return (
    <Card title={`${k.title}: ${draft.name}`}>
      <KeyValue
        items={[
          ['Статус', <StatusBadge status={draft.status} />],
          ['Версия', `v${draft.version}`],
          [k.idLabel, <Id value={draft.id} />],
          ['Checksum', <Checksum value={draft.checksum} />],
          ['ETag', draft.etag ? <code>{draft.etag}</code> : '—'],
        ]}
      />
      {draft.status === 'draft' && (
        <>
          <Notice tone="info">{note ?? 'Черновики не возвращаются списком API (только опубликованные версии) — опубликуйте draft, чтобы он появился в каталоге и в запуске.'}</Notice>
          <ErrorPanel error={pub.error} compact />
          {can(k.op) ? (
            <div className="form__actions">
              <button type="button" className="btn" disabled={pub.isPending} onClick={publish}>
                {pub.isPending ? <Spinner inline label="Публикация…" /> : 'Опубликовать'}
              </button>
            </div>
          ) : (
            <Notice tone="warn">Публикация требует права {k.right} (роль Admin). Передайте ID администратору.</Notice>
          )}
        </>
      )}
    </Card>
  );
}
