import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import {
  useBusinessServices,
  useComponentMutations,
  useComponents,
  useDependencies,
  useDependencyMutations,
  useModel,
  useModelAction,
  useUpdateModel,
  useValidateModel,
  type ModelAction,
} from '../api/queries';
import type { BusinessServiceRead, ComponentRead, Criticality, DependencyRead, DependencyType, ModelRead, ModelStatus, ModelValidationReport } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import type { Operation } from '../auth/rbac';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { formatMinutes, formatNumber } from '../lib/format';
import { assetTypeLabel } from '../lib/infrastructureView';
import { DEPENDENCY_TYPE_LABEL, label } from '../lib/labels';

// ---------- lifecycle ----------
interface ActionDef {
  action: ModelAction;
  label: string;
  perm: Operation;
  allowed: ModelStatus[];
  confirm: string;
  danger?: boolean;
}

const ACTIONS: ActionDef[] = [
  { action: 'submit', label: 'Отправить на проверку', perm: 'POST /api/v1/models/{model_id}/submit', allowed: ['draft'], confirm: 'Отправить модель на проверку? Модель перейдёт в статус «на проверке», редактирование станет недоступно.' },
  { action: 'publish', label: 'Опубликовать', perm: 'POST /api/v1/models/{model_id}/publish', allowed: ['validating'], confirm: 'Опубликовать модель? Опубликованная версия неизменяема и станет доступна для сценариев и запусков.' },
  { action: 'archive', label: 'В архив', perm: 'POST /api/v1/models/{model_id}/archive', allowed: ['published'], confirm: 'Архивировать модель? Новые сценарии и запуски на ней будут недоступны.', danger: true },
  { action: 'version', label: 'Создать следующую версию', perm: 'POST /api/v1/models/{model_id}/versions', allowed: ['published', 'archived'], confirm: 'Создать новую версию-черновик на основе этой модели?' },
];

// ---------- forms (ограничения из OpenAPI) ----------
const KEY_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const CRIT: Criticality[] = ['low', 'medium', 'high', 'critical'];
const DEP_TYPES: DependencyType[] = ['hard', 'soft', 'capacity', 'data', 'control'];

const optNum = (min: number, max: number, int = false) =>
  z
    .string()
    .trim()
    .refine((v) => v === '' || (Number.isFinite(Number(v)) && Number(v) >= min && Number(v) <= max && (!int || Number.isInteger(Number(v)))), {
      message: `${int ? 'Целое ' : ''}число от ${min} до ${max}`,
    });

const metaSchema = z.object({
  name: z.string().trim().min(1, 'Укажите название').max(200),
  description: z.string().trim().max(2000),
});

const componentSchema = z.object({
  external_key: z.string().trim().regex(KEY_RE, 'Латиница, цифры, _ . : -, начинается с буквы/цифры, до 128 символов'),
  name: z.string().trim().min(1, 'Укажите название').max(200),
  component_type: z.string().trim().min(1, 'Укажите тип').max(64),
  criticality: z.enum(['low', 'medium', 'high', 'critical']),
  capacity: optNum(0, Number.MAX_SAFE_INTEGER),
});
type ComponentForm = z.infer<typeof componentSchema>;

const dependencySchema = z
  .object({
    provider_id: z.string().min(1, 'Выберите компонент-поставщик'),
    dependent_id: z.string().min(1, 'Выберите зависимый компонент'),
    dependency_type: z.enum(['hard', 'soft', 'capacity', 'data', 'control']),
    weight: optNum(0, 1).refine((v) => v !== '', 'Укажите вес 0…1'),
    propagation_probability: optNum(0, 1),
    delay_steps: optNum(0, 100, true),
  })
  .refine((v) => v.provider_id !== v.dependent_id, { path: ['dependent_id'], message: 'Компонент не может зависеть от самого себя' });
type DependencyForm = z.infer<typeof dependencySchema>;

const toNum = (v: string) => (v.trim() === '' ? undefined : Number(v));

