import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { PAGE_MAX, useCreateModel, useModels } from '../api/queries';
import type { ModelRead, ModelStatus } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Checksum, DateTime, Field, Id, Modal, PageHeader, Pager, Spinner, StatusBadge, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

// Значения enum ModelRead.status из OpenAPI 0.17.0-working
const STATUSES: ModelStatus[] = ['draft', 'validating', 'published', 'archived'];

// Ограничения ModelCreate
const makeCreateSchema = () =>
  z.object({
    name: z.string().trim().min(1, t('infra.mpErrName')).max(200, t('infra.mpErrName200')),
    description: z.string().trim().max(2000, t('infra.mpErrDesc2000')),
  });
type CreateForm = z.infer<ReturnType<typeof makeCreateSchema>>;

function CreateModelForm({ onDone }: { onDone: (m: ModelRead) => void }) {
  const create = useCreateModel();
  const { register, handleSubmit, formState } = useForm<CreateForm>({ resolver: zodResolver(makeCreateSchema()), defaultValues: { name: '', description: '' } });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const m = await create.mutateAsync({ name: v.name, description: v.description || null }).catch(() => null);
        if (m) onDone(m);
      })}
    >
      <ErrorPanel error={create.error} compact />
      <Field label={t('infra.mpName')} htmlFor="m-name" error={formState.errors.name?.message}>
        <input id="m-name" {...register('name')} autoFocus />
      </Field>
      <Field label={t('infra.mpDescription')} htmlFor="m-desc" error={formState.errors.description?.message}>
        <textarea id="m-desc" rows={3} {...register('description')} />
      </Field>
      <p className="small muted">{t('infra.mpCreateNote')}</p>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={create.isPending}>
          {create.isPending ? <Spinner inline label={t('infra.mpCreating')} /> : t('infra.mpCreateDraft')}
        </button>
      </div>
    </form>
  );
}

export function ModelsPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get('status') ?? '') as ModelStatus | '';
  const offset = Math.max(0, Number(params.get('offset')) || 0);
  const q = useModels(offset);
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();

  // В контракте нет фильтра по статусу — фильтруем загруженную страницу
  const rows = q.data?.items.filter((m) => !status || m.status === status);

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };

  const cols: Column<ModelRead>[] = [
    { key: 'name', header: t('infra.mpName'), render: (m) => <Link to={`/console/infrastructure/models/${m.id}`}>{localizeData(m.name)}</Link> },
    { key: 'status', header: t('infra.mpStatus'), render: (m) => <StatusBadge status={m.status} /> },
    { key: 'v', header: t('infra.mpVersion'), align: 'right', render: (m) => `v${m.version_no}` },
    { key: 'checksum', header: t('infra.mpChecksum'), render: (m) => <Checksum value={m.checksum} /> },
    { key: 'id', header: 'ID', render: (m) => <Id value={m.id} /> },
    { key: 'upd', header: t('infra.mpUpdated'), render: (m) => <DateTime value={m.updated_at} /> },
  ];

  return (
    <>
      <PageHeader
        title={t('infra.mpTitle')}
        subtitle={t('infra.mpSubtitle')}
        actions={can('POST /api/v1/models') && <button className="btn btn--primary" onClick={() => setOpen(true)}>{t('infra.mpNewModel')}</button>}
      />
      <Card>
        <div className="toolbar">
          <label htmlFor="status-filter">{t('infra.mpStatus')}</label>
          <select id="status-filter" value={status} onChange={(e) => setParam('status', e.target.value)}>
            <option value="">{t('infra.mpAll')}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{statusText(s)}</option>)}
          </select>
          {q.data && <span className="muted small">{status ? t('infra.mpTotalFiltered', { n: q.data.total, status, m: rows?.length ?? 0 }) : t('infra.mpTotal', { n: q.data.total })}</span>}
        </div>
        <DataTable
          caption={t('infra.mpTitle')}
          columns={cols}
          rows={rows}
          rowKey={(m) => m.id}
          loading={q.isFetching}
          error={q.error}
          onRetry={() => q.refetch()}
          empty={status ? t('infra.mpNoneWithStatus', { status }) : t('infra.mpNone')}
          onRowClick={(m) => navigate(`/console/infrastructure/models/${m.id}`)}
        />
        {q.data && <Pager offset={offset} limit={PAGE_MAX} total={q.data.total} onChange={(o) => setParam('offset', o ? String(o) : '')} />}
      </Card>
      <Modal open={open} title={t('infra.mpNewModalTitle')} onClose={() => setOpen(false)}>
        <CreateModelForm
          onDone={(m) => {
            setOpen(false);
            toast(t('infra.mpDraftCreated'));
            navigate(`/console/infrastructure/models/${m.id}`);
          }}
        />
      </Modal>
    </>
  );
}
