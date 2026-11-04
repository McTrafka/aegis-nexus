import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { useModel, useModelAction, useUpdateModel, type ModelAction } from '../api/queries';
import type { InfraComponent, InfraDependency, InfraModel, ValidationReport } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Checksum, ConfirmDialog, DateTime, Id, KeyValue, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import type { Permission } from '../auth/rbac';

interface ActionDef {
  action: ModelAction;
  label: string;
  perm: Permission;
  allowed: InfraModel['status'][];
  confirm?: string;
  danger?: boolean;
}

const ACTIONS: ActionDef[] = [
  { action: 'validate', label: 'Валидировать', perm: 'model.validate', allowed: ['draft'] },
  { action: 'submit', label: 'Submit', perm: 'model.submit', allowed: ['draft'], confirm: 'Отправить модель на публикацию? Draft станет недоступен для редактирования.' },
  { action: 'publish', label: 'Publish', perm: 'model.publish', allowed: ['submitted'], confirm: 'Опубликовать модель? Опубликованная версия неизменяема и станет доступна для сценариев и запусков.' },
  { action: 'archive', label: 'Archive', perm: 'model.archive', allowed: ['published'], confirm: 'Архивировать модель? Новые сценарии и запуски на ней будут недоступны.', danger: true },
  { action: 'nextVersion', label: 'Создать следующую версию', perm: 'model.version', allowed: ['published', 'archived'] },
];

function DraftEditor({ model, etag, onSaved }: { model: InfraModel; etag: string | null; onSaved: () => void }) {
  const update = useUpdateModel(model.id);
  const initial = JSON.stringify({ name: model.name, description: model.description ?? '' }, null, 2);
  const [text, setText] = useState(initial);
  const [parseError, setParseError] = useState<string | null>(null);
  const dirty = text !== initial;

  return (
    <Card title="Редактирование draft" actions={<span className="muted small">If-Match: <code>{etag ?? 'нет ETag'}</code></span>}>
      <p className="muted small">Редактируются name и description. Компоненты и зависимости управляются отдельными API. Сохранение передаёт ETag.</p>
      <label htmlFor="draft-json" className="sr-only">JSON модели</label>
      <textarea id="draft-json" className="code-editor" rows={18} spellCheck={false} value={text} onChange={(e) => { setText(e.target.value); setParseError(null); }} />
      {parseError && <Notice tone="error">{parseError}</Notice>}
      <ErrorPanel error={update.error} onRetry={onSaved} />
      <div className="form__actions">
        <button className="btn" type="button" disabled={!dirty || update.isPending} onClick={() => setText(initial)}>Сбросить</button>
        <button
          className="btn btn--primary"
          type="button"
          disabled={!dirty || update.isPending}
          onClick={() => {
            let body: Partial<InfraModel>;
            try {
              body = JSON.parse(text);
            } catch (e) {
              setParseError(`Некорректный JSON: ${(e as Error).message}`);
              return;
            }
            update.mutate({ body, etag }, { onSuccess: onSaved });
          }}
        >
          {update.isPending ? <Spinner inline label="Сохранение…" /> : 'Сохранить'}
        </button>
      </div>
    </Card>
  );
}

function ValidationResult({ report }: { report: ValidationReport }) {
  const errors = report.errors ?? [];
  const warnings = report.warnings ?? [];
  const ok = report.valid ?? errors.length === 0;
  return (
    <Card title="Результат валидации">
      <Notice tone={ok ? 'ok' : 'error'}>{ok ? 'Модель валидна' : `Ошибок: ${errors.length}`}{warnings.length ? `, предупреждений: ${warnings.length}` : ''}</Notice>
      {errors.length + warnings.length > 0 && (
        <ul className="issue-list">
          {errors.map((x, i) => <li key={`e${i}`} className="issue issue--error"><code>{x.path ?? x.code ?? 'error'}</code> {x.message}</li>)}
          {warnings.map((x, i) => <li key={`w${i}`} className="issue issue--warn"><code>{x.path ?? x.code ?? 'warning'}</code> {x.message}</li>)}
        </ul>
      )}
    </Card>
  );
}

