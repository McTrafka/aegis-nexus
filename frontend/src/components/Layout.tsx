import { NavLink, Outlet, useNavigate } from 'react-router';
import { useAuth } from '../auth/AuthProvider';
import { useHealth } from '../api/queries';

const NAV: Array<{ to: string; label: string; end?: boolean; group?: string }> = [
  { to: '/', label: 'Обзор', end: true },
  { to: '/models', label: 'Инфраструктурные модели', group: 'Моделирование' },
  { to: '/scenarios', label: 'Сценарии' },
  { to: '/parameters', label: 'Параметры симуляции' },
  { to: '/controls', label: 'Защитные контроли' },
  { to: '/runs', label: 'Запуски', group: 'Анализ' },
  { to: '/compare', label: 'Baseline / Treated' },
  { to: '/ml', label: 'Synthetic ML', group: 'ML' },
];

function ApiHealth() {
  const h = useHealth();
  const status = h.isError ? 'down' : h.isLoading ? 'checking' : String(h.data?.status ?? 'ok').toLowerCase();
  const tone = status === 'down' ? 'error' : status === 'checking' ? 'muted' : status === 'ok' || status === 'healthy' || status === 'ready' ? 'ok' : 'warn';
  return (
    <div className="api-health" title={h.data?.version ? `API ${String(h.data.version)}` : undefined}>
      <span className={`dot dot--${tone}`} aria-hidden="true" />
      <span>API: {status === 'checking' ? 'проверка…' : status}</span>
    </div>
  );
}

export function Layout() {
  const { user, roles, logout } = useAuth();
  const navigate = useNavigate();
  const name = user?.display_name || user?.username || user?.email || 'Пользователь';

  return (
    <div className="shell">
      <a href="#main" className="skip-link">К содержимому</a>
      <aside className="sidebar" aria-label="Основная навигация">
        <div className="brand">
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <div>
            <div className="brand__name">AEGIS NEXUS</div>
            <div className="brand__sub">Cyber-risk simulation</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <div key={n.to}>
              {n.group && <div className="nav-group">{n.group}</div>}
              <NavLink to={n.to} end={n.end} className={({ isActive }) => `nav-link ${isActive ? 'nav-link--active' : ''}`}>
                {n.label}
              </NavLink>
            </div>
          ))}
        </nav>
        <div className="sidebar__foot">
          <ApiHealth />
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <div className="topbar__spacer" />
          <div className="user-chip">
            <div className="user-chip__name">{name}</div>
            <div className="user-chip__roles">{roles.length ? roles.join(', ') : 'нет ролей'}</div>
          </div>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            onClick={async () => {
              await logout().catch(() => undefined);
              navigate('/login', { replace: true });
            }}
          >
            Выйти
          </button>
        </header>
        <main id="main" className="content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
