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
import { blockerLabel, experimentGate, failureLabel, RUN_STATUS_LABEL, runMetrics } from '../lib/experimentalTraining';
import { suggestMapping } from '../lib/featureMapping';
import { MappingEditor } from './FeatureMapping';
import { t } from '../i18n/core';

const OP_READ = 'GET /api/v1/ml/external-training/dataset-versions/{version_id}/experimental-readiness' as const;
const OP_MAPPING = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/experimental-mappings' as const;
const OP_TRAIN = 'POST /api/v1/ml/external-training/dataset-versions/{version_id}/training-runs' as const;
const SEED = 20261129;

export function ExperimentLabel() {
  return <span className="badge badge--warn" data-testid="experiment-label" title={t('ml.expLabelTitle')}>{t('ml.expLabel')}</span>;
}

function preparationLabel(status: string | null | undefined): string {
  if (!status) return t('ml.expNotRun');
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
        <span>{t('ml.expArtifact')} <Checksum value={run.artifact_checksum} /></span>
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
    <Card title={t('ml.expTitle')} actions={<ExperimentLabel />}>
      <div data-testid="experimental-training">
        <Notice tone="warn">
          {t('ml.expNoticeA')} <code>experimental_ml</code>{t('ml.expNoticeB')}
        </Notice>
        {readiness.isLoading && <Spinner />}
        {readiness.error && <ErrorPanel error={readiness.error} onRetry={() => readiness.refetch()} />}
        {r && (
          <ul className="checklist" data-testid="experimental-readiness">
            <li data-testid="experimental-granted" data-passed={r.granted ? 'true' : 'false'}>
              <Icon name={r.granted ? 'check' : 'alert'} size={14} /> {r.granted ? t('ml.expGranted') : t('ml.expNotGranted')}
            </li>
            <li data-testid="experimental-eligible" data-passed={r.eligible ? 'true' : 'false'}>
              <Icon name={r.eligible ? 'check' : 'alert'} size={14} /> {r.eligible ? t('ml.expEligible') : t('ml.expChecks', { list: r.blockers.map((b) => blockerLabel(b.code)).join('; ') })}
            </li>
            <li data-testid="experimental-enabled" data-passed={r.experimental_training_enabled ? 'true' : 'false'}>
              <Icon name={r.experimental_training_enabled ? 'check' : 'alert'} size={14} /> {r.experimental_training_enabled ? t('ml.expEnabled') : t('ml.expDisabled')}
            </li>
            <li data-passed={r.approved_mapping_id ? 'true' : 'false'}>
              <Icon name={r.approved_mapping_id ? 'check' : 'alert'} size={14} /> {t('ml.expMappingState', { state: r.approved_mapping_id ? t('ml.expMappingApproved') : t('ml.no') })}
            </li>
            <li data-passed={r.preparation_status === 'succeeded' ? 'true' : 'false'}>
              <Icon name={r.preparation_status === 'succeeded' ? 'check' : 'alert'} size={14} /> {t('ml.expPrepState', { state: preparationLabel(r.preparation_status) })}
            </li>
          </ul>
        )}
        {r && !r.granted && (
          <Notice tone="info"><span data-testid="experimental-not-granted">{t('ml.expOnlyHolder')}</span></Notice>
        )}
        {holderActions && (
          <div className="form__actions form__actions--start">
            <button type="button" className="btn btn--sm" data-testid="experimental-mapping" disabled={!gates.mapping.allowed} onClick={() => setDialog('mapping')}>{t('ml.expMakeMapping')}</button>
            <button type="button" className="btn btn--sm" data-testid="experimental-prepare" disabled={!gates.prepare.allowed || preparing} onClick={() => setDialog('prepare')}>{t('ml.expPrepareData')}</button>
            <button type="button" className="btn btn--sm btn--accent" data-testid="experimental-train" disabled={!gates.train.allowed} onClick={() => setDialog('train')}>{t('ml.expRunExperiment')}</button>
          </div>
        )}
        <h3 className="card__subtitle">{t('ml.expRuns')}</h3>
        {runs.isLoading && <Spinner />}
        {runs.error && <ErrorPanel error={runs.error} onRetry={() => runs.refetch()} />}
        {runs.data && runs.data.items.length === 0 && <p className="empty">{t('ml.expNoRuns')}</p>}
        {runs.data && runs.data.items.length > 0 && (
          <ul className="run-list" aria-label={t('ml.expRunsAria')}>
            {runs.data.items.map((x) => <RunItem key={x.id} run={x} />)}
          </ul>
        )}
      </div>

      <Modal open={dialog === 'mapping'} title={t('ml.expMappingModal')} onClose={close}>
        {dialog === 'mapping' && (
          <MappingEditor v={v} initial={suggestMapping(v)} mapping={null} etag={null} holder
            onDone={() => { toast(t('ml.expMappingDone')); close(); }} />
        )}
      </Modal>
      <ConfirmDialog open={dialog === 'prepare'} title={t('ml.expPrepareQ')} confirmLabel={t('ml.enqueue')} busy={prepare.isPending}
        onCancel={close}
        onConfirm={() => r?.approved_mapping_id && prepare.mutate(r.approved_mapping_id, { onSuccess: () => { toast(t('ml.expPrepareQueued')); close(); } })}>
        <p>{t('ml.expPrepareNote')}</p>
        {prepare.error ? <ErrorPanel error={prepare.error} compact /> : null}
      </ConfirmDialog>
      <ConfirmDialog open={dialog === 'train'} title={t('ml.expTrainQ')} confirmLabel={t('ml.expStart')} busy={start.isPending}
        onCancel={close}
        onConfirm={() => r?.approved_mapping_id && r.preparation_id && start.mutate(
          { mapping_id: r.approved_mapping_id, preparation_id: r.preparation_id, seed: SEED, alpha: 1 },
          { onSuccess: () => { toast(t('ml.expTrainQueued')); close(); } },
        )}>
        <p>{t('ml.expTrainA', { seed: SEED })} <ExperimentLabel /> {t('ml.expTrainB')}</p>
        {start.error ? <ErrorPanel error={start.error} compact /> : null}
      </ConfirmDialog>
    </Card>
  );
}
