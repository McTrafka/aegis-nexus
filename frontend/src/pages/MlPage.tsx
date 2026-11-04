import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useCreateDataset, useMlCapabilities, useMlDatasets, useMlModels, usePredict, usePublishMlModel, useRuns, useTrainModel } from '../api/queries';
import type { MlDataset, MlModel, RiskBand } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, PageHeader, Spinner, StatusBadge, SyntheticBanner } from '../components/ui';
import { useToast } from '../components/Toast';
import { formatNumber } from '../lib/format';

const metric = (m: MlModel, k: 'mae' | 'rmse' | 'r2') => (m.metrics?.[k] ?? m[k]) as number | undefined;
const rows = (d: MlDataset) => d.row_count ?? d.rows;

const RISK_TEXT: Record<RiskBand, string> = {
  low: 'Низкий',
  medium: 'Средний',
  high: 'Высокий',
  critical: 'Критический',
};

// ---------- создание датасета ----------
const dsSchema = z.object({
  name: z.string().trim().min(1, 'Укажите название').max(200),
  max_runs: z.coerce.number().int().min(4, 'Минимум 4 запуска').max(1000, 'Максимум 1000 запусков'),
});
type DsForm = z.infer<typeof dsSchema>;

function CreateDatasetForm({ schemaVersion, onDone }: { schemaVersion?: string; onDone: () => void }) {
  const create = useCreateDataset();
  const { register, handleSubmit, formState } = useForm<DsForm>({ resolver: zodResolver(dsSchema), defaultValues: { name: '', max_runs: 200 } });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const ok = await create
          .mutateAsync({ name: v.name, max_runs: v.max_runs })
          .then(() => true)
          .catch(() => false);
        if (ok) onDone();
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={create.error} compact />
      <Field label="Название датасета" htmlFor="ds-name" error={formState.errors.name?.message}>
        <input id="ds-name" {...register('name')} autoFocus />
      </Field>
      <Field label="Максимум завершённых запусков" htmlFor="ds-max-runs" error={formState.errors.max_runs?.message} hint="Backend выберет последние synthetic-only результаты этой организации">
        <input id="ds-max-runs" type="number" min={4} max={1000} {...register('max_runs')} />
      </Field>
      {schemaVersion && <p className="small muted">Feature schema: <code>{schemaVersion}</code></p>}
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={create.isPending}>
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать датасет'}
        </button>
      </div>
    </form>
  );
}

// ---------- обучение ----------
const trainSchema = z.object({
  dataset_id: z.string().min(1, 'Выберите датасет'),
  algorithm: z.string().min(1, 'Выберите алгоритм'),
  name: z.string().trim().max(200).optional(),
});
type TrainValues = z.infer<typeof trainSchema>;

function TrainForm({ datasets, algorithms, onDone }: { datasets: MlDataset[]; algorithms: string[]; onDone: () => void }) {
  const train = useTrainModel();
  const { register, handleSubmit, formState } = useForm<TrainValues>({
    resolver: zodResolver(trainSchema),
    defaultValues: { dataset_id: datasets[0]?.id ?? '', algorithm: algorithms[0] ?? '', name: '' },
  });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const ok = await train.mutateAsync({ ...v, name: v.name || undefined }).then(() => true).catch(() => false);
        if (ok) onDone();
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={train.error} compact />
      <Field label="Датасет" htmlFor="t-ds" error={formState.errors.dataset_id?.message}>
        <select id="t-ds" {...register('dataset_id')}>
          <option value="">— выберите —</option>
          {datasets.map((d) => <option key={d.id} value={d.id}>{d.name ?? d.id.slice(0, 8)} · {rows(d) ?? '?'} строк</option>)}
        </select>
      </Field>
      <Field label="Алгоритм" htmlFor="t-alg" error={formState.errors.algorithm?.message} hint={!algorithms.length ? 'Capabilities не вернули список алгоритмов — введите вручную' : undefined}>
        {algorithms.length ? (
          <select id="t-alg" {...register('algorithm')}>
            {algorithms.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        ) : (
          <input id="t-alg" {...register('algorithm')} />
        )}
      </Field>
      <Field label="Название модели (необязательно)" htmlFor="t-name">
        <input id="t-name" {...register('name')} />
      </Field>
      <p className="small muted">Обучение выполняется локально на сервере AEGIS NEXUS, без внешних сервисов.</p>
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={train.isPending}>
          {train.isPending ? <Spinner inline label="Обучение…" /> : 'Обучить локально'}
        </button>
      </div>
    </form>
  );
}

