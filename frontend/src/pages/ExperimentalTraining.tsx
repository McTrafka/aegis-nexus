// 0.21.0 (issue #93): экспериментальное обучение на внешнем наборе под управлением держателя права experimental_ml.
// Решение Project Lead (2026-11-29): aegisadmin один оформляет mapping, запускает подготовку данных и обучение;
// второго одобряющего нет. Сервер проверяет право (по id учётной записи), данные и переключатель на каждом шаге.
// Результат помечен «Эксперимент · внешние данные · не проверено»: это не модель реестра, он не подключён
// к inference, моделированию и рискам. Значения набора не запрашиваются и не показываются — только агрегаты и checksum.

import { useState } from 'react';
import { useExperimentalReadiness, usePrepare, usePreparations, useStartTrainingRun, useTrainingRuns } from '../api/queries';
import type { ExperimentalTrainingRunRead, ExternalDatasetVersionRead } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { Icon } from '../components/Icon';
import { useToast } from '../components/Toast';
import { Card, Checksum, ConfirmDialog, DateTime, Modal, Notice, Spinner, StatusBadge } from '../components/ui';
import { blockerLabel, EXPERIMENT_LABEL, experimentGate, failureLabel, RUN_STATUS_LABEL, runMetrics } from '../lib/experimentalTraining';
import { suggestMapping } from '../lib/featureMapping';
import { MappingEditor } from './FeatureMapping';

const OP_READ = 'GET /api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness' as const;
const OP_MAPPING = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings' as const;
const OP_TRAIN = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/training-runs' as const;
const SEED = 20261129;

export function ExperimentLabel() {
  return <span className="badge badge--warn" data-testid="experiment-label" title="Результат не проверен и нигде не используется">{EXPERIMENT_LABEL}</span>;
}

function preparationLabel(status: string | null | undefined): string {
  if (!status) return 'не запускалась';
  return RUN_STATUS_LABEL[status as ExperimentalTrainingRunRead['status']]?.toLowerCase() ?? status;
}

function RunItem({ run }: { run: ExperimentalTrainingRunRead }) {
  const metrics = runMetrics(run);
  return (
    <li className="run-item">
      <div className="run-item__status">
        <StatusBadge status={run.status} label={RUN_STATUS_LABEL[run.status]} />
        <ExperimentLabel />
        <span className="muted small"><DateTime value={run.created_at} /></span>
      </div>
      {run.failure_code ? (
        <p className="small" title={run.failure_code}><Icon name="alert" size={14} /> {failureLabel(run.failure_code)}</p>
      ) : (
        <dl className="run-item__metrics">
          <dt>Validation</dt><dd>{metrics.validation}</dd>
          <dt>Test</dt><dd>{metrics.test}</dd>
        </dl>
      )}
      <div className="run-item__meta">
        <span>seed {run.seed}</span>
        <span>Артефакт <Checksum value={run.artifact_checksum} /></span>
      </div>
    </li>
  );
}

