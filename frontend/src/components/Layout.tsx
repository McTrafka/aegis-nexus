import { NavLink, Outlet, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { useReady, useVersion } from '../api/queries';
import { readyState } from '../lib/health';
import { Icon, type IconName } from './Icon';

// Основная навигация ТЗ v2.0, п. 3.1
const NAV: Array<{ to: string; label: string; icon: IconName; end?: boolean }> = [
  { to: '/', label: 'Обзор', icon: 'home', end: true },
  { to: '/infrastructure', label: 'Инфраструктура', icon: 'layers' },
  { to: '/simulation', label: 'Стимуляция атак', icon: 'target' },
  { to: '/risks', label: 'Риски и реагирование', icon: 'shield' },
  { to: '/settings', label: 'Настройки', icon: 'settings' },
];

function ApiHealth() {
  const ready = useReady();
  const version = useVersion();
  const st = readyState(ready);
  return (
    <>
      <div className="api-health" title={ready.data ? `database: ${ready.data.database}` : undefined}>
        <span className={`dot dot--${st.tone}`} aria-hidden="true" />
        <span>API: {st.text}</span>
      </div>
      {version.data && <div className="muted small">backend {version.data.version}</div>}
    </>
  );
}

function initials(name: string) {
  const parts = name.split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

export function Layout() {
  const { user, roles, logout } = useAuth();
  const navigate = useNavigate();
  const name = user?.username || 'Пользователь';

  return (
    <div className="shell">
      <a href="#main" className="skip-link">К содержимому</a>
      <aside className="sidebar" aria-label="Основная навигация">
        <div className="brand">
          <img src="/favicon.svg" alt="" width={36} height={36} />
          <span className="brand__name">Aegis Nexus</span>
        </div>
        <nav className="nav">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}>
              <Icon name={n.icon} size={22} />
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar__foot">
          <ApiHealth />
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <div className="topbar__spacer" />
          <details className="user-menu">
            <summary aria-label={`Пользователь ${name}`}>
              <span className="avatar" aria-hidden="true">{initials(name)}</span>
              <Icon name="chevronDown" size={18} />
            </summary>
            <div className="user-menu__panel">
              <div>
                <div className="user-menu__name">{name}</div>
                <div className="muted small">{roles.length ? roles.join(', ') : 'нет ролей'}</div>
              </div>
              <button
                type="button"
                className="btn btn--block"
                onClick={async () => {
                  await logout().catch(() => undefined);
                  navigate('/login', { replace: true });
                }}
              >
                Выйти
              </button>
            </div>
          </details>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
