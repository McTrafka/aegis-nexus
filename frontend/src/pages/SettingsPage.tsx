// Настройки (ТЗ v2.0, раздел 8). Первый экран — состояние конфигурации.
// В API 0.12.0 нет операций настроек, поэтому доступна только сводка сеанса и системы.

import { OPENAPI_VERSION } from '../api/contractVersion';
import { USED_OPERATIONS } from '../api/client';
import { useReady, useVersion } from '../api/queries';
import { useAuth } from '../auth/AuthProvider';
import { NotInApi } from '../components/blocks';
import { Icon, type IconName } from '../components/Icon';
import { Card, KeyValue, PageHeader, StatusBadge } from '../components/ui';
import { readyState } from '../lib/health';

const SECTIONS: Array<{ icon: IconName; title: string; needs: string[] }> = [
  { icon: 'building', title: 'Компания', needs: ['название, БИН, отрасль, часовой пояс', 'филиалы, политика хранения'] },
  { icon: 'user', title: 'Пользователи и доступ', needs: ['сотрудники и роли ТЗ v2.0', 'MFA, SSO, приглашения, блокировка'] },
  { icon: 'plug', title: 'Интеграции', needs: ['SIEM, EDR, AD, CMDB, почта, облака', 'секреты без повторного показа (SET 02)'] },
  { icon: 'target', title: 'Стимуляция', needs: ['безопасный режим, интенсивность, окна', 'согласование и аварийная остановка'] },
  { icon: 'scale', title: 'Методика рисков', needs: ['шкалы, риск-аппетит, пороги, формулы', 'версионирование методики (SET 01)'] },
  { icon: 'bell', title: 'Уведомления и аудит', needs: ['каналы, SLA, эскалации', 'журнал аудита только для чтения'] },
];

export function SettingsPage() {
  const { user, roles } = useAuth();
  const ready = useReady();
  const version = useVersion();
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
        <Card title="Система">
          <KeyValue
            items={[
              ['API', <span className={`health-value--${st.tone}`}>{st.text}</span>],
              ['База данных', ready.data ? <StatusBadge status={ready.data.database} /> : '—'],
              ['Версия backend', version.data ? `${version.data.version} · ${version.data.environment}` : '—'],
              ['Контракт frontend', OPENAPI_VERSION],
              ['Используемых операций API', USED_OPERATIONS.length],
            ]}
          />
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
