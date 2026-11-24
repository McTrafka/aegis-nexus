// V14.6b: задачи подготовки данных внешнего датасета.
// Операции /api/v1/ml/external-training/.../preparations (OpenAPI 0.17.0-working).
// Это подготовка данных, а не обучение: worker делает разбиение по группам и считает параметры
// предобработки только на train. Здесь нет запуска обучения, моделей, inference и публикации;
// значения датасета не запрашиваются и не показываются — только агрегаты и checksum.

import { useState } from 'react';
import { useCancelPreparation, useMlCapabilities, usePrepare, usePreparations, useTrainingEligibility } from '../api/queries';
import type { ExternalDatasetVersionRead, PrepJobRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { DataTable, type Column } from '../components/DataTable';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Notice, StatusBadge } from '../components/ui';
import { accountingHolds, PREP_FAILURE_LABEL, PREP_STATUS_LABEL, prepareGate, splitSummary } from '../lib/preparation';

const OP_LIST = 'GET /api/v1/ml/external-training/dataset-versions/{version_id}/preparations' as const;
const OP_RUN = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/preparations' as const;
const OP_CANCEL = 'POST /api/v1/ml/external-training/preparations/{job_id}/cancel' as const;

function workerEnabled(caps: unknown): boolean {
  const external = (caps as { approved_external?: { worker?: unknown } } | undefined)?.approved_external;
  return external?.worker === true;
}

export function PreparationJobsCard({ v }: { v: ExternalDatasetVersionRead }) {
  const { can } = useAuth();
  const toast = useToast();
  const allowed = can(OP_LIST);
  const jobs = usePreparations(v.id, allowed);
  const eligibility = useTrainingEligibility(allowed ? v.id : null);
  const caps = useMlCapabilities();
  const prepare = usePrepare(v.id);
  const cancel = useCancelPreparation(v.id);
  const [dialog, setDialog] = useState<null | { kind: 'run' } | { kind: 'cancel'; job: PrepJobRead }>(null);
  if (!allowed) return null;

  const canRun = can(OP_RUN);
  const canCancel = can(OP_CANCEL);
  const enabled = workerEnabled(caps.data);
  const approved = eligibility.data?.approved_mapping ?? null;
  const gate = prepareGate({ canRun, workerEnabled: enabled, approvedMappingId: approved?.id, jobs: jobs.data?.items });
  const close = () => { setDialog(null); prepare.reset(); cancel.reset(); };

  const cols: Column<PrepJobRead>[] = [
    { key: 'at', header: 'Создана', render: (j) => <DateTime value={j.created_at} /> },
    { key: 's', header: 'Статус', render: (j) => <StatusBadge status={j.status} label={PREP_STATUS_LABEL[j.status]} /> },
    { key: 'a', header: 'Попытка', render: (j) => `${j.attempt} из ${j.max_attempts}` },
    { key: 'r', header: 'Строки (агрегаты)', render: (j) => splitSummary(j.result) },
    { key: 'g', header: 'Группы', render: (j) => (j.result ? `${j.result.groups.total} · пересечение ${j.result.group_overlap}` : '—') },
    {
      key: 'f', header: 'Итог', render: (j) => (j.failure_code
        ? <span title={j.failure_code}><Icon name="alert" size={14} /> {PREP_FAILURE_LABEL[j.failure_code]}</span>
        : j.result ? <span>{accountingHolds(j.result) ? 'учёт строк сошёлся' : 'учёт строк не сошёлся'} · <Checksum value={j.result_checksum} /></span> : '—'),
    },
    {
      key: 'x', header: '', render: (j) => (canCancel && j.status === 'queued'
        ? <button type="button" className="btn btn--sm btn--danger" onClick={(e) => { e.stopPropagation(); setDialog({ kind: 'cancel', job: j }); }}>Отменить</button>
        : null),
    },
  ];

  return (
    <Card title="Подготовка данных (не обучение)" actions={canRun ? (
      <button type="button" className="btn btn--sm" disabled={!gate.allowed} onClick={() => setDialog({ kind: 'run' })}>Поставить задачу подготовки</button>
    ) : undefined}>
      <Notice tone="info">
        Подготовка данных разбивает версию на train / validation / test по группам и рассчитывает параметры предобработки только на train.
        Модель не обучается, inference и публикация недоступны (training_enabled: false). Сохраняются только агрегаты и checksum — без значений датасета.
      </Notice>
      {!enabled && <Notice tone="warn">Worker подготовки отключён на сервере: задачи можно просматривать, но не ставить.</Notice>}
      {canRun && !gate.allowed && enabled && <ul className="na__list">{gate.reasons.map((r) => <li key={r}><Icon name="alert" size={14} /> {r}</li>)}</ul>}
      <DataTable caption="Задачи подготовки данных" columns={cols} rows={jobs.data?.items} rowKey={(j) => j.id} loading={jobs.isLoading}
        error={jobs.error} onRetry={() => jobs.refetch()} empty="Задач подготовки ещё не было" />

      <ConfirmDialog open={dialog?.kind === 'run'} title="Поставить задачу подготовки данных?" confirmLabel="Поставить в очередь" busy={prepare.isPending}
        onCancel={close}
        onConfirm={() => approved && prepare.mutate(approved.id, { onSuccess: () => { toast('Задача подготовки данных поставлена в очередь'); close(); } })}>
        <p>Будет подготовлен утверждённый mapping v{approved?.version_no} (<Checksum value={approved?.mapping_checksum} />). Worker проверит checksum mapping, профиля, политики, файла и конфигурации; при любом расхождении задача завершится ошибкой.</p>
        <p className="small">Это не обучение: модель не создаётся, результат — только агрегаты разбиения и checksum.</p>
        {prepare.error ? <ErrorPanel error={prepare.error} compact /> : null}
      </ConfirmDialog>

      <ConfirmDialog open={dialog?.kind === 'cancel'} title="Отменить задачу подготовки?" confirmLabel="Отменить задачу" danger busy={cancel.isPending}
        onCancel={close}
        onConfirm={() => dialog?.kind === 'cancel' && cancel.mutate(dialog.job.id, { onSuccess: () => { toast('Задача подготовки отменена'); close(); } })}>
        <p>Отменить можно только задачу в очереди. Отмена окончательна; при необходимости поставьте новую задачу.</p>
        {cancel.error ? <ErrorPanel error={cancel.error} compact /> : null}
      </ConfirmDialog>
    </Card>
  );
}
