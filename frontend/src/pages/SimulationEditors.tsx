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
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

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
  const options = useMemo(() => components.map((c) => <option key={c.id} value={c.id}>{localizeData(c.name)} ({c.external_key})</option>), [components]);

  const upd = <T,>(list: T[], set: (v: T[]) => void, i: number, patch: Partial<T>) => set(list.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  const submit = () => {
    const { body, errors: e } = buildScenario(name, description, modelId, seeds, recs, ccs);
    setErrors(e);
    if (body) create.mutate(body, { onSuccess: (r) => onCreated(r.data, r.etag) });
  };

  return (
    <div className="form">
      <div className="form--grid">
        <Field label={t('sim.cnModelPublished')} htmlFor="sc-model" hint={!models.isLoading && !published.length ? t('sim.seNoModels') : undefined}>
          <select id="sc-model" value={modelId} onChange={(e) => { setModelId(e.target.value); setSeeds([{ component_id: '', initial_state: 'failed', start_step: '0', p: '' }]); setRecs([]); setCcs([]); }}>
            <option value="">{t('sim.gChoose')}</option>
            {published.map((m) => <option key={m.id} value={m.id}>{localizeData(m.name)} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label={t('sim.cnName')} htmlFor="sc-name">
          <input id="sc-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="form__full">
          <Field label={t('sim.cnDescOptional')} htmlFor="sc-desc">
            <input id="sc-desc" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
          </Field>
        </div>
      </div>

      {modelId && comps.isLoading && <Spinner label={t('sim.seComponents')} />}
      {modelId && !comps.isLoading && (
        <>
          <fieldset className="rows">
            <legend>{t('sim.seSeeds')}</legend>
            {seeds.map((s, i) => (
              <div className="rows__row" key={i}>
                <select aria-label={t('sim.seAriaSeedComp', { n: i + 1 })} value={s.component_id} onChange={(e) => upd(seeds, setSeeds, i, { component_id: e.target.value })}><option value="">{t('sim.cnTargetComponent')}</option>{options}</select>
                <select aria-label={t('sim.seAriaState', { n: i + 1 })} value={s.initial_state} onChange={(e) => upd(seeds, setSeeds, i, { initial_state: e.target.value as SeedRow['initial_state'] })}><option value="failed">failed</option><option value="degraded">degraded</option></select>
                <input aria-label={t('sim.seAriaSeedStep', { n: i + 1 })} inputMode="numeric" value={s.start_step} onChange={(e) => upd(seeds, setSeeds, i, { start_step: e.target.value })} placeholder={t('sim.sePhStep')} />
                <input aria-label={t('sim.seAriaSeedProb', { n: i + 1 })} inputMode="decimal" value={s.p} onChange={(e) => upd(seeds, setSeeds, i, { p: e.target.value })} placeholder={t('sim.sePhProb')} />
                <button type="button" className="icon-btn" aria-label={t('sim.seAriaRemoveSeed', { n: i + 1 })} onClick={() => setSeeds(seeds.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setSeeds([...seeds, { component_id: '', initial_state: 'failed', start_step: '0', p: '' }])}><Icon name="plus" size={16} /> {t('sim.seAddSeed')}</button>
          </fieldset>

          <fieldset className="rows">
            <legend>{t('sim.seRecovery')}</legend>
            {recs.map((r, i) => (
              <div className="rows__row" key={i}>
                <select aria-label={t('sim.seAriaRecComp', { n: i + 1 })} value={r.component_id} onChange={(e) => upd(recs, setRecs, i, { component_id: e.target.value })}><option value="">{t('sim.cnTargetComponent')}</option>{options}</select>
                <input aria-label={t('sim.seAriaDelay', { n: i + 1 })} inputMode="numeric" value={r.delay} onChange={(e) => upd(recs, setRecs, i, { delay: e.target.value })} placeholder={t('sim.sePhDelay')} />
                <input aria-label={t('sim.seAriaDuration', { n: i + 1 })} inputMode="numeric" value={r.time} onChange={(e) => upd(recs, setRecs, i, { time: e.target.value })} placeholder={t('sim.sePhDuration')} />
                <span />
                <button type="button" className="icon-btn" aria-label={t('sim.seAriaRemoveRec', { n: i + 1 })} onClick={() => setRecs(recs.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setRecs([...recs, { component_id: '', delay: '0', time: '1' }])}><Icon name="plus" size={16} /> {t('sim.seRecovery')}</button>
          </fieldset>

          <fieldset className="rows">
            <legend>{t('sim.seCcEvents')}</legend>
            {ccs.map((c, i) => (
              <div className="rows__block" key={i}>
                <div className="rows__row">
                  <input aria-label={t('sim.seAriaCcKey', { n: i + 1 })} value={c.external_key} onChange={(e) => upd(ccs, setCcs, i, { external_key: e.target.value })} placeholder="external_key" />
                  <input aria-label={t('sim.seAriaCcName', { n: i + 1 })} value={c.name} onChange={(e) => upd(ccs, setCcs, i, { name: e.target.value })} placeholder={t('sim.sePhName')} />
                  <input aria-label={t('sim.seAriaCcStep', { n: i + 1 })} inputMode="numeric" value={c.start_step} onChange={(e) => upd(ccs, setCcs, i, { start_step: e.target.value })} placeholder={t('sim.sePhStep')} />
                  <input aria-label={t('sim.seAriaCcShock', { n: i + 1 })} inputMode="decimal" value={c.shock} onChange={(e) => upd(ccs, setCcs, i, { shock: e.target.value })} placeholder={t('sim.sePhShock')} />
                  <button type="button" className="icon-btn" aria-label={t('sim.seAriaRemoveCc', { n: i + 1 })} onClick={() => setCcs(ccs.filter((_, j) => j !== i))}>✕</button>
                </div>
                <div className="rows__row rows__row--wide">
                  <input aria-label={t('sim.seAriaCcCond', { n: i + 1 })} inputMode="decimal" value={c.p} onChange={(e) => upd(ccs, setCcs, i, { p: e.target.value })} placeholder={t('sim.sePhCond')} />
                  <select aria-label={t('sim.seAriaCcTargets', { n: i + 1 })} multiple size={Math.min(5, Math.max(2, components.length))} value={c.targets} onChange={(e) => upd(ccs, setCcs, i, { targets: Array.from(e.target.selectedOptions, (o: HTMLOptionElement) => o.value) })}>{options}</select>
                </div>
              </div>
            ))}
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setCcs([...ccs, { external_key: '', name: '', start_step: '0', p: '', shock: '0.5', targets: [] }])}><Icon name="plus" size={16} /> {t('sim.seAddEvent')}</button>
          </fieldset>
        </>
      )}

      <Errors list={errors} />
      <ErrorPanel error={comps.error ?? create.error} compact />
      <div className="form__actions">
        <button type="button" className="btn btn--primary" disabled={create.isPending || !modelId} onClick={submit}>
          {create.isPending ? <Spinner inline label={t('sim.cnCreating')} /> : t('sim.cnCreateDraft')}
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
        <Field label={t('sim.cnModelPublished')} htmlFor="ps-model">
          <select id="ps-model" value={f.model_id} onChange={(e) => set({ model_id: e.target.value })}>
            <option value="">{t('sim.gChoose')}</option>
            {published.map((m) => <option key={m.id} value={m.id}>{localizeData(m.name)} · v{m.version_no}</option>)}
          </select>
        </Field>
        <Field label={t('sim.cnName')} htmlFor="ps-name"><input id="ps-name" value={f.name} maxLength={200} onChange={(e) => set({ name: e.target.value })} /></Field>
        <fieldset className="field">
          <legend>{t('sim.gMode')}</legend>
          <div className="radio-row">
            <label><input type="radio" name="ps-mode" checked={f.mode === 'deterministic'} onChange={() => set({ mode: 'deterministic' })} /> deterministic</label>
            <label><input type="radio" name="ps-mode" checked={f.mode === 'monte_carlo'} onChange={() => set({ mode: 'monte_carlo' })} /> monte_carlo</label>
          </div>
        </fieldset>
        <Field label={t('sim.sePsMaxSteps')} htmlFor="ps-steps"><input id="ps-steps" inputMode="numeric" value={f.max_steps} onChange={(e) => set({ max_steps: e.target.value })} /></Field>
        <Field label={t('sim.sePsStep')} htmlFor="ps-step"><input id="ps-step" inputMode="decimal" value={f.step} onChange={(e) => set({ step: e.target.value })} /></Field>
        {f.mode === 'monte_carlo' && (
          <Field label={t('sim.sePsIter')} htmlFor="ps-iter"><input id="ps-iter" inputMode="numeric" value={f.iterations} onChange={(e) => set({ iterations: e.target.value })} /></Field>
        )}
        <div className="form__full">
          <Field label={t('sim.sePsParams')} htmlFor="ps-params" hint={t('sim.sePsParamsHint')}>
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
          {create.isPending ? <Spinner inline label={t('sim.cnCreating')} /> : t('sim.cnCreateDraft')}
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
  scenario: { get title() { return t('sim.gScenario'); }, get idLabel() { return t('sim.ctVersionId'); }, op: 'POST /api/v1/scenarios/{scenario_id}/versions/{version_id}/publish', right: 'scenario:publish' },
  parameter_set: { get title() { return t('sim.rdParamSet'); }, idLabel: 'ID', op: 'POST /api/v1/parameter-sets/{parameter_id}/publish', right: 'scenario:publish' },
  control: { get title() { return t('sim.seKindControl'); }, idLabel: 'protective_control_id', op: 'POST /api/v1/protective-controls/{control_id}/publish', right: 'control:publish' },
  control_set: { get title() { return t('sim.cnSetCol'); }, idLabel: 'ID', op: 'POST /api/v1/control-sets/{control_set_id}/publish', right: 'control:publish' },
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
    toast(t('sim.sePublished'));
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
          [t('sim.gStatus'), <StatusBadge status={draft.status} />],
          [t('sim.gVersion'), `v${draft.version}`],
          [k.idLabel, <Id value={draft.id} />],
          [t('sim.cnChecksum'), <Checksum value={draft.checksum} />],
          ['ETag', draft.etag ? <code>{draft.etag}</code> : '—'],
        ]}
      />
      {draft.status === 'draft' && (
        <>
          <Notice tone="info">{note ?? t('sim.seDraftNote')}</Notice>
          <ErrorPanel error={pub.error} compact />
          {can(k.op) ? (
            <div className="form__actions">
              <button type="button" className="btn" disabled={pub.isPending} onClick={publish}>
                {pub.isPending ? <Spinner inline label={t('sim.sePublishing')} /> : t('sim.sePublish')}
              </button>
            </div>
          ) : (
            <Notice tone="warn">{t('sim.sePublishNoRights', { right: k.right })}</Notice>
          )}
        </>
      )}
    </Card>
  );
}
