// Редактирование AI-черновика графа перед импортом. Черновик приходит от локальной модели
// (qwen2.5 7B) и помечен derived/unverified: связи надёжны слабо (F1 ≈ 0,58 на синтетике),
// поэтому человек видит каждую связь, может её убрать или развернуть. Ничего не импортируется
// автоматически — результат уходит в обычный импорт (загрузка → проверка → предпросмотр → commit).

export interface DraftComponent {
  external_key: string;
  name: string;
  component_type: string;
  criticality: string;
}

export interface DraftDependency {
  provider_id: string;
  dependent_id: string;
  dependency_type: string;
  [k: string]: unknown;
}

export type DraftBatch = Record<string, unknown> & {
  components: DraftComponent[];
  dependencies: DraftDependency[];
  service_components?: Array<{ component_id: string; [k: string]: unknown }>;
  provenance?: Array<{ entity_type?: string; entity_key?: string; [k: string]: unknown }>;
};

export interface DraftEdit {
  /** external_key удалённых компонентов */
  removedComponents: ReadonlySet<string>;
  /** индексы удалённых зависимостей в исходном массиве */
  removedDependencies: ReadonlySet<number>;
  /** индексы зависимостей с обращённым направлением */
  reversedDependencies: ReadonlySet<number>;
}

export const emptyEdit = (): DraftEdit => ({
  removedComponents: new Set(),
  removedDependencies: new Set(),
  reversedDependencies: new Set(),
});

export function isDraftBatch(value: unknown): value is DraftBatch {
  return (
    typeof value === 'object' &&
    value !== null &&
    Array.isArray((value as DraftBatch).components) &&
    Array.isArray((value as DraftBatch).dependencies)
  );
}

/** Зависимость действует, если не удалена и оба конца остались в графе. */
export function dependencyActive(dep: DraftDependency, index: number, edit: DraftEdit): boolean {
  return (
    !edit.removedDependencies.has(index) &&
    !edit.removedComponents.has(dep.provider_id) &&
    !edit.removedComponents.has(dep.dependent_id)
  );
}

export function toggle<T>(set: ReadonlySet<T>, value: T): Set<T> {
  const next = new Set(set);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}

/** Собирает пакет для обычного импорта. Исходный черновик не мутируется. */
export function applyEdit(draft: DraftBatch, edit: DraftEdit): DraftBatch {
  const components = draft.components.filter((c) => !edit.removedComponents.has(c.external_key));
  const keys = new Set(components.map((c) => c.external_key));
  const dependencies: DraftDependency[] = [];
  draft.dependencies.forEach((dep, index) => {
    if (!dependencyActive(dep, index, edit)) return;
    dependencies.push(
      edit.reversedDependencies.has(index) ? { ...dep, provider_id: dep.dependent_id, dependent_id: dep.provider_id } : { ...dep },
    );
  });
  return {
    ...draft,
    components,
    dependencies,
    service_components: draft.service_components?.filter((sc) => keys.has(sc.component_id)),
    provenance: draft.provenance?.filter((p) => p.entity_type !== 'component' || (p.entity_key && keys.has(p.entity_key))),
  };
}

export interface DraftEditCounts {
  components_kept: number;
  dependencies_kept: number;
  dependencies_removed: number;
  dependencies_reversed: number;
}

/** Счётчики для журнала аудита (сообщает проверяющий; сервер хранит их как reviewer_reported). */
export function editCounts(draft: DraftBatch, edit: DraftEdit): DraftEditCounts {
  let kept = 0;
  let reversed = 0;
  draft.dependencies.forEach((dep, index) => {
    if (!dependencyActive(dep, index, edit)) return;
    kept += 1;
    if (edit.reversedDependencies.has(index)) reversed += 1;
  });
  return {
    components_kept: draft.components.length - edit.removedComponents.size,
    dependencies_kept: kept,
    dependencies_removed: draft.dependencies.length - kept,
    dependencies_reversed: reversed,
  };
}

export const DRAFT_FILE_NAME = 'ai-draft-reviewed.json';

export function draftToFile(batch: DraftBatch): File {
  return new File([JSON.stringify(batch, null, 2)], DRAFT_FILE_NAME, { type: 'application/json' });
}
