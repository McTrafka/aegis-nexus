// Главная технической консоли: компактный каталог модулей. Показываются только модули и
// подразделы, разрешённые роли (can(...) по матрице backend). Данные не запрашиваются.

import { Link } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { Icon } from '../components/Icon';
import { EmptyState, PageHeader } from '../components/ui';
import { t } from '../i18n/core';
import { visibleModules } from '../navigation';
import { ROUTES } from '../routes';

export function ConsoleHomePage() {
  const { can } = useAuth();
  const modules = visibleModules(can);
  return (
    <>
      <PageHeader
        title="AEGIS Console"
        subtitle={t('common.consoleSub')}
      />
      {modules.length ? (
        <ul className="modules" aria-label={t('common.consoleModulesAria')}>
          {modules.map((m) => (
            <li key={m.id} className="module">
              <h2 className="module__title">
                <span className="module__icon" aria-hidden="true"><Icon name={m.icon} /></span>
                {m.title}
              </h2>
              <p className="module__desc">{m.description}</p>
              <ul className="module__links">
                {m.items.map((i) => (
                  <li key={i.to}>
                    <Link to={i.to}>
                      {i.label} <Icon name="chevronRight" size={16} />
                    </Link>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState>
          {t('common.consoleNoModules')}{' '}
          <Link to={ROUTES.workspace} className="btn btn--sm btn--ghost">
            {t('common.consoleBack')}
          </Link>
        </EmptyState>
      )}
    </>
  );
}