function MetaEditor({ model, etag }: { model: ModelRead; etag: string | null }) {
  const update = useUpdateModel(model.id);
  const toast = useToast();
  const { register, handleSubmit, formState } = useForm<z.infer<typeof metaSchema>>({
    resolver: zodResolver(metaSchema),
    defaultValues: { name: model.name, description: model.description ?? '' },
  });
  return (
    <form
      className="inline-form"
      noValidate
      onSubmit={handleSubmit((v) =>
        update.mutate({ body: { name: v.name, description: v.description || null }, etag }, { onSuccess: () => toast('Метаданные сохранены') }),
      )}
    >
      <Field label="Название" htmlFor="meta-name" error={formState.errors.name?.message}>
        <input id="meta-name" {...register('name')} />
      </Field>
      <Field label="Описание" htmlFor="meta-desc" error={formState.errors.description?.message}>
        <input id="meta-desc" {...register('description')} />
      </Field>
      <div className="form__actions">
        <span className="muted small">If-Match: <code>{etag ?? 'нет ETag'}</code></span>
        <button type="submit" className="btn" disabled={update.isPending || !formState.isDirty}>
          {update.isPending ? <Spinner inline label="Сохранение…" /> : 'Сохранить (PATCH)'}
        </button>
      </div>
      {update.error && <div className="form__actions"><ErrorPanel error={update.error} /></div>}
    </form>
  );
}

export function ComponentEditor({ modelId, etag, initial, onDone }: { modelId: string; etag: string | null; initial?: ComponentRead; onDone: () => void }) {
  const m = useComponentMutations(modelId);
  const mut = initial ? m.update : m.create;
  const { register, handleSubmit, formState } = useForm<ComponentForm>({
    resolver: zodResolver(componentSchema),
    defaultValues: {
      external_key: initial?.external_key ?? '',
      name: initial?.name ?? '',
      component_type: initial?.component_type ?? '',
      criticality: initial?.criticality ?? 'medium',
      capacity: initial?.capacity ?? '',
    },
  });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const body = { external_key: v.external_key, name: v.name, component_type: v.component_type, criticality: v.criticality, capacity: toNum(v.capacity) ?? null };
        const ok = initial
          ? await m.update.mutateAsync({ id: initial.id, body, etag }).then(() => true).catch(() => false)
          : await m.create.mutateAsync({ body, etag }).then(() => true).catch(() => false);
        if (ok) onDone();
      })}
    >
      <ErrorPanel error={mut.error} compact />
      <Field label="external_key" htmlFor="c-key" error={formState.errors.external_key?.message}>
        <input id="c-key" {...register('external_key')} autoFocus />
      </Field>
      <Field label="Название" htmlFor="c-name" error={formState.errors.name?.message}>
        <input id="c-name" {...register('name')} />
      </Field>
      <Field label="Тип компонента" htmlFor="c-type" error={formState.errors.component_type?.message} hint="например: database, application, network">
        <input id="c-type" {...register('component_type')} />
      </Field>
      <Field label="Критичность" htmlFor="c-crit">
        <select id="c-crit" {...register('criticality')}>
          {CRIT.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </Field>
      <Field label="Ёмкость (capacity, необязательно)" htmlFor="c-cap" error={formState.errors.capacity?.message}>
        <input id="c-cap" inputMode="decimal" {...register('capacity')} />
      </Field>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={mut.isPending}>
          {mut.isPending ? <Spinner inline label="Сохранение…" /> : initial ? 'Сохранить' : 'Добавить компонент'}
        </button>
      </div>
    </form>
  );
}

