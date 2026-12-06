// RFC 7807 / application/problem+json — разбор и пользовательские сообщения.

import { lazyRecord, serverKeys, t, tryT } from '../i18n/core';
import type { Lang, MsgKey } from '../i18n/core';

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
const STATUS_TITLES: Record<number, string> = lazyRecord<string>({
  0: () => t('common.title0'),
  400: () => t('common.title400'),
  401: () => t('common.title401'),
  403: () => t('common.title403'),
  404: () => t('common.title404'),
  405: () => t('common.title405'),
  409: () => t('common.title409'),
  412: () => t('common.title412'),
  413: () => t('common.title413'),
  422: () => t('common.title422'),
  428: () => t('common.title428'),
  429: () => t('common.title429'),
  500: () => t('common.title500'),
  502: () => t('common.title502'),
  503: () => t('common.title503'),
  504: () => t('common.title504'),
});

/** Подсказки, что делать пользователю, для статусов из ТЗ (401/403/404/409/422/428/429/503). */
const STATUS_HINTS: Record<number, string> = lazyRecord<string>({
  0: () => t('common.hint0'),
  401: () => t('common.hint401'),
  403: () => t('common.hint403'),
  404: () => t('common.hint404'),
  405: () => t('common.hint405'),
  409: () => t('common.hint409'),
  412: () => t('common.hint412'),
  422: () => t('common.hint422'),
  428: () => t('common.hint428'),
  429: () => t('common.hint429'),
  500: () => t('common.hint500'),
  503: () => t('common.hint503'),
});