export function ModelDetailPage() {
  const { id = '' } = useParams();
  const q = useModel(id);
  const act = useModelAction(id);
  const { can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [pending, setPending] = useState<ActionDef | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);
  const [tab, setTab] = useState<'components' | 'dependencies'>('components');

  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorPanel error={q.error} onRetry={() => q.refetch()} />;

  const model = q.data.data;
  const etag = q.data.etag;

  const run = (a: ActionDef) => {
    act.mutate(
      { action: a.action, etag },
      {
        onSuccess: (res) => {
          setPending(null);
          if (a.action === 'validate') {
            setReport((res.data ?? {}) as ValidationReport);
            return;
          }
          toast(`${a.label}: выполнено`);
          const created = res.data as InfraModel | null;
          if (a.action === 'nextVersion' && created?.id && created.id !== id) navigate(`/models/${created.id}`);
        },
        onError: () => setPending(null),
      },
    );
  };

  const compCols: Column<InfraComponent>[] = [
    { key: 'id', header: 'ID', render: (c) => <span className="mono">{c.id}</span> },
    { key: 'name', header: 'Название', render: (c) => c.name ?? '—' },
    { key: 'type', header: 'Тип', render: (c) => c.type ?? c.kind ?? '—' },
    { key: 'crit', header: 'Критичность', render: (c) => c.criticality ?? '—' },
  ];
  const depCols: Column<InfraDependency>[] = [
    { key: 'from', header: 'Источник', render: (d) => <span className="mono">{d.source ?? d.from ?? '—'}</span> },
    { key: 'to', header: 'Цель', render: (d) => <span className="mono">{d.target ?? d.to ?? '—'}</span> },
    { key: 'type', header: 'Тип', render: (d) => d.type ?? '—' },
  ];

  const available = ACTIONS.filter((a) => can(a.perm));

  return (
    <>
      <PageHeader
        title={model.name}
        subtitle={<><Link to="/models">Модели</Link> / версия {model.version ?? '—'}</>}
        actions={
          <>
            {available.map((a) => (
              <button
                key={a.action}
                type="button"
                className={`btn ${a.danger ? 'btn--danger-ghost' : a.action === 'publish' ? 'btn--primary' : ''}`}
                disabled={!a.allowed.includes(model.status) || act.isPending}
                title={!a.allowed.includes(model.status) ? `Недоступно в статусе ${model.status}` : undefined}
                onClick={() => (a.confirm ? setPending(a) : run(a))}
              >
                {act.isPending && act.variables?.action === a.action ? <Spinner inline label={a.label} /> : a.label}
              </button>
            ))}
          </>
        }
      />

      <ErrorPanel error={act.error} onRetry={() => { act.reset(); q.refetch(); }} />

      <div className="grid-2">
        <Card title="Сведения">
          <KeyValue
            items={[
              ['Статус', <StatusBadge status={model.status} />],
              ['ID', <Id value={model.id} />],
              ['Версия', model.version ?? '—'],
              ['Checksum', <Checksum value={model.checksum} />],
              ['ETag', etag ? <code className="mono">{etag}</code> : <span className="muted">не передан</span>],
              ['Создана', <DateTime value={model.created_at} />],
              ['Изменена', <DateTime value={model.updated_at} />],
              ['Описание', model.description || '—'],
            ]}
          />
        </Card>
        {report ? <ValidationResult report={report} /> : (
          <Card title="Структура">
            <KeyValue items={[['Компоненты', model.components?.length ?? 0], ['Зависимости', model.dependencies?.length ?? 0], ['Бизнес-сервисы', model.business_services?.length ?? 0]]} />
          </Card>
        )}
      </div>

      {model.status === 'draft' && can('model.edit') && (
        <DraftEditor key={`${etag}-${model.updated_at ?? ''}`} model={model} etag={etag} onSaved={() => { q.refetch(); toast('Изменения сохранены'); }} />
      )}

      <Card>
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === 'components'} className={`tab ${tab === 'components' ? 'tab--active' : ''}`} onClick={() => setTab('components')}>
            Компоненты ({model.components?.length ?? 0})
          </button>
          <button role="tab" aria-selected={tab === 'dependencies'} className={`tab ${tab === 'dependencies' ? 'tab--active' : ''}`} onClick={() => setTab('dependencies')}>
            Зависимости ({model.dependencies?.length ?? 0})
          </button>
        </div>
        {tab === 'components' ? (
          <DataTable columns={compCols} rows={model.components ?? []} rowKey={(c, i) => `${c.id}-${i}`} empty="Компоненты не заданы" />
        ) : (
          <DataTable columns={depCols} rows={model.dependencies ?? []} rowKey={(d, i) => `${d.id ?? i}`} empty="Зависимости не заданы" />
        )}
      </Card>

      <ConfirmDialog
        open={!!pending}
        title={pending?.label ?? ''}
        danger={pending?.danger}
        busy={act.isPending}
        confirmLabel={pending?.label}
        onCancel={() => setPending(null)}
        onConfirm={() => pending && run(pending)}
      >
        <p>{pending?.confirm}</p>
        <p className="muted small">Модель: {model.name}, версия {String(model.version ?? '—')}</p>
      </ConfirmDialog>
    </>
  );
}
