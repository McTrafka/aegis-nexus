import { describe, expect, it } from 'vitest';
import type { BusinessServiceRead, ComponentRead, DependencyRead } from '../api/types';
import { assetCounts, buildAdjacency, levelTitle, listAssets, matchesFilter, reach, servicesForAsset } from './dependencyExplorer';

const comp = (id: string, criticality: string, name = id): ComponentRead =>
  ({ id, model_id: 'm', external_key: `key-${id}`, name, component_type: 'server', criticality, capacity: null, created_at: '', updated_at: '' }) as ComponentRead;
const dep = (p: string, d: string, type = 'hard'): DependencyRead =>
  ({ id: `${p}>${d}`, model_id: 'm', provider_id: p, dependent_id: d, dependency_type: type, weight: '1', propagation_probability: '0.5', delay_steps: 1, created_at: '', updated_at: '' }) as DependencyRead;

// a → b → c → d (a — поставщик), a → e
const chain = [dep('a', 'b'), dep('b', 'c'), dep('c', 'd'), dep('a', 'e')];

describe('reach', () => {
  it('downstream: уровни и цепочка «через»', () => {
    const r = reach('a', 'downstream', chain);
    expect(r.levels.map((l) => [l.level, l.items.map((i) => i.id)])).toEqual([[1, ['b', 'e']], [2, ['c']], [3, ['d']]]);
    const d = r.items.find((i) => i.id === 'd')!;
    expect(d.viaId).toBe('c');
    expect(d.edge.provider_id).toBe('c');
    expect(r.items.find((i) => i.id === 'b')!.viaId).toBeNull();
    expect(r.hasCycle).toBe(false);
  });
  it('upstream: идёт по provider_id', () => {
    const r = reach('d', 'upstream', chain);
    expect(r.items.map((i) => [i.id, i.level, i.viaId])).toEqual([['c', 1, null], ['b', 2, 'c'], ['a', 3, 'b']]);
  });
  it('нет связей — пусто', () => {
    const r = reach('x', 'downstream', chain);
    expect(r.items).toEqual([]);
    expect(r.levels).toEqual([]);
  });
  it('цикл: не зацикливается и сообщает о нём', () => {
    const cyc = [dep('a', 'b'), dep('b', 'c'), dep('c', 'a')];
    const r = reach('a', 'downstream', cyc);
    expect(r.items.map((i) => i.id)).toEqual(['b', 'c']);
    expect(r.hasCycle).toBe(true);
    expect(reach('a', 'upstream', cyc).items.map((i) => i.id)).toEqual(['c', 'b']);
  });
  it('цикл ниже по цепочке тоже находится; ромб — не цикл', () => {
    expect(reach('a', 'downstream', [dep('a', 'b'), dep('b', 'c'), dep('c', 'b')]).hasCycle).toBe(true);
    const diamond = [dep('a', 'b'), dep('a', 'c'), dep('b', 'd'), dep('c', 'd')];
    const r = reach('a', 'downstream', diamond);
    expect(r.hasCycle).toBe(false);
    expect(r.items.filter((i) => i.id === 'd')).toHaveLength(1);
  });
  it('игнорирует связь на себя', () => {
    expect(reach('a', 'downstream', [dep('a', 'a')]).items).toEqual([]);
    expect(buildAdjacency([dep('a', 'a')]).downstream.size).toBe(0);
  });
});

describe('levelTitle', () => {
  it('склонение', () => {
    expect([1, 2, 3, 5, 6, 12].map(levelTitle)).toEqual(['Напрямую', 'Через 1 звено', 'Через 2 звена', 'Через 4 звена', 'Через 5 звеньев', 'Через 11 звеньев']);
  });
});

describe('listAssets', () => {
  const comps = [comp('a', 'high', 'Бета'), comp('b', 'critical', 'Гамма'), comp('c', 'critical', 'Альфа'), comp('d', 'low'), comp('e', 'medium')];
  const deps = [dep('a', 'd'), dep('c', 'a'), dep('c', 'e'), dep('b', 'e')];
  it('по умолчанию critical + high; критичность, затем число зависящих', () => {
    const rows = listAssets(comps, deps);
    // c: зависящих a, e, d = 3; b: 1 (e); a: 1 (d)
    expect(rows.map((r) => r.asset.id)).toEqual(['c', 'b', 'a']);
    expect(rows[0].counts).toEqual({ upstream: 0, downstream: 3 });
  });
  it('фильтры и поиск по названию и ключу', () => {
    expect(listAssets(comps, deps, { filter: 'all' })).toHaveLength(5);
    expect(listAssets(comps, deps, { filter: 'low' }).map((r) => r.asset.id)).toEqual(['d']);
    expect(listAssets(comps, deps, { filter: 'all', query: ' ГАММА ' }).map((r) => r.asset.id)).toEqual(['b']);
    expect(listAssets(comps, deps, { filter: 'all', query: 'key-e' }).map((r) => r.asset.id)).toEqual(['e']);
    expect(listAssets(comps, deps, { query: 'key-e' })).toEqual([]);
  });
  it('matchesFilter', () => {
    expect(matchesFilter('high', 'critical_high')).toBe(true);
    expect(matchesFilter('medium', 'critical_high')).toBe(false);
    expect(matchesFilter('weird', 'all')).toBe(true);
  });
  it('счётчики транзитивные и в обе стороны', () => {
    const c = assetCounts(comps, deps);
    expect(c.get('d')).toEqual({ upstream: 2, downstream: 0 }); // a, c
    expect(c.get('e')).toEqual({ upstream: 2, downstream: 0 }); // c, b
  });
});

describe('servicesForAsset', () => {
  const svc = (id: string, criticality: string, comps: Array<[string, boolean]>): BusinessServiceRead =>
    ({ id, model_id: 'm', external_key: id, name: id, criticality, rto_target_minutes: 60, rpo_target_minutes: 15, components: comps.map(([component_id, mandatory]) => ({ component_id, mandatory, weight: '1' })) }) as BusinessServiceRead;
  const services = [svc('s1', 'medium', [['a', false]]), svc('s2', 'critical', [['b', true], ['c', true]]), svc('s3', 'high', [['x', true]]), svc('s4', 'high', [['a', true], ['b', true]])];
  it('прямые и через зависимости; прямой сервис не дублируется', () => {
    const r = servicesForAsset(services, 'a', new Set(['b', 'c']));
    expect(r.direct.map((d) => [d.service.id, d.mandatory])).toEqual([['s4', true], ['s1', false]]);
    expect(r.indirect.map((i) => [i.service.id, i.assetIds])).toEqual([['s2', ['b', 'c']]]);
  });
  it('нет связей — пусто', () => {
    expect(servicesForAsset(services, 'zz', new Set())).toEqual({ direct: [], indirect: [] });
  });
});
