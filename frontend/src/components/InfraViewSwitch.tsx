// Переключатель «Карта | Зависимости» на экранах цифровой модели: сохраняет выбранные модель и актив в адресе.

import { Link } from 'react-router';
import { t } from '../i18n/core';
import { ROUTES } from '../routes';

export type InfraView = 'map' | 'dependencies';

export function InfraViewSwitch({ active, model, asset }: { active: InfraView; model?: string | null; asset?: string | null }) {
  const q = new URLSearchParams();
  if (model) q.set('model', model);
  if (model && asset) q.set('asset', asset);
  const search = q.size ? `?${q}` : '';
  const tabs: Array<{ id: InfraView; label: string; to: string; testid: string }> = [
    { id: 'map', label: t('common.viewMap'), to: `${ROUTES.workspaceInfrastructure}${search}`, testid: 'infra-view-map' },
    { id: 'dependencies', label: t('common.viewDeps'), to: `${ROUTES.workspaceDependencies}${search}`, testid: 'infra-view-deps' },
  ];
  return (
    <nav className="seg ws-infra__views" aria-label={t('common.viewAria')}>
      {tabs.map((tab) => (
        <Link key={tab.id} to={tab.to} replace className={`seg__btn ${active === tab.id ? 'seg__btn--active' : ''}`} aria-current={active === tab.id ? 'page' : undefined} data-testid={tab.testid}>
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
