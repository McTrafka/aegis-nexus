import { describe, expect, it } from 'vitest';
import { translateAssumption } from './assumptions';
import { chartLabels, idHint, serviceLabel, truncateLabel, withServiceNames } from './names';
import { normalizeResult } from './result';
import { ASSET_NAME_UNAVAILABLE, withComponentNames } from './runOutcome';
import { pageTitle } from '../navigation';
import { runTitleDetail } from './titleDetail';
import { statusText } from '../components/ui';

const SID = '3f2a9c1e-1111-4222-8333-444455556666';
const CID = '9d8c7b6a-1111-4222-8333-444455556666';
const UUID_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

describe('service and component names', () => {
  it('prefers the catalogue name, then a readable result name', () => {
    expect(serviceLabel({ id: SID, name: SID }, new Map([[SID, 'Платежи']]))).toBe('Платежи');
    expect(serviceLabel({ id: SID, name: 'Cards' })).toBe('Cards');
  });
  it('falls back to «Бизнес-сервис» + short id, never a full UUID', () => {
    const label = serviceLabel({ id: SID, name: SID });
    expect(label).toBe('Бизнес-сервис 3f2a9c1e…');
    expect(label).not.toMatch(UUID_RE);
  });
  it('withServiceNames and withComponentNames resolve a normalised result', () => {
    const raw = {
      impact_score: 1,
      components: [{ id: CID, name: CID, risk_contribution: 0.5 }],
      business_services: [{ id: SID, name: SID, availability: 0.9 }],
    };
    const r = withServiceNames(withComponentNames(normalizeResult(raw), [{ id: CID, name: 'ERP' }]), new Map([[SID, 'Платежи']]));
    expect(r.components[0]?.name).toBe('ERP');
    expect(r.services[0]?.name).toBe('Платежи');
    const none = withServiceNames(withComponentNames(normalizeResult(raw), []), undefined);
    expect(none.components[0]?.name).toBe(ASSET_NAME_UNAVAILABLE);
    expect(JSON.stringify(none.services.map((s) => s.name))).not.toMatch(UUID_RE);
  });
  it('idHint hides duplicates, chartLabels disambiguates', () => {
    expect(idHint(CID, 'ERP')).toBe('9d8c7b6a…');
    expect(idHint(CID, CID)).toBeNull();
    expect(idHint(SID, serviceLabel({ id: SID, name: SID }))).toBeNull();
    const out = chartLabels([{ id: CID, name: ASSET_NAME_UNAVAILABLE }, { id: SID, name: 'ERP' }], ASSET_NAME_UNAVAILABLE);
    expect(out.map((x) => x.name)).toEqual([`${ASSET_NAME_UNAVAILABLE} 9d8c7b6a…`, 'ERP']);
  });
  it('truncates long axis labels with an ellipsis', () => {
    expect(truncateLabel('Короткое')).toBe('Короткое');
    const t = truncateLabel('Очень длинное название бизнес-сервиса', 16);
    expect(t.length).toBeLessThanOrEqual(16);
    expect(t.endsWith('…')).toBe(true);
  });
});

describe('assumption translation', () => {
  it('translates known engine strings and keeps the original', () => {
    const t = translateAssumption('synthetic deterministic execution');
    expect(t.known).toBe(true);
    expect(t.text).toMatch(/синтетических/);
    expect(t.original).toBe('synthetic deterministic execution');
  });
  it('translates the propagation threshold pattern', () => {
    expect(translateAssumption('propagation threshold=0.5')).toMatchObject({ known: true, text: 'Порог распространения отказа по зависимостям: 0,5.' });
  });
  it('translates the recovery and control-set strings', () => {
    expect(translateAssumption('service recovery time is outage duration from first service impairment; a service is restored only when all mandatory links are up').known).toBe(true);
    expect(translateAssumption('published control-set multipliers applied').known).toBe(true);
  });
  it('shows unknown strings as is', () => {
    expect(translateAssumption('something new')).toEqual({ text: 'something new', original: 'something new', known: false });
  });
});

describe('status dictionary (issue #104)', () => {
  it('localizes phase, flags and component state', () => {
    expect(statusText('terminal')).not.toBe('terminal');
    expect(statusText('synthetic_only')).not.toBe('synthetic_only');
    expect(statusText('not_approved')).toBe('не утверждено');
    expect(statusText('operational')).toBe('работает');
  });
});

describe('page title detail', () => {
  it('prefixes the run on the workspace run page', () => {
    const id = '796a1d4f-aaaa-4bbb-8ccc-dddddddddddd';
    expect(pageTitle(`/workspace/simulations/${id}`, runTitleDetail(id))).toBe('Запуск 796a1d4f · Рабочая панель · AEGIS NEXUS');
    expect(pageTitle(`/workspace/simulations/${id}`)).toBe('Рабочая панель · AEGIS NEXUS');
  });
});
