// Переключатель «Карта | Зависимости» на экранах цифровой модели: сохраняет выбранные модель и актив в адресе.

import { Link } from 'react-router';
import { ROUTES } from '../routes';

export type InfraView = 'map' | 'dependencies';

export function InfraViewSwitch({ active, model, asset }: { active: InfraView; model?: string | null; asset?: string | null }) {
  const q = new URLSearchParams();
  if (model) q.set('model', model);
  if (model && asset) q.set('asset', asset);
  const search = q.size ? `?${q}` : '';
  const tabs: Array<{ id: InfraView; label: string; to: string; testid: string }> = [
    { id: 'map', label: 'Карта', to: `${ROUTES.workspaceInfrastructure}${search}`, testid: 'infra-view-map' },
    { id: 'dependencies', label: 'Зависимости', to: `${ROUTES.workspaceDependencies}${search}`, testid: 'infra-view-deps' },
  ];
  return (
    <nav className="seg ws-infra__views" aria-label="Режим просмотра инфраструктуры">
      {tabs.map((t) => (
        <Link key={t.id} to={t.to} replace className={`seg__btn ${active === t.id ? 'seg__btn--active' : ''}`} aria-current={active === t.id ? 'page' : undefined} data-testid={t.testid}>
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
