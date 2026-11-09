// Справочники: опубликованные сценарии, parameter sets и Control Sets + создание draft и публикация.

import { useState } from 'react';
import { useControlSets, useParameterSets, useScenarios } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { DraftCard, ParameterSetEditor, ScenarioEditor, type Draft } from './SimulationEditors';
import { useLabels } from '../api/useLabels';
import type { ControlSetRead, ParameterSetRead, ScenarioVersionRead } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { Card, Checksum, DateTime, Id, Modal, Notice, PageHeader, StatusBadge } from '../components/ui';
import { Icon } from '../components/Icon';

function useDrafts() {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const upsert = (d: Draft) => setDrafts((x) => [d, ...x.filter((y) => y.id !== d.id)]);
  return { drafts, upsert };
}

export function ScenariosPage() {
  const q = useScenarios();
  const labels = useLabels();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const { drafts, upsert } = useDrafts();
  const cols: Column<ScenarioVersionRead>[] = [
    { key: 'name', header: 'Сценарий', render: (x) => x.name },
    { key: 'v', header: 'Версия', render: (x) => `v${x.version_no}` },
    { key: 'status', header: 'Статус', render: (x) => <StatusBadge status={x.status} /> },
    { key: 'val', header: 'Валидация', render: (x) => <StatusBadge status={x.validation_status} /> },
    { key: 'model', header: 'Модель', render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: 'Checksum', render: (x) => <Checksum value={x.checksum} /> },
    { key: 'vid', header: 'scenario_version_id', render: (x) => <Id value={x.version_id} /> },
    { key: 'pub', header: 'Опубликован', render: (x) => <DateTime value={x.published_at} /> },
  ];
  return (
    <>
      <PageHeader
        title="Сценарии"
        subtitle="Опубликованные версии сценариев; новый сценарий создаётся как draft и публикуется"
        actions={can('POST /api/v1/scenarios') && <button type="button" className="btn btn--primary" onClick={() => setOpen(true)}><Icon name="plus" /> Новый сценарий</button>}
      />
      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsert} />)}
      <Modal open={open} title="Новый сценарий (draft)" onClose={() => setOpen(false)}>
        <ScenarioEditor
          onCreated={(v, etag) => {
            setOpen(false);
            upsert({ kind: 'scenario', id: v.version_id, scenarioId: v.scenario_id, name: v.name, version: v.version_no, status: v.status, checksum: v.checksum, etag });
          }}
        />
      </Modal>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.version_id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty="Сценариев нет" />
        {q.data && q.data.total > q.data.items.length && <p className="small muted">Показаны {q.data.items.length} из {q.data.total}.</p>}
      </Card>
    </>
  );
}

export function ParameterSetsPage() {
  const q = useParameterSets();
  const labels = useLabels();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const { drafts, upsert } = useDrafts();
  const cols: Column<ParameterSetRead>[] = [
    { key: 'name', header: 'Parameter set', render: (x) => x.name },
    { key: 'v', header: 'Версия', render: (x) => `v${x.version_no}` },
    { key: 'status', header: 'Статус', render: (x) => <StatusBadge status={x.status} /> },
    { key: 'mode', header: 'Режим', render: (x) => x.mode },
    { key: 'iter', header: 'Итерации MC', align: 'right', render: (x) => x.monte_carlo_iterations ?? '—' },
    { key: 'steps', header: 'max_steps', align: 'right', render: (x) => x.max_steps },
    { key: 'dur', header: 'Шаг, мин', align: 'right', render: (x) => x.step_duration_minutes },
    { key: 'model', header: 'Модель', render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: 'Checksum', render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'parameter_set_version_id', render: (x) => <Id value={x.id} /> },
  ];
  return (
    <>
      <PageHeader
        title="Параметры симуляции"
        subtitle="Parameter sets: deterministic / monte_carlo, шаги, итерации, параметры"
        actions={can('POST /api/v1/parameter-sets') && <button type="button" className="btn btn--primary" onClick={() => setOpen(true)}><Icon name="plus" /> Новый parameter set</button>}
      />
      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsert} />)}
      <Modal open={open} title="Новый parameter set (draft)" onClose={() => setOpen(false)}>
        <ParameterSetEditor
          onCreated={(v, etag) => {
            setOpen(false);
            upsert({ kind: 'parameter_set', id: v.id, name: v.name, version: v.version_no, status: v.status, checksum: v.checksum, etag });
          }}
        />
      </Modal>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty="Parameter sets нет" />
        {q.data && q.data.total > q.data.items.length && <p className="small muted">Показаны {q.data.items.length} из {q.data.total}.</p>}
      </Card>
    </>
  );
}

export function ControlSetsPage() {
  const q = useControlSets();
  const labels = useLabels();
  const cols: Column<ControlSetRead>[] = [
    { key: 'name', header: 'Control Set', render: (x) => x.name },
    { key: 'v', header: 'Версия', render: (x) => `v${x.version_no}` },
    { key: 'status', header: 'Статус', render: (x) => <StatusBadge status={x.status} /> },
    { key: 'eff', header: 'Эффектов', align: 'right', render: (x) => x.effect_count },
    { key: 'model', header: 'Модель', render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: 'Checksum', render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'control_set_id', render: (x) => <Id value={x.id} /> },
    { key: 'pub', header: 'Опубликован', render: (x) => <DateTime value={x.published_at} /> },
  ];
  return (
    <>
      <PageHeader title="Защитные контроли" subtitle="Control Sets (GET /control-sets)" />
      <Notice tone="info">Редактор контролей и Control Set — следующий спринт. В контракте 0.13.0 нет GET-коллекции protective-controls, поэтому здесь показаны только Control Sets.</Notice>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty="Control Sets нет" />
        {q.data && q.data.total > q.data.items.length && <p className="small muted">Показаны {q.data.items.length} из {q.data.total}.</p>}
      </Card>
    </>
  );
}
