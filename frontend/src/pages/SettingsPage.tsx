// Настройки (ТЗ v2.0, раздел 8). Первый экран — состояние конфигурации.
// В API 0.13.0 нет операций настроек, поэтому доступна только сводка сеанса и системы.

import { OPENAPI_VERSION } from '../api/contractVersion';
import { USED_OPERATIONS } from '../api/client';
import { useApiContract, useLive, useMlCapabilities, useReady, useSimulationCapabilities, useVersion } from '../api/queries';
import { ErrorPanel } from '../components/ErrorPanel';
import { flatten } from '../lib/csv';
import { useAuth } from '../auth/AuthProvider';
import { NotInApi } from '../components/blocks';
import { Icon, type IconName } from '../components/Icon';
import { Card, KeyValue, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { readyState, type ReadyTone } from '../lib/health';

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
          ['API (ready)', <span className={`health-value--${p.ready.tone}`}>{p.ready.text}</span>],
          ['Процесс API (live)', p.live === 'loading' ? <Spinner inline label="" /> : <StatusBadge status={p.live} />],
          ['База данных', p.database ? <StatusBadge status={p.database} /> : '—'],
          ['Версия backend', p.backendVersion ?? '—'],
          ['Контракт API backend', p.backendContract ? `${p.backendContract.version} · ${p.backendContract.status}` : '—'],
          ['OpenAPI сборки frontend', p.frontendOpenapi],
          ['Используемых операций API', p.usedOperations],
        ]}
      />
    </Card>
  );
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
              ['Роли', roles.length ? roles.join(', ') : 'нет'],
              ['Аутентификация', 'cookie-сессия + CSRF'],
            ]}
          />
        </Card>
        <SystemCard
          ready={st}
          live={live.isLoading ? 'loading' : live.error ? 'down' : (live.data?.status ?? 'unknown')}
          database={ready.data?.database}
          backendVersion={version.data ? `${version.data.version} · ${version.data.environment}` : undefined}
          backendContract={contract.data}
          frontendOpenapi={OPENAPI_VERSION}
          usedOperations={USED_OPERATIONS.length}
        />
      </div>

      <div className="grid-2">
        <Card title="Возможности симулятора">
          {simCaps.isLoading ? <Spinner /> : simCaps.error ? <ErrorPanel error={simCaps.error} compact onRetry={() => simCaps.refetch()} /> : (
            <KeyValue items={flatten(simCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : String(v)])} />
          )}
        </Card>
        <Card title="Synthetic ML">
          {mlCaps.isLoading ? <Spinner /> : mlCaps.error ? <ErrorPanel error={mlCaps.error} compact onRetry={() => mlCaps.refetch()} /> : (
            <KeyValue items={flatten(mlCaps.data ?? {}).slice(0, 30).map(([k, v]) => [<code key={k}>{k}</code>, v === null || v === undefined ? '—' : String(v)])} />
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
