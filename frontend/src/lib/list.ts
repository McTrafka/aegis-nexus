// Нормализация списочных ответов: поддерживает массив и обёртки {items}/{data}/{results}.

export interface ListPage<T> {
  items: T[];
  total: number | null;
}

export function asList<T>(body: unknown): ListPage<T> {
  if (Array.isArray(body)) return { items: body as T[], total: body.length };
  if (body && typeof body === 'object') {
    const o = body as Record<string, unknown>;
    for (const key of ['items', 'data', 'results', 'records']) {
      if (Array.isArray(o[key])) {
        const items = o[key] as T[];
        const total =
          typeof o.total === 'number' ? o.total : typeof o.count === 'number' ? o.count : items.length;
        return { items, total };
      }
    }
  }
  return { items: [], total: 0 };
}
