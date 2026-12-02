import type { ReactNode } from 'react';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useCreateDataset, useMlCapabilities, useMlDatasets, useMlModels, usePredict, usePublishMlModel, useRuns, useTrainModel } from '../api/queries';
import { useLabels } from '../api/useLabels';
import type { DatasetRead, MlModelRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { formatDateTime } from '../lib/format';
import { Card, Checksum, ConfirmDialog, DateTime, Field, Id, KeyValue, Modal, Notice, Spinner, StatusBadge, SyntheticBanner, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { flatten } from '../lib/csv';
import { formatNumber } from '../lib/format';
import { num } from '../lib/result';
import { capabilityLabel } from '../lib/labels';

/** metrics в MlModelRead — object без схемы; читаем известные ключи. */
const metric = (m: MlModelRead, ...keys: string[]) => {
  for (const k of keys) {
    const v = num(m.metrics[k]);
    if (v !== null) return v;
  }
  return null;
};

const RISK_TEXT: Record<string, string> = { low: 'Низкий', medium: 'Средний', high: 'Высокий', critical: 'Критический' };

// ---------- DatasetCreate: name (1..200), max_runs (4..1000, default 200) ----------
const dsSchema = z.object({
  name: z.string().trim().min(1, 'Укажите название').max(200),
  max_runs: z.string().trim().refine((v) => v === '' || (Number.isInteger(Number(v)) && Number(v) >= 4 && Number(v) <= 1000), 'Целое число от 4 до 1000'),
});
type DsForm = z.infer<typeof dsSchema>;

function CreateDatasetForm({ onDone }: { onDone: (d: DatasetRead) => void }) {
  const create = useCreateDataset();
  const { register, handleSubmit, formState } = useForm<DsForm>({ resolver: zodResolver(dsSchema), defaultValues: { name: 'Синтетический датасет', max_runs: '200' } });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const d = await create.mutateAsync({ name: v.name, ...(v.max_runs !== '' ? { max_runs: Number(v.max_runs) } : {}) }).catch(() => null);
        if (d) onDone(d);
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={create.error} compact />
      <Field label="Название датасета" htmlFor="ds-name" error={formState.errors.name?.message}>
        <input id="ds-name" {...register('name')} autoFocus />
      </Field>
      <Field label="Максимум запусков (max_runs)" htmlFor="ds-max" error={formState.errors.max_runs?.message} hint="Backend собирает датасет из последних завершённых синтетических симуляций (4…1000, по умолчанию 200)">
        <input id="ds-max" inputMode="numeric" {...register('max_runs')} />
      </Field>
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={create.isPending}>
          {create.isPending ? <Spinner inline label="Создание…" /> : 'Создать датасет'}
        </button>
      </div>
    </form>
  );
}

// ---------- TrainCreate: dataset_id, name (1..200), alpha (0.0001..10000, default 1.0) ----------
const trainSchema = z.object({
  dataset_id: z.string().min(1, 'Выберите датасет'),
  name: z.string().trim().min(1, 'Укажите название').max(200),
  alpha: z.string().trim().refine((v) => v === '' || (Number.isFinite(Number(v)) && Number(v) >= 0.0001 && Number(v) <= 10000), 'Число от 0.0001 до 10000'),
});
type TrainValues = z.infer<typeof trainSchema>;

function TrainForm({ datasets, algorithm, onDone }: { datasets: DatasetRead[]; algorithm: string | null; onDone: () => void }) {
  const train = useTrainModel();
  const { register, handleSubmit, formState } = useForm<TrainValues>({
    resolver: zodResolver(trainSchema),
    defaultValues: { dataset_id: datasets[0]?.id ?? '', name: 'Локальная модель риска', alpha: '1.0' },
  });
  return (
    <form
      className="form"
      noValidate
      onSubmit={handleSubmit(async (v) => {
        const ok = await train
          .mutateAsync({ dataset_id: v.dataset_id, name: v.name, ...(v.alpha !== '' ? { alpha: Number(v.alpha) } : {}) })
          .then(() => true)
          .catch(() => false);
        if (ok) onDone();
      })}
    >
      <SyntheticBanner compact />
      <ErrorPanel error={train.error} compact />
      <Field label="Датасет" htmlFor="t-ds" error={formState.errors.dataset_id?.message}>
        <select id="t-ds" {...register('dataset_id')}>
          <option value="">— выберите —</option>
          {datasets.map((d) => <option key={d.id} value={d.id}>{d.name} · v{d.version_no} · {d.row_count} строк · {statusText(d.validation_status)}</option>)}
        </select>
      </Field>
      <Field label="Название модели" htmlFor="t-name" error={formState.errors.name?.message}>
        <input id="t-name" {...register('name')} />
      </Field>
      <Field label="alpha (регуляризация)" htmlFor="t-alpha" error={formState.errors.alpha?.message} hint="0.0001…10000, по умолчанию 1.0">
        <input id="t-alpha" inputMode="decimal" {...register('alpha')} />
      </Field>
      <p className="small muted">Алгоритм задаётся backend{algorithm ? `: ${algorithm}` : ''}. Обучение выполняется локально, без внешних сервисов.</p>
      <div className="form__actions">
        <button className="btn btn--primary" type="submit" disabled={train.isPending}>
          {train.isPending ? <Spinner inline label="Обучение…" /> : 'Обучить локально'}
        </button>
      </div>
    </form>
  );
}

// ---------- inference ----------
function PredictPanel({ models }: { models: MlModelRead[] }) {
  const runs = useRuns();
  const labels = useLabels();
  const predict = usePredict();
  const published = models.filter((m) => m.status === 'published');
  const completed = (runs.data?.items ?? []).filter((r) => r.status === 'completed');
  const [modelId, setModelId] = useState('');
  const [runId, setRunId] = useState('');
  const { can } = useAuth();
  const p = predict.data;

  return (
    <Card title="Прогноз (inference) для запуска моделирования">
      {!can('POST /api/v1/ml/models/{model_id}/predictions') ? (
        <Notice tone="warn">У вашей роли нет разрешения на получение прогноза.</Notice>
      ) : (
        <>
          <div className="form form--grid">
            <Field label="Опубликованная ML-модель" htmlFor="p-model" hint={!published.length ? 'Нет опубликованных моделей' : undefined}>
              <select id="p-model" value={modelId} onChange={(e) => { setModelId(e.target.value); predict.reset(); }}>
                <option value="">— выберите —</option>
                {published.map((m) => <option key={m.id} value={m.id}>{m.name} · v{m.version_no} · {m.algorithm}</option>)}
              </select>
            </Field>
            <Field label={`Запуск моделирования (${statusText('completed')})`} htmlFor="p-run">
              <select id="p-run" value={runId} onChange={(e) => { setRunId(e.target.value); predict.reset(); }}>
                <option value="">{runs.isLoading ? 'Загрузка…' : '— выберите —'}</option>
                {completed.map((r) => <option key={r.id} value={r.id}>{labels.run(r)} · {formatDateTime(r.created_at)}</option>)}
              </select>
            </Field>
          </div>
          <div className="form__actions">
            <button className="btn" type="button" disabled={!modelId || !runId || predict.isPending} onClick={() => predict.mutate({ modelId, runId })}>
              {predict.isPending ? <Spinner inline label="Расчёт…" /> : 'Получить прогноз'}
            </button>
          </div>
          <ErrorPanel error={predict.error} />
          {p && (
            <>
              <div className="prediction">
                <div>
                  <div className="stat__label">Прогноз показателя последствий (impact score)</div>
                  <div className="prediction__value">{formatNumber(p.predicted_impact_score)}</div>
                </div>
                <div>
                  <div className="stat__label">Уровень риска</div>
                  <span className={`risk risk--${p.risk_band}`}>{p.risk_band}{RISK_TEXT[p.risk_band] ? ` · ${RISK_TEXT[p.risk_band]}` : ''}</span>
                </div>
                <div className="prediction__mark">ТОЛЬКО СИНТЕТИЧЕСКИЕ ДАННЫЕ · НЕ ДЛЯ РАБОЧИХ РЕШЕНИЙ</div>
              </div>
              <KeyValue
                items={[
                  ['Статус проверки', statusText(p.validation_status)],
                  ['Контрольная сумма признаков', <Checksum value={p.feature_checksum} />],
                  ['Контрольная сумма прогноза', <Checksum value={p.prediction_checksum} />],
                  ['Создан', <DateTime value={p.created_at} />],
                ]}
              />
            </>
          )}
        </>
      )}
    </Card>
  );
}

/** Synthetic ML — блок страницы «Риски и реагирование». */
export function MlSection() {
  const caps = useMlCapabilities();
  const datasets = useMlDatasets();
  const models = useMlModels();
  const publish = usePublishMlModel();
  const { can } = useAuth();
  const toast = useToast();
  const [dsOpen, setDsOpen] = useState(false);
  const [trainOpen, setTrainOpen] = useState(false);
  const [toPublish, setToPublish] = useState<MlModelRead | null>(null);

  // ml-capabilities — object без схемы; backend отдаёт algorithm строкой
  const algorithm = typeof caps.data?.algorithm === 'string' ? caps.data.algorithm : null;
  const capRows = caps.data ? flatten(caps.data).filter(([k]) => k !== 'algorithm') : [];

  const dsCols: Column<DatasetRead>[] = [
    { key: 'name', header: 'Датасет', render: (d) => d.name },
    { key: 'v', header: 'Версия', render: (d) => `v${d.version_no}` },
    { key: 'id', header: 'ID', render: (d) => <Id value={d.id} /> },
    { key: 'schema', header: 'Схема признаков', render: (d) => <code>{d.feature_schema_version}</code> },
    { key: 'rows', header: 'Строк', align: 'right', render: (d) => formatNumber(d.row_count, 0) },
    { key: 'val', header: 'Валидация', render: (d) => <StatusBadge status={d.validation_status} /> },
    { key: 'checksum', header: 'Контрольная сумма', render: (d) => <Checksum value={d.checksum} /> },
    { key: 'created', header: 'Создан', render: (d) => <DateTime value={d.created_at} /> },
    { key: 'syn', header: '', render: () => <span className="tag tag--synthetic nowrap">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span> },
  ];
  const mCols: Column<MlModelRead>[] = [
    { key: 'name', header: 'Модель', render: (m) => `${m.name} · v${m.version_no}` },
    { key: 'alg', header: 'Алгоритм', render: (m) => <code className="nowrap">{m.algorithm}</code> },
    { key: 'status', header: 'Статус', render: (m) => <StatusBadge status={m.status} /> },
    { key: 'mae', header: 'MAE', align: 'right', render: (m) => formatNumber(metric(m, 'mae', 'MAE'), 4) },
    { key: 'rmse', header: 'RMSE', align: 'right', render: (m) => formatNumber(metric(m, 'rmse', 'RMSE'), 4) },
    { key: 'r2', header: 'R²', align: 'right', render: (m) => formatNumber(metric(m, 'r2', 'R2', 'r_squared'), 4) },
    { key: 'schema', header: 'Схема признаков', render: (m) => <code>{m.feature_schema_version}</code> },
    { key: 'ds', header: 'Датасет', render: (m) => <Id value={m.dataset_id} /> },
    { key: 'created', header: 'Обучена', render: (m) => <DateTime value={m.created_at} /> },
    {
      key: 'act',
      header: '',
      render: (m) =>
        can('POST /api/v1/ml/models/{model_id}/publish') && m.status === 'draft' ? (
          <button type="button" className="btn btn--sm" onClick={() => setToPublish(m)}>Опубликовать</button>
        ) : null,
    },
  ];

  return (
    <>
      <h2 className="section-title" id="ml">Синтетическая ML-модель — прогноз воздействия</h2>
      <SyntheticBanner />

      <div className="grid-2">
        <Card title="Возможности">
          {caps.isLoading ? (
            <Spinner />
          ) : caps.error ? (
            <ErrorPanel error={caps.error} onRetry={() => caps.refetch()} />
          ) : (
            <KeyValue
              items={[
                ['Алгоритм', algorithm ? <code>{algorithm}</code> : '—'],
                ...capRows.map(([k, v]) => [<span key={k} title={k}>{capabilityLabel(k)}</span>, v === null || v === undefined ? '—' : v === true ? 'да' : v === false ? 'нет' : statusText(String(v))] as [ReactNode, ReactNode]),
              ]}
            />
          )}
        </Card>
        <PredictPanel models={models.data?.items ?? []} />
      </div>

      <Card title="Датасеты" actions={can('POST /api/v1/ml/datasets') && <button className="btn btn--sm" onClick={() => setDsOpen(true)}>Создать датасет</button>}>
        <DataTable columns={dsCols} rows={datasets.data?.items} rowKey={(d) => d.id} loading={datasets.isFetching} error={datasets.error} onRetry={() => datasets.refetch()} empty="Датасетов нет" />
      </Card>

      <Card
        title="ML-модели"
        actions={
          can('POST /api/v1/ml/models/train') && (
            <button className="btn btn--sm" disabled={!datasets.data?.items.length} title={!datasets.data?.items.length ? 'Сначала создайте датасет' : undefined} onClick={() => setTrainOpen(true)}>
              Обучить модель
            </button>
          )
        }
      >
        <ErrorPanel error={publish.error} compact />
        <DataTable columns={mCols} rows={models.data?.items} rowKey={(m) => m.id} loading={models.isFetching} error={models.error} onRetry={() => models.refetch()} empty="ML-моделей нет" />
      </Card>

      <Modal open={dsOpen} title="Новый синтетический датасет" onClose={() => setDsOpen(false)}>
        <CreateDatasetForm onDone={(d) => { setDsOpen(false); toast(`Датасет создан: ${d.row_count} строк`); }} />
      </Modal>
      <Modal open={trainOpen} title="Локальное обучение модели" onClose={() => setTrainOpen(false)}>
        <TrainForm datasets={datasets.data?.items ?? []} algorithm={algorithm} onDone={() => { setTrainOpen(false); toast('Модель обучена'); }} />
      </Modal>
      <ConfirmDialog
        open={!!toPublish}
        title="Опубликовать ML-модель?"
        busy={publish.isPending}
        confirmLabel="Опубликовать"
        onCancel={() => setToPublish(null)}
        onConfirm={() => toPublish && publish.mutate(toPublish.id, { onSuccess: () => toast('Модель опубликована'), onSettled: () => setToPublish(null) })}
      >
        <p>Модель станет доступна для получения прогноза. Она обучена только на синтетических данных и не предназначена для рабочих решений.</p>
        {toPublish && (
          <KeyValue items={[['Алгоритм', toPublish.algorithm], ['R²', formatNumber(metric(toPublish, 'r2', 'R2', 'r_squared'), 4)], ['RMSE', formatNumber(metric(toPublish, 'rmse', 'RMSE'), 4)]]} />
        )}
      </ConfirmDialog>
    </>
  );
}