export function statusTitle(status: number): string {
  if (STATUS_TITLES[status]) return STATUS_TITLES[status];
  if (status >= 500) return STATUS_TITLES[500];
  return t('common.errUnknown', { status });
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

// --- перевод серверных сообщений (code / текст -> словари problems.ts) ---

export interface LocalizedProblem {
  title: string;
  detail?: string;
  /** Исходный английский текст сервера, если он отличается от показанного. */
  serverTitle?: string;
  serverDetail?: string;
}

interface DetailPattern {
  key: string;
  re: RegExp;
}

let patternCache: DetailPattern[] | null = null;

/** Тексты сервера с подстановкой (f-строки): ключ словаря содержит {0}, {1}... */
function detailPatterns(): DetailPattern[] {
  if (!patternCache) {
    patternCache = serverKeys('problemDetail')
      .filter((k) => /\{\d+\}/.test(k))
      .map((key) => {
        const source = key
          .split(/\{\d+\}/)
          .map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
          .join('(.+?)');
        return { key, re: new RegExp(`^${source}$`, 's') };
      });
  }
  return patternCache;
}

function translateDetail(code: string | undefined, detail: string, lang?: Lang): string | undefined {
  const exact = tryT('problemDetail', detail, undefined, lang);
  if (exact !== undefined) return exact;
  for (const { key, re } of detailPatterns()) {
    const m = re.exec(detail);
    if (m) {
      const params: Record<string, string> = {};
      m.slice(1).forEach((v, i) => (params[String(i)] = v));
      return tryT('problemDetail', key, params, lang);
    }
  }
  // detail формируется на сервере динамически: общее пояснение по code (текст сервера остаётся в тех. сведениях)
  return code ? tryT('problemFallback', code, undefined, lang) : undefined;
}

/**
 * Заголовок и пояснение ошибки на текущем (или заданном) языке. Переводит по code и по точному
 * английскому тексту сервера; неизвестные code и тексты показываются как пришли с сервера.
 */
export function localizeProblem(problem: Problem, lang?: Lang): LocalizedProblem {
  const serverTitle = typeof problem.title === 'string' ? problem.title : '';
  const serverDetail = typeof problem.detail === 'string' && problem.detail ? problem.detail : undefined;
  const code = typeof problem.code === 'string' ? problem.code : undefined;
  const title = (code ? tryT('problemTitle', code, undefined, lang) : undefined) ?? serverTitle;
  const detail = serverDetail ? translateDetail(code, serverDetail, lang) ?? serverDetail : undefined;
  return {
    title,
    detail,
    serverTitle: serverTitle && serverTitle !== title ? serverTitle : undefined,
    serverDetail: serverDetail && serverDetail !== detail ? serverDetail : undefined,
  };
}

/** Одна строка для мест, где ошибка показывается без ErrorPanel (job.error, run.error). */
export function localizeErrorText(error: { code?: unknown; title?: unknown; detail?: unknown; message?: unknown } | null | undefined): string | null {
  if (!error) return null;
  const str = (v: unknown) => (typeof v === 'string' && v ? v : undefined);
  const p = localizeProblem({ code: str(error.code), title: str(error.title), detail: str(error.detail) ?? str(error.message) });
  return p.detail ?? (p.title || null);
}

// --- ошибки полей 422 (FastAPI / pydantic) ---

function ctxNum(ctx: unknown, key: string): string | undefined {
  if (!isObject(ctx)) return undefined;
  const v = ctx[key];
  return typeof v === 'number' || typeof v === 'string' ? String(v) : undefined;
}

/** Перевод сообщения pydantic по type; undefined — тип неизвестен, остаётся текст сервера. */
function pydanticMessage(item: Record<string, unknown>): string | undefined {
  const type = item.type;
  if (typeof type !== 'string') return undefined;
  const ctx = item.ctx;
  const n = (key: string) => ctxNum(ctx, key);
  const withN = (key: MsgKey, ctxKey: string) => {
    const v = n(ctxKey);
    return v === undefined ? undefined : t(key, { n: v });
  };
  switch (type) {
    case 'missing':
      return t('common.feMissing');
    case 'string_too_short':
      return withN('common.feTooShort', 'min_length');
    case 'string_too_long':
      return withN('common.feTooLong', 'max_length');
    case 'string_pattern_mismatch':
      return t('common.fePattern');
    case 'int_parsing':
    case 'int_parsing_size':
    case 'int_type':
    case 'int_from_float':
      return t('common.feInt');
    case 'float_parsing':
    case 'float_type':
    case 'decimal_parsing':
    case 'decimal_type':
      return t('common.feNumber');
    case 'greater_than_equal':
      return withN('common.feGe', 'ge');
    case 'greater_than':
      return withN('common.feGt', 'gt');
    case 'less_than_equal':
      return withN('common.feLe', 'le');
    case 'less_than':
      return withN('common.feLt', 'lt');
    case 'enum':
    case 'literal_error': {
      const v = n('expected');
      return v === undefined ? undefined : t('common.feEnum', { v });
    }
    case 'uuid_parsing':
    case 'uuid_type':
      return t('common.feUuid');
    case 'json_invalid':
      return t('common.feJson');
    case 'extra_forbidden':
      return t('common.feExtra');
    case 'string_type':
      return t('common.feString');
    case 'bool_parsing':
    case 'bool_type':
      return t('common.feBool');
    case 'list_type':
      return t('common.feList');
    case 'dict_type':
    case 'model_attributes_type':
      return t('common.feObject');
    case 'too_short':
      return withN('common.feListMin', 'min_length');
    case 'too_long':
      return withN('common.feListMax', 'max_length');
    case 'datetime_parsing':
    case 'datetime_type':
    case 'date_parsing':
    case 'date_type':
    case 'date_from_datetime_parsing':
      return t('common.feDate');
    case 'value_error': {
      // pydantic: «Value error, <текст валидатора>» — текст валидатора пишет backend по-английски
      const raw = typeof item.msg === 'string' ? item.msg.replace(/^Value error,\s*/i, '') : '';
      return raw ? t('common.feValue', { msg: raw }) : t('common.errInvalidValue');
    }
    default:
      return undefined;
  }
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
        (typeof item.msg === 'string' && (pydanticMessage(item) ?? item.msg)) ||
        (typeof item.reason === 'string' && item.reason) ||
        (typeof item.detail === 'string' && item.detail) ||
        t('common.errInvalidValue');
      out.push({ field: field || t('common.errRequest'), message });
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
    return new ApiError(0, { title: t('common.errAborted'), code: 'client.aborted' });
  }
  return new ApiError(0, {
    title: statusTitle(0),
    code: 'client.error',
    detail: e instanceof Error ? e.message : undefined,
  });
}