function DependencyEditor({
  modelId,
  etag,
  components,
  initial,
  onDone,
}: {
  modelId: string;
  etag: string | null;
  components: ComponentRead[];
  initial?: DependencyRead;
  onDone: () => void;
}) {
  const m = useDependencyMutations(modelId);
  const mut = initial ? m.update : m.create;
  const { register, handleSubmit, formState } = useForm<DependencyForm>({
    resolver: zodResolver(dependencySchema),
    defaultValues: {
      provider_id: initial?.provider_id ?? '',
      dependent_id: initial?.dependent_id ?? '',
      dependency_type: initial?.dependency_type ?? 'hard',
      weight: initial?.weight ?? '1',
      propagation_probability: initial?.propagation_probability ?? '',
      delay_steps: initial ? String(initial.delay_steps) : '0',
    },
  });
  const opts = components.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.external_key})</option>);
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const body = {
          provider_id: v.provider_id,
          dependent_id: v.dependent_id,
          dependency_type: v.dependency_type,
          weight: Number(v.weight),
          propagation_probability: toNum(v.propagation_probability) ?? null,
          delay_steps: toNum(v.delay_steps) ?? 0,
        };
        const ok = initial
          ? await m.update.mutateAsync({ id: initial.id, body, etag }).then(() => true).catch(() => false)
          : await m.create.mutateAsync({ body, etag }).then(() => true).catch(() => false);
        if (ok) onDone();
      })}
    >
      <ErrorPanel error={mut.error} compact />
      {components.length < 2 && <Notice tone="warn">Для зависимости нужны минимум два компонента.</Notice>}
      <Field label="Поставщик (provider)" htmlFor="d-prov" error={formState.errors.provider_id?.message}>
        <select id="d-prov" {...register('provider_id')}><option value="">— выберите —</option>{opts}</select>
      </Field>
      <Field label="Зависимый (dependent)" htmlFor="d-dep" error={formState.errors.dependent_id?.message}>
        <select id="d-dep" {...register('dependent_id')}><option value="">— выберите —</option>{opts}</select>
      </Field>
      <Field label="Тип зависимости" htmlFor="d-type">
        <select id="d-type" {...register('dependency_type')}>{DEP_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}</select>
      </Field>
      <Field label="Вес (0…1)" htmlFor="d-w" error={formState.errors.weight?.message}>
        <input id="d-w" inputMode="decimal" {...register('weight')} />
      </Field>
      <Field label="Вероятность распространения (0…1, необязательно)" htmlFor="d-p" error={formState.errors.propagation_probability?.message}>
        <input id="d-p" inputMode="decimal" {...register('propagation_probability')} />
      </Field>
      <Field label="Задержка, шагов (0…100)" htmlFor="d-delay" error={formState.errors.delay_steps?.message}>
        <input id="d-delay" inputMode="numeric" {...register('delay_steps')} />
      </Field>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={mut.isPending}>
          {mut.isPending ? <Spinner inline label="Сохранение…" /> : initial ? 'Сохранить' : 'Добавить зависимость'}
        </button>
      </div>
    </form>
  );
}

