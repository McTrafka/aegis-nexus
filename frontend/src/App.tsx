import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation } from 'react-router';
import { AuthProvider, useAuth } from './auth/AuthProvider';
import { Layout } from './components/Layout';
import { Spinner } from './components/ui';
import { ToastProvider } from './components/Toast';
import { LoginPage } from './pages/LoginPage';
import { DashboardPage } from './pages/DashboardPage';
import { ModelsPage } from './pages/ModelsPage';
import { ModelDetailPage } from './pages/ModelDetailPage';
import { RunsPage } from './pages/RunsPage';
import { RunCreatePage } from './pages/RunCreatePage';
import { RunDetailPage } from './pages/RunDetailPage';
import { ComparePage } from './pages/ComparePage';
import { MlPage } from './pages/MlPage';
import { ControlSetsPage, ParameterSetsPage, ScenariosPage } from './pages/CatalogPage';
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
              { index: true, element: <DashboardPage /> },
              { path: 'models', element: <ModelsPage /> },
              { path: 'models/:id', element: <ModelDetailPage /> },
              { path: 'scenarios', element: <ScenariosPage /> },
              { path: 'parameters', element: <ParameterSetsPage /> },
              { path: 'controls', element: <ControlSetsPage /> },
              { path: 'runs', element: <RunsPage /> },
              { path: 'runs/new', element: <RunCreatePage /> },
              { path: 'runs/:id', element: <RunDetailPage /> },
              { path: 'compare', element: <ComparePage /> },
              { path: 'ml', element: <MlPage /> },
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
