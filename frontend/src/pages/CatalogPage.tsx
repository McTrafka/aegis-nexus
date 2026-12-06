// Справочники: опубликованные сценарии, parameter sets и Control Sets + создание draft и публикация.

import { useState } from 'react';
import { useParameterSets, useScenarios } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { DraftCard, ParameterSetEditor, ScenarioEditor, type Draft } from './SimulationEditors';
import { useLabels } from '../api/useLabels';
import type { ParameterSetRead, ScenarioVersionRead } from '../api/types';
import { DataTable, type Column } from '../components/DataTable';
import { Card, Checksum, DateTime, Id, Modal, PageHeader, StatusBadge } from '../components/ui';
import { Icon } from '../components/Icon';
import { t } from '../i18n/core';
import { localizeData } from '../i18n/demoData';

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
    { key: 'name', header: t('sim.gScenario'), render: (x) => localizeData(x.name) },
    { key: 'v', header: t('sim.gVersion'), render: (x) => `v${x.version_no}` },
    { key: 'status', header: t('sim.gStatus'), render: (x) => <StatusBadge status={x.status} /> },
    { key: 'val', header: t('sim.ctData'), render: (x) => <StatusBadge status={x.validation_status} /> },
    { key: 'model', header: t('sim.gModel'), render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: t('sim.gChecksum'), render: (x) => <Checksum value={x.checksum} /> },
    { key: 'vid', header: t('sim.ctVersionId'), render: (x) => <Id value={x.version_id} /> },
    { key: 'pub', header: t('sim.ctPublished'), render: (x) => <DateTime value={x.published_at} /> },
  ];
  return (
    <>
      <PageHeader
        title={t('sim.ctScenarios')}
        subtitle={t('sim.ctScenariosSubtitle')}
        actions={can('POST /api/v1/scenarios') && <button type="button" className="btn btn--primary" onClick={() => setOpen(true)}><Icon name="plus" /> {t('sim.ctNewScenario')}</button>}
      />
      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsert} />)}
      <Modal open={open} title={t('sim.ctNewScenarioModal')} onClose={() => setOpen(false)}>
        <ScenarioEditor
          onCreated={(v, etag) => {
            setOpen(false);
            upsert({ kind: 'scenario', id: v.version_id, scenarioId: v.scenario_id, name: v.name, version: v.version_no, status: v.status, checksum: v.checksum, etag });
          }}
        />
      </Modal>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.version_id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty={t('sim.ctNoScenarios')} />
        {q.data && q.data.total > q.data.items.length && <p className="small muted">{t('sim.ctShown', { n: q.data.items.length, total: q.data.total })}</p>}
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
    { key: 'name', header: t('sim.ctParamSet'), render: (x) => localizeData(x.name) },
    { key: 'v', header: t('sim.gVersion'), render: (x) => `v${x.version_no}` },
    { key: 'status', header: t('sim.gStatus'), render: (x) => <StatusBadge status={x.status} /> },
    { key: 'mode', header: t('sim.gMode'), render: (x) => x.mode },
    { key: 'iter', header: t('sim.ctRepeats'), align: 'right', render: (x) => x.monte_carlo_iterations ?? '—' },
    { key: 'steps', header: t('sim.ctSteps'), align: 'right', render: (x) => x.max_steps },
    { key: 'dur', header: t('sim.ctStepMin'), align: 'right', render: (x) => x.step_duration_minutes },
    { key: 'model', header: t('sim.gModel'), render: (x) => labels.model(x.model_id) },
    { key: 'checksum', header: t('sim.gChecksum'), render: (x) => <Checksum value={x.checksum} /> },
    { key: 'id', header: 'ID', render: (x) => <Id value={x.id} /> },
  ];
  return (
    <>
      <PageHeader
        title={t('sim.ctParamsTitle')}
        subtitle={t('sim.ctParamsSubtitle')}
        actions={can('POST /api/v1/parameter-sets') && <button type="button" className="btn btn--primary" onClick={() => setOpen(true)}><Icon name="plus" /> {t('sim.ctNewParamSet')}</button>}
      />
      {drafts.map((d) => <DraftCard key={d.id} draft={d} onPublished={upsert} />)}
      <Modal open={open} title={t('sim.ctNewParamSetModal')} onClose={() => setOpen(false)}>
        <ParameterSetEditor
          onCreated={(v, etag) => {
            setOpen(false);
            upsert({ kind: 'parameter_set', id: v.id, name: v.name, version: v.version_no, status: v.status, checksum: v.checksum, etag });
          }}
        />
      </Modal>
      <Card>
        <DataTable columns={cols} rows={q.data?.items} rowKey={(x) => x.id} loading={q.isFetching} error={q.error} onRetry={() => q.refetch()} empty={t('sim.ctNoParamSets')} />
        {q.data && q.data.total > q.data.items.length && <p className="small muted">{t('sim.ctShown', { n: q.data.items.length, total: q.data.total })}</p>}
      </Card>
    </>
  );
}
