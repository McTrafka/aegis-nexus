import { describe, expect, it } from 'vitest';
import { applyEdit, dependencyActive, draftToFile, editCounts, emptyEdit, isDraftBatch, toggle, type DraftBatch } from './llmDraft';

const draft = (): DraftBatch => ({
  schema_version: '1.0',
  components: [
    { external_key: 'gw', name: 'Шлюз', component_type: 'gateway', criticality: 'critical' },
    { external_key: 'proc', name: 'Процессинг', component_type: 'application', criticality: 'critical' },
    { external_key: 'db', name: 'БД', component_type: 'database', criticality: 'high' },
  ],
  dependencies: [
    { provider_id: 'proc', dependent_id: 'gw', dependency_type: 'hard' },
    { provider_id: 'gw', dependent_id: 'db', dependency_type: 'data' },
  ],
  service_components: [
    { service_id: 's', component_id: 'gw' },
    { service_id: 's', component_id: 'db' },
  ],
  provenance: [
    { entity_type: 'component', entity_key: 'gw', source_type: 'derived' },
    { entity_type: 'component', entity_key: 'db', source_type: 'derived' },
    { entity_type: 'dependency', entity_key: 'x', source_type: 'derived' },
  ],
});

describe('llmDraft', () => {
  it('без правок пакет совпадает с черновиком', () => {
    const d = draft();
    expect(applyEdit(d, emptyEdit())).toEqual(d);
  });

  it('удаление компонента убирает его связи, сервисные связи и provenance', () => {
    const d = draft();
    const out = applyEdit(d, { ...emptyEdit(), removedComponents: new Set(['gw']) });
    expect(out.components.map((c) => c.external_key)).toEqual(['proc', 'db']);
    expect(out.dependencies).toEqual([]);
    expect(out.service_components).toEqual([{ service_id: 's', component_id: 'db' }]);
    expect(out.provenance?.map((p) => p.entity_key)).toEqual(['db', 'x']);
  });

  it('разворот меняет provider и dependent, остальные поля сохраняются, исходник не мутируется', () => {
    const d = draft();
    const out = applyEdit(d, { ...emptyEdit(), reversedDependencies: new Set([0]) });
    expect(out.dependencies[0]).toEqual({ provider_id: 'gw', dependent_id: 'proc', dependency_type: 'hard' });
    expect(d.dependencies[0].provider_id).toBe('proc');
  });

  it('удалённая зависимость не попадает в пакет', () => {
    const out = applyEdit(draft(), { ...emptyEdit(), removedDependencies: new Set([1]) });
    expect(out.dependencies).toHaveLength(1);
  });

  it('счётчики для аудита учитывают каскад и развороты', () => {
    const d = draft();
    const edit = { removedComponents: new Set(['db']), removedDependencies: new Set<number>(), reversedDependencies: new Set([0]) };
    expect(editCounts(d, edit)).toEqual({ components_kept: 2, dependencies_kept: 1, dependencies_removed: 1, dependencies_reversed: 1 });
    expect(dependencyActive(d.dependencies[1], 1, edit)).toBe(false);
  });

  it('toggle не мутирует множество', () => {
    const s = new Set([1]);
    expect([...toggle(s, 2)]).toEqual([1, 2]);
    expect([...toggle(s, 1)]).toEqual([]);
    expect([...s]).toEqual([1]);
  });

  it('isDraftBatch отвергает чужую форму', () => {
    expect(isDraftBatch(draft())).toBe(true);
    expect(isDraftBatch({ components: [] })).toBe(false);
    expect(isDraftBatch(null)).toBe(false);
  });

  it('файл для импорта — JSON с фиксированным именем', async () => {
    const f = draftToFile(draft());
    expect(f.name).toBe('ai-draft-reviewed.json');
    expect(JSON.parse(await f.text()).components).toHaveLength(3);
  });
});
