// RFC 7807 / application/problem+json — разбор и пользовательские сообщения.

export interface Problem {
  type?: string;
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  correlation_id?: string;
  errors?: unknown;
  [key: string]: unknown;
}

export interface FieldError {
  field: string;
  message: string;
}

/** Ошибка API с нормализованным problem-объектом. */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem;
  readonly retryAfter: number | null;

  constructor(status: number, problem: Problem, retryAfter: number | null = null) {
    super(problem.detail || problem.title || `HTTP ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.problem = problem;
    this.retryAfter = retryAfter;
  }

  get code(): string {
    return this.problem.code || `http.${this.status}`;
  }

  get correlationId(): string | undefined {
    return this.problem.correlation_id;
  }
}

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError;
}

/** Заголовки по статусу — показываются, если backend не прислал понятный title. */
const STATUS_TITLES: Record<number, string> = {
  0: 'Нет соединения с API',
  400: 'Некорректный запрос',
  401: 'Требуется вход',
  403: 'Недостаточно прав',
  404: 'Объект или маршрут не найден',
  405: 'Метод не поддерживается',
  409: 'Конфликт изменений',
  412: 'Объект был изменён',
  413: 'Слишком большой файл',
  422: 'Ошибка валидации',
  428: 'Требуется версия объекта',
  429: 'Слишком много запросов',
  500: 'Внутренняя ошибка сервера',
  502: 'API недоступен',
  503: 'Сервис временно недоступен',
  504: 'API не ответил вовремя',
};

/** Подсказки, что делать пользователю, для статусов из ТЗ (401/403/404/409/422/428/429/503). */
const STATUS_HINTS: Record<number, string> = {
  0: 'Проверьте сетевое подключение и доступность сервера.',
  401: 'Сессия истекла или не начата. Войдите снова.',
  403: 'У вашей роли нет разрешения на эту операцию. Обратитесь к администратору.',
  404: 'Объект не существует (удалён или ссылка устарела) либо маршрут отсутствует в API. Если ошибка повторяется — передайте код и correlation ID разработчикам.',
  405: 'Backend не принимает этот HTTP-метод для данного маршрута — это ошибка интеграции frontend. Передайте код и correlation ID разработчикам.',
  409: 'Объект был изменён другим пользователем, либо его текущий статус не допускает операцию. Обновите данные и повторите.',
  412: 'Объект был изменён другим пользователем. Обновите данные и повторите.',
  422: 'Проверьте значения полей.',
  428: 'Операция требует актуальной версии объекта (ETag). Обновите страницу и повторите.',
  429: 'Подождите немного и повторите попытку.',
  500: 'Внутренняя ошибка сервера. Передайте correlation ID администратору — по нему найдётся запись в журнале.',
  503: 'Сервис временно недоступен. Повторите позже.',
};

export function statusTitle(status: number): string {
  if (STATUS_TITLES[status]) return STATUS_TITLES[status];
  if (status >= 500) return STATUS_TITLES[500];
  return `Ошибка ${status}`;
}

export function statusHint(status: number): string | undefined {
  if (STATUS_HINTS[status]) return STATUS_HINTS[status];
  if (status >= 500 && status !== 503) return STATUS_HINTS[500];
  return undefined;
}

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/**
 * Приводит тело ответа об ошибке к Problem. Никогда не возвращает stack trace:
 * поля trace/stack/traceback/exception удаляются.
 */
export function toProblem(status: number, body: unknown, correlationHeader?: string | null): Problem {
  const base: Problem = isObject(body) ? { ...body } : {};
  for (const k of ['stack', 'trace', 'traceback', 'exception', 'stack_trace']) delete base[k];

  // Нестандартные, но частые формы: { error: "..."} / { message: "..." } / { detail: [...] } (FastAPI)
  if (typeof base.detail !== 'string') {
    if (Array.isArray(base.detail)) {
      base.errors = base.errors ?? base.detail;
      base.detail = undefined;
    } else if (typeof base.message === 'string') base.detail = base.message;
    else if (typeof base.error === 'string') base.detail = base.error;
    else base.detail = undefined;
  }
  if (typeof body === 'string' && body.trim() && !/<html|traceback|at\s+\S+\s+\(/i.test(body)) {
    base.detail = body.trim().slice(0, 500);
  }

  return {
    ...base,
    status: typeof base.status === 'number' ? base.status : status,
    title: typeof base.title === 'string' && base.title ? base.title : statusTitle(status),
    correlation_id:
      typeof base.correlation_id === 'string' ? base.correlation_id : correlationHeader || undefined,
  };
}

/** Достаёт ошибки полей из problem.errors (поддерживает несколько распространённых форм). */
export function fieldErrors(problem: Problem): FieldError[] {
  const raw = problem.errors ?? problem.invalid_params ?? problem.violations;
  const out: FieldError[] = [];
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (!isObject(item)) continue;
      let field = '';
      if (typeof item.field === 'string') field = item.field;
      else if (typeof item.name === 'string') field = item.name;
      else if (typeof item.pointer === 'string') field = item.pointer.replace(/^\//, '').replace(/\//g, '.');
      else if (Array.isArray(item.loc)) field = item.loc.filter((p) => p !== 'body').join('.');
      const message =
        (typeof item.message === 'string' && item.message) ||
        (typeof item.msg === 'string' && item.msg) ||
        (typeof item.reason === 'string' && item.reason) ||
        (typeof item.detail === 'string' && item.detail) ||
        'Недопустимое значение';
      out.push({ field: field || '(запрос)', message });
    }
  } else if (isObject(raw)) {
    for (const [field, v] of Object.entries(raw)) {
      const msgs = Array.isArray(v) ? v : [v];
      for (const m of msgs) out.push({ field, message: String(m) });
    }
  }
  return out;
}

/** Преобразует любую ошибку в ApiError — для единообразного отображения. */
export function normalizeError(e: unknown): ApiError {
  if (isApiError(e)) return e;
  if (e instanceof DOMException && e.name === 'AbortError') {
    return new ApiError(0, { title: 'Запрос отменён', code: 'client.aborted' });
  }
  return new ApiError(0, {
    title: statusTitle(0),
    code: 'client.error',
    detail: e instanceof Error ? e.message : undefined,
  });
}
