import { describe, expect, it } from 'vitest';
import { pageTitle } from './navigation';

describe('pageTitle', () => {
  it('uses section label before the app name', () => {
    expect(pageTitle('/workspace/simulations/new')).toBe('Новый запуск · AEGIS NEXUS');
  });
  it('dependency explorer: section title with the screen as detail', () => {
    expect(pageTitle('/workspace/infrastructure/dependencies', 'Зависимости')).toBe('Зависимости · Инфраструктура · AEGIS NEXUS');
  });
  it('falls back to the app name for unknown paths', () => {
    expect(pageTitle('/nope')).toBe('AEGIS NEXUS');
  });
  it('contour home uses the contour label', () => {
    expect(pageTitle('/workspace')).toMatch(/ · AEGIS NEXUS$/);
    expect(pageTitle('/workspace')).not.toBe('AEGIS NEXUS');
  });
});
