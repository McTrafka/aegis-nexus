// Обзор компании (ТЗ v2.0, раздел 4). Показатели ТЗ, которых нет в API 0.13.0,
// выводятся как честные пустые состояния — без mock-данных.

import { useModels, useRuns } from '../api/queries';
import { useLabels } from '../api/useLabels';
import { Kpi, ListRow, NotInApi } from '../components/blocks';
import { ErrorPanel } from '../components/ErrorPanel';
import { Card, EmptyState, PageHeader, Spinner } from '../components/ui';
import { formatDateTime } from '../lib/format';

export function OverviewPage() {
  const models = useModels();
  const runs = useRuns();
  const labels = useLabels();

  // «Требуют решения» по данным API: модели на проверке (ждут publish) и запуски с ошибкой.
  // Не более трёх объектов (ТЗ 4); первыми — ошибки запусков как более срочные.
  const failed = (runs.data?.items ?? [])
    .filter((r) => r.status === 'failed')
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .map((r) => ({
      key: `run-${r.id}`,
      icon: 'alert' as const,
      tone: 'coral' as const,
      title: `Запуск завершился ошибкой: ${labels.scenario(r.scenario_version_id)}`,
      meta: `${formatDateTime(r.updated_at)} · ${r.control_set_id ? 'Treated' : 'Baseline'}`,
      to: `/simulation/runs/${r.id}`,
    }));
  const validating = (models.data?.items ?? [])
    .filter((m) => m.status === 'validating')
    .sort((a, b) => a.updated_at.localeCompare(b.updated_at))
    .map((m) => ({
      key: `model-${m.id}`,
      icon: 'layers' as const,
      tone: 'amber' as const,
      title: `Модель ждёт решения о публикации: ${m.name} · v${m.version_no}`,
      meta: `на проверке с ${formatDateTime(m.updated_at)}`,
      to: `/infrastructure/models/${m.id}`,
    }));
  const decisions = [...failed, ...validating].slice(0, 3);
  const loading = models.isLoading || runs.isLoading;

  return (
    <>
      <PageHeader title="Обзор компании" subtitle="Единая картина киберустойчивости" />

      <div className="kpis">
        <Kpi icon="shieldCheck" label="Уровень защищённости" unavailable="индекс 0–100 с компонентами и весами" />
        <Kpi icon="alert" label="Критические риски" tone="coral" unavailable="реестр информационных рисков" />
        <Kpi icon="bolt" label="Активные инциденты" tone="amber" unavailable="инциденты и сигналы" />
        <Kpi icon="checkCircle" label="Готовность к реагированию" unavailable="методика оценки готовности" />
      </div>

      <div className="grid-main">
        <Card title="Индекс киберустойчивости">
          <NotInApi needs={['индекс 0–100: компоненты, веса, дата расчёта, версия методики (OVR 02)', 'ряд значений за 30 дней', 'пересчёт по организации и периоду (OVR 01)']} />
        </Card>
        <Card title="Контур компании">
          <NotInApi needs={['состояние внешнего периметра, электронной почты, управления доступом, резервных копий и сети филиалов']} />
        </Card>
      </div>

      <div className="grid-3">
        <Card title="Требуют решения">
          {(models.error || runs.error) && <ErrorPanel error={models.error ?? runs.error} compact />}
          {loading ? (
            <Spinner />
          ) : decisions.length ? (
            <div className="list-rows">
              {decisions.map((d) => <ListRow key={d.key} icon={d.icon} tone={d.tone} title={d.title} meta={d.meta} to={d.to} />)}
            </div>
          ) : (
            <EmptyState>Нет объектов, требующих решения</EmptyState>
          )}
          <p className="small muted">
            По данным API 0.13.0: запуски с ошибкой и модели на проверке. Владелец и срок появятся после добавления очереди решений в контракт (OVR 03).
          </p>
        </Card>
        <Card title="Последние сигналы">
          <NotInApi needs={['сигналы: источник, время, тип, тяжесть, затронутый актив, результат обработки', 'ссылка на связанный актив, риск или инцидент (OVR 04)']} />
        </Card>
        <Card title="Состояние защиты">
          <NotInApi needs={['оценка защиты по направлениям: периметр, почта, identity, резервные копии, филиалы']} />
        </Card>
      </div>
    </>
  );
}
