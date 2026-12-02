import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { isRunActive, useApproveRun, useComponents, useBusinessServices, useCancelRun, useCascadeTrace, useExportRun, useRun, useRunResult } from '../api/queries';
import { useLabels } from '../api/useLabels';
import { useAuth } from '../auth/AuthProvider';
import { ErrorPanel } from '../components/ErrorPanel';
import { ResultView } from '../components/ResultView';
import { ServerExport } from '../components/ServerExport';
import { Card, ConfirmDialog, DateTime, Field, Id, KeyValue, Notice, PageHeader, ProgressBar, Spinner, StatusBadge, statusText } from '../components/ui';
import { useToast } from '../components/Toast';
import { normalizeCascade, normalizeResult } from '../lib/result';
import { withComponentNames } from '../lib/runOutcome';

export function RunDetailPage() {
  const { id = '' } = useParams();
  const run = useRun(id);
  const completed = run.data?.status === 'completed';
  const result = useRunResult(id, completed);
  const cascade = useCascadeTrace(id, completed);
  const cancel = useCancelRun(id);
  const approve = useApproveRun(id);
  const exporter = useExportRun(id);
  const labels = useLabels();
  const { can } = useAuth();
  const toast = useToast();
  const [confirm, setConfirm] = useState<'cancel' | 'approve' | null>(null);
  const [note, setNote] = useState('');
  const services = useBusinessServices(run.data?.model_id, completed);
  const serviceNames = useMemo(() => new Map((services.data?.items ?? []).map((x) => [x.id, x.name] as const)), [services.data]);
  const components = useComponents(completed ? run.data?.model_id ?? '' : '');
  const normalized = useMemo(
    () => (result.data ? withComponentNames(normalizeResult(result.data), components.data?.items) : null),
    [result.data, components.data],
  );
  const steps = useMemo(() => (cascade.data ? normalizeCascade(cascade.data) : null), [cascade.data]);

  if (run.isLoading) return <Spinner />;
  if (run.error || !run.data) return <ErrorPanel error={run.error} onRetry={() => run.refetch()} />;
  const r = run.data;
  const active = isRunActive(r.status);
  const canCancel = can('POST /api/v1/simulation-runs/{run_id}/cancel') && (r.status === 'queued' || r.status === 'running');
  const errorText = r.error ? String(r.error.detail ?? r.error.message ?? r.error.title ?? JSON.stringify(r.error)) : null;

  return (
    <>
      <PageHeader
        title={`Запуск ${r.id.slice(0, 8)}`}
        subtitle={<><Link to="/console/simulation/runs">Запуски</Link> / {r.mode === 'deterministic' ? 'пошаговый расчёт' : 'вероятностный расчёт'} / {r.control_set_id ? 'с мерами защиты' : 'без мер защиты'}</>}
        actions={
          <>
            {completed && (
              <Link className="btn" to={r.control_set_id ? `/console/simulation/compare?treated=${r.id}` : `/console/simulation/compare?baseline=${r.id}`}>Сравнить</Link>
            )}
            {completed && can('POST /api/v1/simulation-runs/{run_id}/publication/approve') && (
              <button type="button" className="btn" onClick={() => setConfirm('approve')}>Утвердить публикацию</button>
            )}
            {canCancel && (
              <button type="button" className="btn btn--danger-ghost" onClick={() => setConfirm('cancel')} disabled={cancel.isPending}>Отменить запуск</button>
            )}
          </>
        }
      />

      <Card>
        <div className="run-status">
          <StatusBadge status={r.status} />
          <span className="muted small" title={r.phase}>этап: {statusText(r.phase)}</span>
          {active && <ProgressBar value={r.progress_percent} label="Прогресс запуска" />}
          {active && <span className="muted small">обновляется автоматически</span>}
        </div>
        <ErrorPanel error={cancel.error ?? approve.error} onRetry={() => run.refetch()} compact />
        <KeyValue
          items={[
            ['ID', <Id value={r.id} />],
            ['Модель', <>{labels.model(r.model_id)} <Id value={r.model_id} /></>],
            ['Сценарий', <>{labels.scenario(r.scenario_version_id)} <Id value={r.scenario_version_id} /></>],
            ['Набор параметров', <>{labels.parameterSet(r.parameter_set_version_id)} <Id value={r.parameter_set_version_id} /></>],
            ['Набор мер', r.control_set_id ? <>{labels.controlSet(r.control_set_id)} <Id value={r.control_set_id} /></> : 'без мер защиты'],
            ['Число для повтора расчёта (seed)', <span className="mono">{r.master_seed}</span>],
            ['Итерации', r.iteration_count === null ? '—' : `${r.iterations_completed ?? 0} / ${r.iteration_count}`],
            ['Текущий шаг', r.current_step ?? '—'],
            ['Статус проверки', <span title={r.validation_status}>{statusText(r.validation_status)}</span>],
            ['Версии симулятора и метода оценки последствий', <span className="mono">{r.simulator_version} / {r.impact_method_version}</span>],
            ['Создан', <DateTime value={r.created_at} />],
            ['Начат', <DateTime value={r.started_at} />],
            ['Завершён', <DateTime value={r.finished_at} />],
          ]}
        />
      </Card>

      {r.status === 'failed' && <Notice tone="error">Запуск завершился ошибкой{errorText ? `: ${errorText}` : '.'}</Notice>}
      {r.status === 'cancelled' && <Notice tone="info">Запуск отменён.</Notice>}
      {r.status === 'cancel_requested' && <Notice tone="warn">Запрошена отмена — ожидаем остановки воркера.</Notice>}

      {completed &&
        (result.isLoading ? (
          <Spinner label="Загрузка результата…" />
        ) : result.error ? (
          <ErrorPanel error={result.error} onRetry={() => result.refetch()} />
        ) : normalized ? (
          <ResultView
            result={normalized}
            isTreated={!!r.control_set_id}
            cascade={steps}
            serviceNames={serviceNames}
            exportSlot={can('GET /api/v1/simulation-runs/{run_id}/export') && <ServerExport mutation={exporter} fileBase={`aegis-run-${r.id}`} />}
          />
        ) : null)}

      <ConfirmDialog
        open={confirm === 'cancel'}
        title="Отменить запуск?"
        danger
        busy={cancel.isPending}
        confirmLabel="Отменить запуск"
        onCancel={() => setConfirm(null)}
        onConfirm={() => cancel.mutate(undefined, { onSuccess: () => toast('Отмена запрошена', 'info'), onSettled: () => setConfirm(null) })}
      >
        <p>Запуск перейдёт в статус «отменяется», затем — «отменён», когда воркер остановится.</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={confirm === 'approve'}
        title="Утвердить публикацию результата?"
        busy={approve.isPending}
        confirmLabel="Утвердить"
        onCancel={() => setConfirm(null)}
        onConfirm={() =>
          approve.mutate(
            { decision_note: note.trim() || null },
            { onSuccess: () => { toast('Публикация утверждена'); result.refetch(); }, onSettled: () => setConfirm(null) },
          )
        }
      >
        <Field label="Комментарий (необязательно, до 2000 символов)" htmlFor="decision-note">
          <textarea id="decision-note" rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </ConfirmDialog>
    </>
  );
}