// ---------- inference ----------
function PredictPanel({ models }: { models: MlModel[] }) {
  const runs = useRuns('completed');
  const predict = usePredict();
  const published = models.filter((m) => m.status === 'published');
  const [modelId, setModelId] = useState('');
  const [runId, setRunId] = useState('');
  const { can } = useAuth();
  const p = predict.data;

  return (
    <Card title="Inference для simulation run">
      {!can('ml.predict') ? (
        <Notice tone="warn">У вашей роли нет разрешения на inference.</Notice>
      ) : (
        <>
          <div className="form form--grid">
            <Field label="Опубликованная ML-модель" htmlFor="p-model" hint={!published.length ? 'Нет опубликованных моделей' : undefined}>
              <select id="p-model" value={modelId} onChange={(e) => { setModelId(e.target.value); predict.reset(); }}>
                <option value="">— выберите —</option>
                {published.map((m) => <option key={m.id} value={m.id}>{m.name ?? m.id.slice(0, 8)} · {m.algorithm ?? '?'}</option>)}
              </select>
            </Field>
            <Field label="Simulation run" htmlFor="p-run">
              <select id="p-run" value={runId} onChange={(e) => { setRunId(e.target.value); predict.reset(); }}>
                <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
                {runs.data?.items.map((r) => <option key={r.id} value={r.id}>{r.id.slice(0, 8)} · {r.mode ?? '?'} · {r.control_set_id ? 'Treated' : 'Baseline'}</option>)}
              </select>
            </Field>
          </div>
          <div className="form__actions">
            <button className="btn btn--primary" type="button" disabled={!modelId || !runId || predict.isPending} onClick={() => predict.mutate({ modelId, runId })}>
              {predict.isPending ? <Spinner inline label="Расчёт…" /> : 'Получить prediction'}
            </button>
          </div>
          <ErrorPanel error={predict.error} />
          {p && (
            <div className="prediction">
              <div className="prediction__score">
                <div className="stat__label">Predicted impact score</div>
                <div className="prediction__value">{formatNumber(p.predicted_impact_score)}</div>
              </div>
              <div>
                <div className="stat__label">Risk band</div>
                {p.risk_band ? (
                  <span className={`risk risk--${p.risk_band}`}>{p.risk_band} · {RISK_TEXT[p.risk_band] ?? ''}</span>
                ) : (
                  '—'
                )}
              </div>
              <div className="prediction__mark">SYNTHETIC ONLY · NOT FOR PRODUCTION DECISIONS</div>
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export function MlPage() {
  const caps = useMlCapabilities();
  const datasets = useMlDatasets();
  const models = useMlModels();
  const publish = usePublishMlModel();
  const { can } = useAuth();
  const toast = useToast();
  const [dsOpen, setDsOpen] = useState(false);
  const [trainOpen, setTrainOpen] = useState(false);
  const [toPublish, setToPublish] = useState<MlModel | null>(null);

  const algorithms = Array.isArray(caps.data?.algorithms)
    ? caps.data.algorithms.map(String)
    : caps.data?.algorithm
      ? [String(caps.data.algorithm)]
      : [];
  const schemaVersion = typeof caps.data?.feature_schema_version === 'string' ? caps.data.feature_schema_version : undefined;

  const dsCols: Column<MlDataset>[] = [
    { key: 'name', header: 'Датасет', render: (d) => d.name ?? '—' },
    { key: 'id', header: 'ID', render: (d) => <Id value={d.id} /> },
    { key: 'schema', header: 'Feature schema', render: (d) => <code>{d.feature_schema_version ?? '—'}</code> },
    { key: 'rows', header: 'Строк', align: 'right', render: (d) => formatNumber(rows(d), 0) },
    { key: 'checksum', header: 'Checksum', render: (d) => <Checksum value={d.checksum} /> },
    { key: 'created', header: 'Создан', render: (d) => <DateTime value={d.created_at} /> },
    { key: 'syn', header: '', render: () => <span className="tag tag--synthetic">SYNTHETIC</span> },
  ];
  const mCols: Column<MlModel>[] = [
    { key: 'name', header: 'Модель', render: (m) => m.name ?? <Id value={m.id} /> },
    { key: 'alg', header: 'Алгоритм', render: (m) => <code>{m.algorithm ?? '—'}</code> },
    { key: 'status', header: 'Статус', render: (m) => <StatusBadge status={m.status} /> },
    { key: 'mae', header: 'MAE', align: 'right', render: (m) => formatNumber(metric(m, 'mae'), 4) },
    { key: 'rmse', header: 'RMSE', align: 'right', render: (m) => formatNumber(metric(m, 'rmse'), 4) },
    { key: 'r2', header: 'R²', align: 'right', render: (m) => formatNumber(metric(m, 'r2'), 4) },
    { key: 'ds', header: 'Датасет', render: (m) => <Id value={m.dataset_id} /> },
    { key: 'created', header: 'Обучена', render: (m) => <DateTime value={m.created_at} /> },
    {
      key: 'act',
      header: '',
      render: (m) =>
        can('ml.publish') && m.status !== 'published' && m.status !== 'training' && m.status !== 'failed' ? (
          <button type="button" className="btn btn--sm" onClick={() => setToPublish(m)}>Publish</button>
        ) : null,
    },
  ];

  return (
    <>
      <PageHeader title="Synthetic ML" subtitle="Локальное обучение на синтетических результатах симуляций" />
      <SyntheticBanner />

      <div className="grid-2">
        <Card title="Capabilities">
          {caps.isLoading ? <Spinner /> : caps.error ? <ErrorPanel error={caps.error} onRetry={() => caps.refetch()} /> : (
            <KeyValue
              items={[
                ['ML включён', caps.data?.enabled === false ? 'нет' : 'да'],
                ['Synthetic only', String(caps.data?.synthetic_only ?? true)],
                ['Local execution', String(caps.data?.local_execution ?? true)],
                ['Feature schema', <code>{schemaVersion ?? '—'}</code>],
                ['Алгоритмы', algorithms.length ? algorithms.join(', ') : '—'],
              ]}
            />
          )}
        </Card>
        <PredictPanel models={models.data?.items ?? []} />
      </div>

      <Card title="Датасеты" actions={can('ml.dataset.create') && <button className="btn btn--sm btn--primary" onClick={() => setDsOpen(true)}>Создать датасет</button>}>
        <DataTable columns={dsCols} rows={datasets.data?.items} rowKey={(d) => d.id} loading={datasets.isFetching} error={datasets.error} onRetry={() => datasets.refetch()} empty="Датасетов нет" />
      </Card>

      <Card
        title="ML-модели"
        actions={can('ml.train') && (
          <button className="btn btn--sm btn--primary" disabled={!datasets.data?.items.length} title={!datasets.data?.items.length ? 'Сначала создайте датасет' : undefined} onClick={() => setTrainOpen(true)}>
            Обучить модель
          </button>
        )}
      >
        <ErrorPanel error={publish.error} compact />
        <DataTable columns={mCols} rows={models.data?.items} rowKey={(m) => m.id} loading={models.isFetching} error={models.error} onRetry={() => models.refetch()} empty="ML-моделей нет" />
      </Card>

      <Modal open={dsOpen} title="Новый synthetic-датасет" onClose={() => setDsOpen(false)}>
        <CreateDatasetForm schemaVersion={schemaVersion} onDone={() => { setDsOpen(false); toast('Датасет создан'); }} />
      </Modal>
      <Modal open={trainOpen} title="Локальное обучение модели" onClose={() => setTrainOpen(false)}>
        <TrainForm datasets={datasets.data?.items ?? []} algorithms={algorithms} onDone={() => { setTrainOpen(false); toast('Обучение запущено'); }} />
      </Modal>
      <ConfirmDialog
        open={!!toPublish}
        title="Опубликовать ML-модель?"
        busy={publish.isPending}
        confirmLabel="Publish"
        onCancel={() => setToPublish(null)}
        onConfirm={() =>
          toPublish &&
          publish.mutate(toPublish.id, {
            onSuccess: () => { setToPublish(null); toast('Модель опубликована'); },
            onError: () => setToPublish(null),
          })
        }
      >
        <p>Модель станет доступна для inference. Она обучена только на синтетических данных и не предназначена для production-решений.</p>
        {toPublish && (
          <KeyValue items={[['Алгоритм', toPublish.algorithm ?? '—'], ['R²', formatNumber(metric(toPublish, 'r2'), 4)], ['RMSE', formatNumber(metric(toPublish, 'rmse'), 4)]]} />
        )}
      </ConfirmDialog>
    </>
  );
}
