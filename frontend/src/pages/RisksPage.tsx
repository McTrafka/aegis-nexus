// Риски и реагирование (ТЗ v2.0, раздел 7). Сущностей рисков, мер и плана в API 0.12.0
// нет — блоки ТЗ показаны как пустые состояния. Synthetic ML — рабочий блок страницы.

import { Kpi, NotInApi } from '../components/blocks';
import { Card, PageHeader } from '../components/ui';
import { MlSection } from './MlPage';

export function RisksPage() {
  return (
    <>
      <PageHeader title="Риски и реагирование" subtitle="Оценка последствий и выбор мер защиты" />

      <div className="kpis">
        <Kpi icon="alert" label="Критические риски" tone="coral" unavailable="реестр рисков" />
        <Kpi icon="shield" label="Открытые меры" unavailable="меры защиты" />
        <Kpi icon="clock" label="Просрочено" tone="amber" unavailable="сроки мер" />
        <Kpi icon="chart" label="Остаточный риск" tone="steel" unavailable="методика остаточного риска" />
      </div>

      <div className="grid-2">
        <Card title="Ландшафт информационных рисков">
          <NotInApi needs={['риск: категория, вероятность, влияние, статус, владелец, срок (RSK 01, RSK 03)', 'связи «сигнал → угроза → актив → последствие»', 'история изменения оценки (RSK 02)']} />
        </Card>
        <Card title="Возможные действия">
          <NotInApi needs={['варианты ответа: снизить, передать, принять, избежать', 'обязательные поля каждого варианта (п. 7.2)']} />
        </Card>
        <Card title="Стимуляция информационных рисков">
          <NotInApi needs={['серверный расчёт остаточного риска «до/после» без сохранения', 'отдельное подтверждение применения (RSK 04)', 'шкалы и версия методики']} />
        </Card>
        <Card title="План реагирования">
          <NotInApi needs={['меры: действие, владелец, срок, статус', 'доказательства выполнения; закрытие только с результатом (RSK 05)']} />
        </Card>
      </div>

      <MlSection />
    </>
  );
}
