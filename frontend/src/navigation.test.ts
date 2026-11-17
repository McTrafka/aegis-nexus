import { describe, expect, it } from 'vitest';
import type { UserSummary } from './api/types';
import { can, type Operation } from './auth/rbac';
import { NAV_SECTIONS, sectionForPath, visibleItems, visibleSections } from './navigation';

const user = (role: UserSummary['roles'][number]): UserSummary => ({ id: '00000000-0000-4000-8000-000000000001', username: 'u', roles: [role] });
const canAs = (role: UserSummary['roles'][number]) => (op: Operation) => can(user(role), op);

// Все адреса приложения (src/App.tsx); навигация не должна вводить новых URL.
const APP_PATHS = [
  '/', '/infrastructure', '/infrastructure/models', '/infrastructure/import', '/simulation', '/simulation/runs', '/simulation/compare',
  '/simulation/scenarios', '/simulation/parameters', '/simulation/controls', '/risks', '/risks/datasets', '/settings',
];

describe('навигация', () => {
  it('пять разделов верхнего уровня с назначением', () => {
    expect(NAV_SECTIONS.map((s) => s.label)).toEqual(['Обзор', 'Активы и модели', 'Моделирование атак', 'Риски и реагирование', 'Настройки']);
    for (const s of NAV_SECTIONS) expect(s.description.length).toBeGreaterThan(5);
  });

  it('использует только существующие адреса', () => {
    const all = NAV_SECTIONS.flatMap((s) => [s.to, ...(s.items ?? []).map((i) => i.to)]);
    for (const p of all) expect(APP_PATHS).toContain(p);
  });

  it('раздел определяется по самому длинному префиксу', () => {
    expect(sectionForPath('/')?.id).toBe('overview');
    expect(sectionForPath('/infrastructure/models/abc')?.id).toBe('assets');
    expect(sectionForPath('/simulation/runs/abc')?.id).toBe('simulation');
    expect(sectionForPath('/risks/datasets')?.id).toBe('risks');
    expect(sectionForPath('/unknown')).toBeUndefined();
  });

  it('администратор видит всё', () => {
    const c = canAs('Admin');
    expect(visibleSections(c)).toHaveLength(5);
    for (const s of NAV_SECTIONS) expect(visibleItems(s, c)).toHaveLength(s.items?.length ?? 0);
  });

  it('роль моделирования инфраструктуры не видит моделирование атак и внешние данные', () => {
    const c = canAs('Modeler');
    expect(visibleSections(c).map((s) => s.id)).toEqual(['overview', 'assets', 'risks', 'settings']);
    const risks = NAV_SECTIONS.find((s) => s.id === 'risks')!;
    expect(visibleItems(risks, c).map((i) => i.to)).toEqual(['/risks']);
  });

  it('наблюдатель не видит импорт и сравнение (нет прав на операции)', () => {
    const c = canAs('Viewer');
    const assets = NAV_SECTIONS.find((s) => s.id === 'assets')!;
    const sim = NAV_SECTIONS.find((s) => s.id === 'simulation')!;
    expect(visibleItems(assets, c).map((i) => i.to)).not.toContain('/infrastructure/import');
    expect(visibleItems(sim, c).map((i) => i.to)).not.toContain('/simulation/compare');
    expect(visibleItems(sim, c).map((i) => i.to)).toContain('/simulation/runs');
  });
});