export function ExperimentalTrainingCard({ v }: { v: ExternalDatasetVersionRead }) {
  const { can } = useAuth();
  const toast = useToast();
  const allowed = can(OP_READ);
  const readiness = useExperimentalReadiness(v.id, allowed);
  const runs = useTrainingRuns(v.id, allowed);
  const preparations = usePreparations(v.id, allowed);
  const prepare = usePrepare(v.id);
  const start = useStartTrainingRun(v.id);
  const [dialog, setDialog] = useState<null | 'mapping' | 'prepare' | 'train'>(null);
  if (!allowed) return null;
  const r = readiness.data;
  const close = () => { setDialog(null); prepare.reset(); start.reset(); };
  const holderActions = can(OP_MAPPING) && can(OP_TRAIN) && !!r?.granted;
  const gates = { mapping: experimentGate(r, 'mapping'), prepare: experimentGate(r, 'prepare'), train: experimentGate(r, 'train') };
  const preparing = preparations.data?.items.some((j) => j.mapping_id === r?.approved_mapping_id && (j.status === 'queued' || j.status === 'running'));


  return (
    <Card title="Экспериментальное обучение" actions={<ExperimentLabel />}>
      <div data-testid="experimental-training">
        <Notice tone="warn">
          Запускает только учётная запись с правом <code>experimental_ml</code>; роль администратора его не даёт.
          Сохраняются метрики и контрольные суммы. Модель не попадает в реестр и не используется для inference, моделирования и рисков.
        </Notice>
        {readiness.isLoading && <Spinner />}
        {readiness.error && <ErrorPanel error={readiness.error} onRetry={() => readiness.refetch()} />}
        {r && (
          <ul className="checklist" data-testid="experimental-readiness">
            <li data-testid="experimental-granted" data-passed={r.granted ? 'true' : 'false'}>
              <Icon name={r.granted ? 'check' : 'alert'} size={14} /> {r.granted ? 'У вашей учётной записи есть право experimental_ml' : 'У вашей учётной записи нет права experimental_ml'}
            </li>
            <li data-testid="experimental-eligible" data-passed={r.eligible ? 'true' : 'false'}>
              <Icon name={r.eligible ? 'check' : 'alert'} size={14} /> {r.eligible ? 'Набор прошёл проверки данных' : `Проверки данных: ${r.blockers.map((b) => blockerLabel(b.code)).join('; ')}`}
            </li>
            <li data-testid="experimental-enabled" data-passed={r.experimental_training_enabled ? 'true' : 'false'}>
              <Icon name={r.experimental_training_enabled ? 'check' : 'alert'} size={14} /> {r.experimental_training_enabled ? 'Обучение включено на сервере и в базе данных' : 'Обучение выключено (флаг сервера или переключатель базы данных)'}
            </li>
            <li data-passed={r.approved_mapping_id ? 'true' : 'false'}>
              <Icon name={r.approved_mapping_id ? 'check' : 'alert'} size={14} /> Mapping держателя: {r.approved_mapping_id ? 'утверждён' : 'нет'}
            </li>
            <li data-passed={r.preparation_status === 'succeeded' ? 'true' : 'false'}>
              <Icon name={r.preparation_status === 'succeeded' ? 'check' : 'alert'} size={14} /> Подготовка данных: {preparationLabel(r.preparation_status)}
            </li>
          </ul>
        )}
        {r && !r.granted && (
          <Notice tone="info"><span data-testid="experimental-not-granted">Действия доступны только учётной записи с правом experimental_ml.</span></Notice>
        )}
        {holderActions && (
          <div className="form__actions form__actions--start">
            <button type="button" className="btn btn--sm" data-testid="experimental-mapping" disabled={!gates.mapping.allowed} onClick={() => setDialog('mapping')}>Оформить mapping</button>
            <button type="button" className="btn btn--sm" data-testid="experimental-prepare" disabled={!gates.prepare.allowed || preparing} onClick={() => setDialog('prepare')}>Подготовить данные</button>
            <button type="button" className="btn btn--sm btn--accent" data-testid="experimental-train" disabled={!gates.train.allowed} onClick={() => setDialog('train')}>Запустить эксперимент</button>
          </div>
        )}
        <h3 className="card__subtitle">Прогоны</h3>
        {runs.isLoading && <Spinner />}
        {runs.error && <ErrorPanel error={runs.error} onRetry={() => runs.refetch()} />}
        {runs.data && runs.data.items.length === 0 && <p className="empty">Прогонов ещё не было</p>}
        {runs.data && runs.data.items.length > 0 && (
          <ul className="run-list" aria-label="Экспериментальные прогоны обучения">
            {runs.data.items.map((x) => <RunItem key={x.id} run={x} />)}
          </ul>
        )}
      </div>

      <Modal open={dialog === 'mapping'} title="Mapping держателя права experimental_ml" onClose={close}>
        {dialog === 'mapping' && (
          <MappingEditor v={v} initial={suggestMapping(v)} mapping={null} etag={null} holder
            onDone={() => { toast('Mapping утверждён держателем права'); close(); }} />
        )}
      </Modal>
      <ConfirmDialog open={dialog === 'prepare'} title="Подготовить данные?" confirmLabel="Поставить в очередь" busy={prepare.isPending}
        onCancel={close}
        onConfirm={() => r?.approved_mapping_id && prepare.mutate(r.approved_mapping_id, { onSuccess: () => { toast('Подготовка данных поставлена в очередь'); close(); } })}>
        <p>Worker разобьёт набор на train / validation / test по группам и рассчитает предобработку только на train. Сервер повторно проверит ваше право.</p>
        {prepare.error ? <ErrorPanel error={prepare.error} compact /> : null}
      </ConfirmDialog>
      <ConfirmDialog open={dialog === 'train'} title="Запустить экспериментальное обучение?" confirmLabel="Запустить" busy={start.isPending}
        onCancel={close}
        onConfirm={() => r?.approved_mapping_id && r.preparation_id && start.mutate(
          { mapping_id: r.approved_mapping_id, preparation_id: r.preparation_id, seed: SEED, alpha: 1 },
          { onSuccess: () => { toast('Экспериментальное обучение поставлено в очередь'); close(); } },
        )}>
        <p>Ridge-регрессия в worker на подготовленном разбиении, seed {SEED}. Результат: <ExperimentLabel /> — метрики на validation и test и checksum артефакта.</p>
        {start.error ? <ErrorPanel error={start.error} compact /> : null}
      </ConfirmDialog>
    </Card>
  );
}
