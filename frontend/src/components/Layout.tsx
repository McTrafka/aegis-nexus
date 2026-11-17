import { NavLink, Outlet, useLocation, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { useReady, useVersion } from '../api/queries';
import { readyState } from '../lib/health';
import { roleLabel } from '../lib/labels';
import { sectionForPath, visibleSections } from '../navigation';
import { Icon } from './Icon';

/** Состояние сервера понятными словами; технические детали — в подсказке. */
const SERVER_TEXT: Record<'ok' | 'warn' | 'error' | 'muted', string> = {
  ok: 'доступен',
  warn: 'требует внимания',
  error: 'недоступен',
  muted: 'проверка…',
};

function ServerHealth() {
  const ready = useReady();
  const version = useVersion();
  const st = readyState(ready);
  const tech = [`API: ${st.text}`, ready.data ? `database: ${ready.data.database}` : '', version.data ? `backend ${version.data.version}` : '']
    .filter(Boolean)
    .join(' · ');
  return (
    <div className="api-health" title={tech}>
      <span className={`dot dot--${st.tone}`} aria-hidden="true" />
      <span>Сервер: {SERVER_TEXT[st.tone]}</span>
    </div>
  );
}

function initials(name: string) {
  const parts = name.split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

export function Layout() {
  const { user, roles, logout, can } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const name = user?.username || 'Пользователь';
  const sections = visibleSections(can);
  const current = sectionForPath(pathname);
  const roleText = roles.length ? roles.map(roleLabel).join(', ') : 'роль не назначена';

  return (
    <div className="shell">
      <a href="#main" className="skip-link">К содержимому</a>
      <aside className="sidebar" aria-label="Основная навигация">
        <div className="brand">
          <img src="/favicon.svg" alt="" width={36} height={36} />
          <span>
            <span className="brand__name">Aegis Nexus</span>
            <span className="brand__sub">Моделирование киберрисков</span>
          </span>
        </div>
        <nav className="nav" aria-label="Разделы">
          {sections.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}>
              <Icon name={n.icon} size={22} />
              <span className="nav-link__text">
                <span className="nav-link__label">{n.label}</span>
                <span className="nav-link__desc"><span className="sr-only"> — </span>{n.description}</span>
              </span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar__foot">
          <ServerHealth />
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <div className="topbar__context">
            {current && (
              <>
                <span className="topbar__section">{current.label}</span>
                <span className="topbar__desc">{current.description}</span>
              </>
            )}
          </div>
          <details className="user-menu">
            <summary aria-label={`Пользователь ${name}`}>
              <span className="user-menu__who" aria-hidden="true">
                <span className="user-menu__login">{name}</span>
                <span className="user-menu__role">{roleText}</span>
              </span>
              <span className="avatar" aria-hidden="true">{initials(name)}</span>
              <Icon name="chevronDown" size={18} />
            </summary>
            <div className="user-menu__panel">
              <div>
                <div className="user-menu__name">{name}</div>
                <div className="muted small">{roleText}</div>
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
