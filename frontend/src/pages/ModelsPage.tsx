import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useCreateModel, useModels } from '../api/queries';
import type { InfraModel, ModelStatus } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Checksum, DateTime, Field, Id, Modal, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';

const STATUSES: ModelStatus[] = ['draft', 'submitted', 'published', 'archived'];

const createSchema = z.object({
  name: z.string().trim().min(1, 'Укажите название').max(200, 'Не более 200 символов'),
  description: z.string().trim().max(2000, 'Не более 2000 символов').optional(),
});
type CreateForm = z.infer<typeof createSchema>;

function CreateModelForm({ onDone }: { onDone: (m: InfraModel) => void }) {
  const create = useCreateModel();
  const { register, handleSubmit, formState } = useForm<CreateForm>({ resolver: zodResolver(createSchema) });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const m = await create.mutateAsync(v).catch(() => null);
        if (m) onDone(m);
      })}
    >
      <ErrorPanel error={create.error} compact />
      <Field label="Название" htmlFor="m-name" error={formState.errors.name?.message}>
        <input id="m-name" {...register('name')} autoFocus />
      </Field>
      <Field label="Описание" htmlFor="m-desc" error={formState.errors.description?.message}>
        <textarea id="m-desc" rows={3} {...register('description')} />
      </Field>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={create.isPending}>
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать draft'}
        </button>
      </div>
    </form>
  );
}

export function ModelsPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get('status') ?? '') as ModelStatus | '';
  const q = useModels(status);
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();

  const cols: Column<InfraModel>[] = [
    { key: 'name', header: 'Название', render: (m) => <Link to={`/models/${m.id}`}>{m.name}</Link> },
    { key: 'status', header: 'Статус', render: (m) => <StatusBadge status={m.status} /> },
    { key: 'v', header: 'Версия', align: 'right', render: (m) => m.version ?? '—' },
    { key: 'comp', header: 'Компоненты', align: 'right', render: (m) => m.components?.length ?? (m.component_count as number | undefined) ?? '—' },
    { key: 'checksum', header: 'Checksum', render: (m) => <Checksum value={m.checksum} /> },
    { key: 'id', header: 'ID', render: (m) => <Id value={m.id} /> },
    { key: 'upd', header: 'Изменена', render: (m) => <DateTime value={m.updated_at ?? m.created_at} /> },
  ];

  return (
    <>
      <PageHeader
        title="Инфраструктурные модели"
        subtitle="Жизненный цикл: draft → submitted → published → archived"
        actions={can('model.create') && <button className="btn btn--primary" onClick={() => setOpen(true)}>Новая модель</button>}
      />
      <Card>
        <div className="toolbar">
          <label htmlFor="status-filter">Статус</label>
          <select
            id="status-filter"
            value={status}
            onChange={(e) => {
              const v = e.target.value;
              setParams(v ? { status: v } : {}, { replace: true });
            }}
          >
            <option value="">Все</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          {q.data && <span className="muted small">Найдено: {q.data.total ?? q.data.items.length}</span>}
        </div>
        <DataTable
          caption="Инфраструктурные модели"
          columns={cols}
          rows={q.data?.items}
          rowKey={(m) => m.id}
          loading={q.isFetching}
          error={q.error}
          onRetry={() => q.refetch()}
          empty={status ? `Нет моделей со статусом ${status}` : 'Моделей пока нет'}
          onRowClick={(m) => navigate(`/models/${m.id}`)}
        />
      </Card>
      <Modal open={open} title="Новая инфраструктурная модель (draft)" onClose={() => setOpen(false)}>
        <CreateModelForm
          onDone={(m) => {
            setOpen(false);
            toast('Draft создан');
            navigate(`/models/${m.id}`);
          }}
        />
      </Modal>
    </>
  );
}
