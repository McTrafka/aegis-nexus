// Настройки (ТЗ v2.0, раздел 8). Первый экран — состояние конфигурации.
// В API 0.13.0 нет операций настроек, поэтому доступна только сводка сеанса и системы.

import type { ReactNode } from 'react';
import { OPENAPI_VERSION } from '../api/contractVersion';
import { USED_OPERATIONS } from '../api/client';
import { useApiContract, useLive, useMlCapabilities, useReady, useSimulationCapabilities, useVersion } from '../api/queries';
import { ErrorPanel } from '../components/ErrorPanel';
import { flatten } from '../lib/csv';
import { useAuth } from '../auth/AuthProvider';
import { NotInApi } from '../components/blocks';
import { Icon, type IconName } from '../components/Icon';
import { Card, KeyValue, PageHeader, Spinner, StatusBadge, statusText } from '../components/ui';
import { readyState, type ReadyTone } from '../lib/health';
import { ENVIRONMENT_LABEL, roleLabel } from '../lib/labels';

const SECTIONS: Array<{ icon: IconName; title: string; needs: string[] }> = [
  { icon: 'building', title: 'Компания', needs: ['название, БИН, отрасль, часовой пояс', 'филиалы, политика хранения'] },
  { icon: 'user', title: 'Пользователи и доступ', needs: ['сотрудники и роли ТЗ v2.0', 'MFA, SSO, приглашения, блокировка'] },
  { icon: 'plug', title: 'Интеграции', needs: ['SIEM, EDR, AD, CMDB, почта, облака', 'секреты без повторного показа (SET 02)'] },
  { icon: 'target', title: 'Моделирование', needs: ['безопасный режим, интенсивность, окна', 'согласование и аварийная остановка'] },
  { icon: 'scale', title: 'Методика рисков', needs: ['шкалы, риск-аппетит, пороги, формулы', 'версионирование методики (SET 01)'] },
  { icon: 'bell', title: 'Уведомления и аудит', needs: ['каналы, SLA, эскалации', 'журнал аудита только для чтения'] },
];

/**
 * Карточка «Система». Версии показываются информационно:
 * - «Контракт API backend» — /api/v1/api-contract (версия замороженного API-контракта, сейчас 1.0 · frozen);
 * - «OpenAPI сборки frontend» — версия OpenAPI-документа, по которому сгенерированы типы frontend.
 * Это разные сущности, их прямое неравенство не означает несовместимость. Текущий API не отдаёт
 * проверяемого сигнала несовместимости frontend и backend, поэтому предупреждение не показывается.
 */
export function SystemCard(p: {
  ready: { tone: ReadyTone; text: string };
  live: string;
  database?: string;
  backendVersion?: string;
  backendContract?: { version: string; status: string };
  frontendOpenapi: string;
  usedOperations: number;
}) {
  return (
    <Card title="Система">
      <KeyValue
        items={[
          ['API (готовность)', <span className={`health-value--${p.ready.tone}`}>{p.ready.text}</span>],
          ['Процесс API (работоспособность)', p.live === 'loading' ? <Spinner inline label="" /> : <StatusBadge status={p.live} />],
          ['База данных', p.database ? <StatusBadge status={p.database} /> : '—'],
          ['Версия серверной части', p.backendVersion ?? '—'],
          ['Контракт API backend', p.backendContract ? `${p.backendContract.version} · ${statusText(p.backendContract.status)}` : '—'],
          ['OpenAPI сборки frontend', p.frontendOpenapi],
          ['Используемых операций API', p.usedOperations],
        ]}
      />
    </Card>
  );
}

const techValue = (v: unknown): string => String(v).split('; ').map(statusText).join('; ');
const yesNo = (v: unknown) => (v === true ? 'да' : v === false ? 'нет' : '—');
const at = (o: unknown, path: string): unknown => path.split('.').reduce<unknown>((x, k) => (x && typeof x === 'object' ? (x as Record<string, unknown>)[k] : undefined), o);
const MODE_RU: Record<string, string> = { deterministic: 'пошаговый', monte_carlo: 'вероятностный (Монте-Карло)' };

