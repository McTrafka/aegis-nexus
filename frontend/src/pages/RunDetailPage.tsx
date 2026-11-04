import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { isRunActive, useCancelRun, useRun, useRunResult } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { ResultView } from '../components/ResultView';
import { Card, ConfirmDialog, DateTime, Id, KeyValue, Notice, PageHeader, ProgressBar, Spinner, StatusBadge } from '../components/ui';
import { useToast } from '../components/Toast';
import { normalizeResult } from '../lib/result';
import { runProgress } from './RunsPage';

export function RunDetailPage() {
  const { id = '' } = useParams();
  const run = useRun(id);
  const completed = run.data?.status === 'completed';
  const result = useRunResult(id, completed);
  const cancel = useCancelRun(id);
  const { can } = useAuth();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const normalized = useMemo(() => (result.data ? normalizeResult(result.data) : null), [result.data]);

  if (run.isLoading) return <Spinner />;
  if (run.error || !run.data) return <ErrorPanel error={run.error} onRetry={() => run.refetch()} />;
  const r = run.data;
  const active = isRunActive(r.status);
  const canCancel = can('run.cancel') && (r.status === 'queued' || r.status === 'running');

  return (
    <>
      <PageHeader
        title={`Запуск ${r.id.slice(0, 8)}`}
        subtitle={<><Link to="/runs">Запуски</Link> / {r.mode ?? 'mode?'} / {r.control_set_id ? 'Treated' : 'Baseline'}</>}
        actions={
          <>
            {completed && (
              <Link className="btn" to={r.control_set_id ? `/compare?treated=${r.id}` : `/compare?baseline=${r.id}`}>
                Сравнить
              </Link>
            )}
            {canCancel && (
              <button type="button" className="btn btn--danger-ghost" onClick={() => setConfirm(true)} disabled={cancel.isPending}>
                Отменить запуск
              </button>
            )}
          </>
        }
      />

      <Card>
        <div className="run-status">
          <StatusBadge status={r.status} />
          {active && <ProgressBar value={runProgress(r)} label="Прогресс запуска" />}
          {active && <span className="muted small">Статус обновляется автоматически</span>}
        </div>
        <ErrorPanel error={cancel.error} onRetry={() => run.refetch()} compact />
        <KeyValue
          items={[
            ['ID', <Id value={r.id} />],
            ['Модель', <>{<Id value={r.model_id} />} {r.model_version !== undefined && <span className="muted">v{String(r.model_version)}</span>}</>],
            ['Сценарий', <Id value={r.scenario_id} />],
            ['Parameter set', <Id value={r.parameter_set_id} />],
            ['Control Set', r.control_set_id ? <Id value={r.control_set_id} /> : 'Baseline'],
            ['Master seed', <span className="mono">{r.master_seed ?? '—'}</span>],
            ['Итерации', r.iterations ?? '—'],
            ['Создан', <DateTime value={r.created_at} />],
            ['Начат', <DateTime value={r.started_at} />],
            ['Завершён', <DateTime value={r.finished_at ?? r.completed_at} />],
          ]}
        />
      </Card>

      {r.status === 'failed' && <Notice tone="error">Запуск завершился ошибкой{r.error ? `: ${r.error}` : '.'}</Notice>}
      {r.status === 'cancelled' && <Notice tone="info">Запуск отменён.</Notice>}
      {r.status === 'cancel_requested' && <Notice tone="warn">Запрошена отмена — ожидаем остановки воркера.</Notice>}

      {completed && (
        result.isLoading ? <Spinner label="Загрузка результата…" /> :
        result.error ? <ErrorPanel error={result.error} onRetry={() => result.refetch()} /> :
        normalized ? <ResultView result={{ ...normalized, controlSetId: normalized.controlSetId ?? r.control_set_id ?? null, mode: normalized.mode ?? r.mode ?? null }} raw={result.data} fileBase={`aegis-run-${r.id}`} /> : null
      )}

      <ConfirmDialog
        open={confirm}
        title="Отменить запуск?"
        danger
        busy={cancel.isPending}
        confirmLabel="Отменить запуск"
        onCancel={() => setConfirm(false)}
        onConfirm={() =>
          cancel.mutate(undefined, {
            onSuccess: () => {
              setConfirm(false);
              toast('Отмена запрошена', 'info');
            },
            onError: () => setConfirm(false),
          })
        }
      >
        <p>Запуск перейдёт в статус cancel_requested, затем — cancelled, когда воркер остановится.</p>
      </ConfirmDialog>
    </>
  );
}
