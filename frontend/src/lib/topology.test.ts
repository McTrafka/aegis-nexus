import { describe, expect, it } from 'vitest';
import { directLinks, impactedBy, layoutTopology, NODE_H } from './topology';

const n = (id: string, critical = false) => ({ id, label: id, sub: 't', critical });

describe('layoutTopology', () => {
  it('поставщики выше зависимых, слои по самому длинному пути', () => {
    const l = layoutTopology([n('fw'), n('ad'), n('erp', true), n('db')], [
      { id: '1', from: 'fw', to: 'ad' },
      { id: '2', from: 'ad', to: 'erp' },
      { id: '3', from: 'db', to: 'erp' },
      { id: '4', from: 'fw', to: 'erp' },
    ]);
    const layer = Object.fromEntries(l.nodes.map((x) => [x.id, x.layer]));
    expect(layer).toEqual({ fw: 0, db: 0, ad: 1, erp: 2 });
    expect(l.hasCycle).toBe(false);
    const e = l.edges.find((x) => x.id === '2')!;
    expect(e.y2 > e.y1).toBe(true);
  });

  it('цикл не зависает и помечается', () => {
    const l = layoutTopology([n('a'), n('b')], [{ id: '1', from: 'a', to: 'b' }, { id: '2', from: 'b', to: 'a' }]);
    expect(l.hasCycle).toBe(true);
    expect(l.nodes.length).toBe(2);
  });

  it('рёбра к неизвестным узлам и петли отбрасываются', () => {
    const l = layoutTopology([n('a')], [{ id: '1', from: 'a', to: 'x' }, { id: '2', from: 'a', to: 'a' }]);
    expect(l.edges.length).toBe(0);
    expect(l.height >= NODE_H).toBe(true);
  });

  it('критические активы первыми в слое', () => {
    const l = layoutTopology([n('b'), n('a'), n('z', true)], []);
    expect(l.nodes.sort((x, y) => x.x - y.x).map((x) => x.id)).toEqual(['z', 'a', 'b']);
  });
});

describe('связи актива', () => {
  const deps = [
    { provider_id: 'db', dependent_id: 'erp' },
    { provider_id: 'ad', dependent_id: 'erp' },
    { provider_id: 'erp', dependent_id: 'portal' },
    { provider_id: 'portal', dependent_id: 'mobile' },
  ];
  it('зависит от / влияет на', () => {
    const r = directLinks('erp', deps);
    expect(r.dependsOn.map((d) => d.provider_id)).toEqual(['db', 'ad']);
    expect(r.affects.map((d) => d.dependent_id)).toEqual(['portal']);
  });
  it('последствия отказа — транзитивно', () => {
    expect([...impactedBy('db', deps)].sort()).toEqual(['erp', 'mobile', 'portal']);
  });
});
