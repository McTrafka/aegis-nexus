import type { ReactNode } from 'react';
import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation, useParams } from 'react-router';
import { AuthProvider, useAuth } from './auth/AuthProvider';
import { SubNav } from './components/blocks';
import { Layout } from './components/Layout';
import type { NavItem } from './navigation';
import { Spinner } from './components/ui';
import { ToastProvider } from './components/Toast';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { INFRA_NAV, InfrastructurePage } from './pages/InfrastructurePage';
import { ModelsPage } from './pages/ModelsPage';
import { ModelDetailPage } from './pages/ModelDetailPage';
import { ImportPage } from './pages/ImportPage';
import { SIM_NAV, SimulationPage } from './pages/SimulationPage';
import { RunsPage } from './pages/RunsPage';
import { RunDetailPage } from './pages/RunDetailPage';
import { ComparePage } from './pages/ComparePage';
import { ParameterSetsPage, ScenariosPage } from './pages/CatalogPage';
import { ControlsPage } from './pages/ControlsPage';
import { RISK_NAV, RisksPage } from './pages/RisksPage';
import { ExternalDatasetsPage } from './pages/ExternalDatasetsPage';
import { SettingsPage } from './pages/SettingsPage';
import { NotFoundPage } from './pages/NotFoundPage';

function RequireAuth() {
  const { state } = useAuth();
  const loc = useLocation();
  if (state === 'loading') {
    return (
      <div className="fullscreen-center">
        <Spinner label="Проверка сессии…" />
      </div>
    );
  }
  if (state === 'anonymous') {
    const next = encodeURIComponent(loc.pathname + loc.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <Outlet />;
}

function Root() {
  return (
    <AuthProvider>
      <ToastProvider>
        <Outlet />
      </ToastProvider>
    </AuthProvider>
  );
}

/** Подстраница раздела: подразделы сверху, затем содержимое. */
function Section({ nav, label, children }: { nav: NavItem[]; label: string; children: ReactNode }) {
  return (
    <>
      <SubNav items={nav} label={label} />
      {children}
    </>
  );
}
const infra = (el: ReactNode) => <Section nav={INFRA_NAV} label="Подразделы: активы и модели">{el}</Section>;
const risk = (el: ReactNode) => <Section nav={RISK_NAV} label="Подразделы: риски и реагирование">{el}</Section>;
const sim = (el: ReactNode) => <Section nav={SIM_NAV} label="Подразделы: моделирование атак">{el}</Section>;

/** Старые адреса 0.2.0 → новая структура. */
function Redirect({ to }: { to: (p: Record<string, string | undefined>) => string }) {
  const p = useParams();
  const loc = useLocation();
  return <Navigate to={to(p) + loc.search} replace />;
}

const router = createBrowserRouter([
  {
    element: <Root />,
    children: [
      { path: '/login', element: <LoginPage /> },
      {
        element: <RequireAuth />,
        children: [
          {
            element: <Layout />,
            children: [
              { index: true, element: <OverviewPage /> },
              { path: 'infrastructure', element: <InfrastructurePage /> },
              { path: 'infrastructure/models', element: infra(<ModelsPage />) },
              { path: 'infrastructure/models/:id', element: infra(<ModelDetailPage />) },
              { path: 'infrastructure/import', element: infra(<ImportPage />) },
              { path: 'simulation', element: <SimulationPage /> },
              { path: 'simulation/runs', element: sim(<RunsPage />) },
              { path: 'simulation/runs/:id', element: sim(<RunDetailPage />) },
              { path: 'simulation/compare', element: sim(<ComparePage />) },
              { path: 'simulation/scenarios', element: sim(<ScenariosPage />) },
              { path: 'simulation/parameters', element: sim(<ParameterSetsPage />) },
              { path: 'simulation/controls', element: sim(<ControlsPage />) },
              { path: 'risks', element: risk(<RisksPage />) },
              { path: 'risks/datasets', element: risk(<ExternalDatasetsPage />) },
              { path: 'settings', element: <SettingsPage /> },
              // совместимость со ссылками 0.2.0
              { path: 'models', element: <Redirect to={() => '/infrastructure/models'} /> },
              { path: 'models/:id', element: <Redirect to={(p) => `/infrastructure/models/${p.id}`} /> },
              { path: 'runs', element: <Redirect to={() => '/simulation/runs'} /> },
              { path: 'runs/new', element: <Redirect to={() => '/simulation'} /> },
              { path: 'runs/:id', element: <Redirect to={(p) => `/simulation/runs/${p.id}`} /> },
              { path: 'compare', element: <Redirect to={() => '/simulation/compare'} /> },
              { path: 'scenarios', element: <Redirect to={() => '/simulation/scenarios'} /> },
              { path: 'parameters', element: <Redirect to={() => '/simulation/parameters'} /> },
              { path: 'controls', element: <Redirect to={() => '/simulation/controls'} /> },
              { path: 'ml', element: <Redirect to={() => '/risks'} /> },
              { path: '*', element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