/** Возможности моделирования понятными словами; исходные значения — в «Технических значениях». */
function simulationSummary(caps: unknown): Array<[string, string]> {
  const modes = at(caps, 'active_modes');
  return [
    ['Режимы расчёта', Array.isArray(modes) ? modes.map((m) => MODE_RU[String(m)] ?? String(m)).join(', ') : '—'],
    ['Максимум повторов расчёта', String(at(caps, 'foundations.monte_carlo.max_iterations') ?? '—')],
    ['Меры защиты в расчёте', yesNo(at(caps, 'foundations.controls.executable'))],
    ['Сравнение без мер и с мерами', yesNo(at(caps, 'foundations.comparison.executable'))],
    ['AI-объяснение результата', at(caps, 'llm_explanation.enabled') === true ? 'включено (локальная модель)' : 'выключено'],
  ];
}

function mlSummary(caps: unknown): Array<[string, ReactNode]> {
  return [
    ['Только синтетические данные', yesNo(at(caps, 'synthetic_only'))],
    ['Расчёт на этом сервере, без облачных сервисов', yesNo(at(caps, 'local_execution') === true && at(caps, 'cloud_services') === false)],
    ['Алгоритм', <code key="alg">{String(at(caps, 'algorithm') ?? '—')}</code>],
    ['Минимум строк для обучения', String(at(caps, 'minimum_training_rows') ?? '—')],
  ];
}

export function SettingsPage() {
  const { user, roles } = useAuth();
  const ready = useReady();
  const version = useVersion();
  const live = useLive();
  const contract = useApiContract();
  const simCaps = useSimulationCapabilities();
  const mlCaps = useMlCapabilities();
  const st = readyState(ready);

  return (
    <>
      <PageHeader title="Настройки" subtitle="Состояние конфигурации и административные подразделы" />

      <div className="grid-2">
        <Card title="Сеанс">
          <KeyValue
            items={[
              ['Пользователь', user?.username ?? '—'],
              ['Роли', roles.length ? roles.map(roleLabel).join(', ') : 'нет'],
              ['Аутентификация', 'cookie-сессия + CSRF'],
            ]}
          />
        </Card>
        <SystemCard
          ready={st}
          live={live.isLoading ? 'loading' : live.error ? 'down' : (live.data?.status ?? 'unknown')}
          database={ready.data?.database}
          backendVersion={version.data ? `${version.data.version} · ${ENVIRONMENT_LABEL[version.data.environment] ?? version.data.environment}` : undefined}
          backendContract={contract.data}
          frontendOpenapi={OPENAPI_VERSION}
          usedOperations={USED_OPERATIONS.length}
        />
      </div>

      <div className="grid-2">
        <Card title="Возможности моделирования">
          {simCaps.isLoading ? <Spinner /> : simCaps.error ? <ErrorPanel error={simCaps.error} compact onRetry={() => simCaps.refetch()} /> : (
            <>
              <KeyValue items={simulationSummary(simCaps.data)} />
              <details className="tech-details">
                <summary>Технические значения</summary>
                <KeyValue items={flatten(simCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : techValue(v)])} />
              </details>
            </>
          )}
        </Card>
        <Card title="Локальное машинное обучение">
          {mlCaps.isLoading ? <Spinner /> : mlCaps.error ? <ErrorPanel error={mlCaps.error} compact onRetry={() => mlCaps.refetch()} /> : (
            <>
              <KeyValue items={mlSummary(mlCaps.data)} />
              <details className="tech-details">
                <summary>Технические значения</summary>
                <KeyValue items={flatten(mlCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : techValue(v)])} />
              </details>
            </>
          )}
        </Card>
      </div>

      <h2 className="section-title">Подразделы</h2>
      <div className="settings-grid">
        {SECTIONS.map((s) => (
          <section key={s.title} className="settings-tile" aria-label={s.title}>
            <div className="settings-tile__head"><Icon name={s.icon} size={22} /> {s.title}</div>
            <NotInApi title="Нет операций в API" needs={s.needs} />
          </section>
        ))}
      </div>
    </>
  );
}