function ValidationResult({ report }: { report: ModelValidationReport }) {
  const ok = report.status === 'valid';
  const issueText = (x: { [k: string]: unknown }) => {
    const msg = x.message ?? x.detail ?? x.code;
    return typeof msg === 'string' ? msg : JSON.stringify(x);
  };
  return (
    <Card title="Результат валидации">
      <Notice tone={ok ? 'ok' : 'error'}>{ok ? 'Модель валидна' : `Модель невалидна: замечаний ${report.issues.length}`}</Notice>
      <KeyValue items={Object.entries(report.counts).map(([k, v]) => [<code key={k}>{k}</code>, v])} />
      {report.issues.length > 0 && (
        <ul className="issue-list">
          {report.issues.map((x, i) => {
            const sev = String(x.severity ?? x.level ?? 'error').toLowerCase();
            const where = x.path ?? x.code ?? x.target ?? '';
            return (
              <li key={i} className={`issue ${sev.startsWith('warn') ? 'issue--warn' : 'issue--error'}`}>
                {where !== '' && <code>{String(where)}</code>} {issueText(x)}
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

type Dialog =
  | { kind: 'action'; def: ActionDef }
  | { kind: 'component'; item?: ComponentRead }
  | { kind: 'dependency'; item?: DependencyRead }
  | { kind: 'delete-component'; item: ComponentRead }
  | { kind: 'delete-dependency'; item: DependencyRead }
  | null;

export function ModelDetailPage() {
  const { id = '' } = useParams();
  const q = useModel(id);
  const comps = useComponents(id);
  const deps = useDependencies(id);
  const act = useModelAction(id);
  const validate = useValidateModel(id);
  const cm = useComponentMutations(id);
  const dm = useDependencyMutations(id);
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [tab, setTab] = useState<'components' | 'dependencies' | 'services'>('components');
  const services = useBusinessServices(id);

  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} />;

  const model = q.data.data;
  const etag = q.data.etag;
  const editable = model.status === 'draft' && can('POST /api/v1/models/{model_id}/components');
  const components = comps.data?.items ?? [];
  const compName = new Map(components.map((c) => [c.id, c.name] as const));
  const close = () => setDialog(null);

  const runAction = (def: ActionDef) =>
    act.mutate(
      { action: def.action, etag },
      {
        onSuccess: (res) => {
          close();
          toast(`${def.label}: выполнено`);
          if (def.action === 'version' && res.data.id !== id) navigate(`/console/infrastructure/models/${res.data.id}`);
        },
        onError: close,
      },
    );

  const compCols: Column<ComponentRead>[] = [
    { key: 'key', header: 'Ключ импорта', render: (c) => <span className="mono">{c.external_key}</span> },
    { key: 'name', header: 'Название', render: (c) => c.name },
    { key: 'type', header: 'Тип', render: (c) => assetTypeLabel(c.component_type) },
    { key: 'crit', header: 'Критичность', render: (c) => <StatusBadge status={c.criticality} /> },
    { key: 'cap', header: 'Ёмкость', align: 'right', render: (c) => (c.capacity === null ? '—' : formatNumber(Number(c.capacity))) },
    {
      key: 'act',
      header: '',
      render: (c) =>
        editable && (
          <div className="row-actions">
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setDialog({ kind: 'component', item: c })}>Изменить</button>
            <button type="button" className="btn btn--sm btn--danger-ghost" onClick={() => setDialog({ kind: 'delete-component', item: c })}>Удалить</button>
          </div>
        ),
    },
  ];
  const svcCols: Column<BusinessServiceRead>[] = [
    { key: 'name', header: 'Сервис', render: (x) => x.name },
    { key: 'crit', header: 'Критичность', render: (x) => <StatusBadge status={x.criticality} /> },
    { key: 'rto', header: 'Целевое RTO', align: 'right', render: (x) => formatMinutes(x.rto_target_minutes) },
    { key: 'rpo', header: 'Целевое RPO', align: 'right', render: (x) => formatMinutes(x.rpo_target_minutes) },
    {
      key: 'assets',
      header: 'Активы сервиса',
      render: (x) => x.components.map((c) => `${compName.get(c.component_id) ?? 'актив'}${c.mandatory ? '' : ' (вспомогательный)'}`).join(', ') || '—',
    },
    { key: 'key', header: 'Ключ импорта', render: (x) => <span className="mono">{x.external_key}</span> },
  ];
  const depCols: Column<DependencyRead>[] = [
    { key: 'p', header: 'Поставщик', render: (d) => compName.get(d.provider_id) ?? <Id value={d.provider_id} /> },
    { key: 'arrow', header: '', render: () => '→' },
    { key: 'd', header: 'Зависимый', render: (d) => compName.get(d.dependent_id) ?? <Id value={d.dependent_id} /> },
    { key: 't', header: 'Тип', render: (d) => label(DEPENDENCY_TYPE_LABEL, d.dependency_type) },
    { key: 'w', header: 'Вес', align: 'right', render: (d) => formatNumber(Number(d.weight), 3) },
    { key: 'pp', header: 'Вероятность распространения', align: 'right', render: (d) => (d.propagation_probability === null ? '—' : formatNumber(Number(d.propagation_probability), 3)) },
    { key: 'delay', header: 'Задержка, шагов', align: 'right', render: (d) => d.delay_steps },
    {
      key: 'act',
      header: '',
      render: (d) =>
        editable && (
          <div className="row-actions">
            <button type="button" className="btn btn--sm btn--ghost" onClick={() => setDialog({ kind: 'dependency', item: d })}>Изменить</button>
            <button type="button" className="btn btn--sm btn--danger-ghost" onClick={() => setDialog({ kind: 'delete-dependency', item: d })}>Удалить</button>
          </div>
        ),
    },
  ];

  const available = ACTIONS.filter((a) => can(a.perm));
  const delBusy = cm.remove.isPending || dm.remove.isPending;

  return (
    <>
      <PageHeader
        title={model.name}
        subtitle={<><Link to="/console/infrastructure/models">Модели</Link> / v{model.version_no}</>}
        actions={
          <>
            {can('POST /api/v1/models/{model_id}/validate') && (
              <button type="button" className="btn" disabled={validate.isPending} onClick={() => validate.mutate()}>
                {validate.isPending ? <Spinner inline label="Проверка…" /> : 'Проверить модель'}
              </button>
            )}
            {available.map((a) => (
              <button
                key={a.action}
                type="button"
                className={`btn ${a.danger ? 'btn--danger-ghost' : a.action === 'publish' ? 'btn--primary' : ''}`}
                disabled={!a.allowed.includes(model.status) || act.isPending}
                title={!a.allowed.includes(model.status) ? `Недоступно в статусе ${model.status}` : undefined}
                onClick={() => setDialog({ kind: 'action', def: a })}
              >
                {a.label}
              </button>
            ))}
          </>
        }
      />

      <ErrorPanel error={act.error ?? validate.error} onRetry={() => { act.reset(); validate.reset(); q.refetch(); }} />

      <div className="grid-2">
        <Card title="Сведения">
          <KeyValue
            items={[
              ['Статус', <StatusBadge status={model.status} />],
              ['ID', <Id value={model.id} />],
              ['Версия', `v${model.version_no}`],
              ['Контрольная сумма', <Checksum value={model.checksum} />],
              ['ETag', etag ? <code className="mono">{etag}</code> : <span className="muted">не передан</span>],
              ['Создана', <DateTime value={model.created_at} />],
              ['Изменена', <DateTime value={model.updated_at} />],
              ['Опубликована', <DateTime value={model.published_at} />],
              ['Архивирована', <DateTime value={model.archived_at} />],
              ['Описание', model.description || '—'],
            ]}
          />
        </Card>
        {validate.data ? (
          <ValidationResult report={validate.data} />
        ) : (
          <Card title="Состав">
            <KeyValue items={[['Компоненты', comps.data?.total ?? '…'], ['Зависимости', deps.data?.total ?? '…']]} />
            {!editable && model.status === 'draft' && <Notice tone="info">Редактировать черновик могут администратор и специалист по моделированию.</Notice>}
            {model.status !== 'draft' && <Notice tone="info">Состав можно менять только у черновика. Для изменений создайте следующую версию.</Notice>}
          </Card>
        )}
      </div>

      {editable && (
        <Card title="Название и описание черновика">
          <MetaEditor key={`${etag}-${model.updated_at}`} model={model} etag={etag} />
        </Card>
      )}

      <Card
        actions={
          editable &&
          (tab === 'components' ? (
            <button className="btn btn--sm" onClick={() => setDialog({ kind: "component" })}>Добавить компонент</button>
          ) : (
            <button className="btn btn--sm" disabled={components.length < 2} onClick={() => setDialog({ kind: 'dependency' })}>Добавить зависимость</button>
          ))
        }
        title={
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={tab === 'components'} className={`tab ${tab === 'components' ? 'tab--active' : ''}`} onClick={() => setTab('components')}>
              Компоненты ({comps.data?.total ?? '…'})
            </button>
            <button role="tab" aria-selected={tab === 'dependencies'} className={`tab ${tab === 'dependencies' ? 'tab--active' : ''}`} onClick={() => setTab('dependencies')}>
              Зависимости ({deps.data?.total ?? '…'})
            </button>
            <button role="tab" aria-selected={tab === 'services'} className={`tab ${tab === 'services' ? 'tab--active' : ''}`} onClick={() => setTab('services')}>
              Бизнес-сервисы ({services.data?.total ?? '…'})
            </button>
          </div>
        }
      >
        {(cm.remove.error || dm.remove.error) && <ErrorPanel error={cm.remove.error ?? dm.remove.error} onRetry={() => { cm.remove.reset(); dm.remove.reset(); q.refetch(); }} />}
        {tab === 'services' ? (
          <DataTable columns={svcCols} rows={services.data?.items} rowKey={(x) => x.id} loading={services.isFetching} error={services.error} onRetry={() => services.refetch()} empty="Бизнес-сервисы в модели не описаны" />
        ) : tab === 'components' ? (
          <DataTable columns={compCols} rows={comps.data?.items} rowKey={(c) => c.id} loading={comps.isFetching} error={comps.error} onRetry={() => comps.refetch()} empty="Компоненты не заданы" />
        ) : (
          <DataTable columns={depCols} rows={deps.data?.items} rowKey={(d) => d.id} loading={deps.isFetching} error={deps.error} onRetry={() => deps.refetch()} empty="Зависимости не заданы" />
        )}
      </Card>

      <ConfirmDialog
        open={dialog?.kind === 'action'}
        title={dialog?.kind === 'action' ? dialog.def.label : ''}
        danger={dialog?.kind === 'action' && dialog.def.danger}
        busy={act.isPending}
        confirmLabel={dialog?.kind === 'action' ? dialog.def.label : undefined}
        onCancel={close}
        onConfirm={() => dialog?.kind === 'action' && runAction(dialog.def)}
      >
        <p>{dialog?.kind === 'action' ? dialog.def.confirm : ''}</p>
        <p className="muted small">Модель: {model.name}, v{model.version_no}</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={dialog?.kind === 'delete-component' || dialog?.kind === 'delete-dependency'}
        title={dialog?.kind === 'delete-component' ? 'Удалить компонент?' : 'Удалить зависимость?'}
        danger
        busy={delBusy}
        confirmLabel="Удалить"
        onCancel={close}
        onConfirm={() => {
          if (dialog?.kind === 'delete-component') cm.remove.mutate({ id: dialog.item.id, etag }, { onSettled: close, onSuccess: () => toast('Компонент удалён') });
          if (dialog?.kind === 'delete-dependency') dm.remove.mutate({ id: dialog.item.id, etag }, { onSettled: close, onSuccess: () => toast('Зависимость удалена') });
        }}
      >
        <p>
          {dialog?.kind === 'delete-component' && `${dialog.item.name} (${dialog.item.external_key}). Зависимости этого компонента backend может отклонить или удалить.`}
          {dialog?.kind === 'delete-dependency' && `${compName.get(dialog.item.provider_id) ?? dialog.item.provider_id} → ${compName.get(dialog.item.dependent_id) ?? dialog.item.dependent_id}`}
        </p>
      </ConfirmDialog>

      <Modal open={dialog?.kind === 'component'} title={dialog?.kind === 'component' && dialog.item ? 'Изменить компонент' : 'Новый компонент'} onClose={close}>
        {dialog?.kind === 'component' && (
          <ComponentEditor modelId={id} etag={etag} initial={dialog.item} onDone={() => { close(); toast('Компонент сохранён'); }} />
        )}
      </Modal>
      <Modal open={dialog?.kind === 'dependency'} title={dialog?.kind === 'dependency' && dialog.item ? 'Изменить зависимость' : 'Новая зависимость'} onClose={close}>
        {dialog?.kind === 'dependency' && (
          <DependencyEditor modelId={id} etag={etag} components={components} initial={dialog.item} onDone={() => { close(); toast('Зависимость сохранена'); }} />
        )}
      </Modal>
    </>
  );
}
