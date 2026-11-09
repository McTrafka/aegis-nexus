// Проверка запросов против OpenAPI (используется только в тестах).
// Валидирует: существование операции (метод + шаблон пути), объявленные query-параметры,
// тело запроса по JSON Schema (required, extra=forbid, типы, enum, границы, длины, uuid).

export interface JsonSchema {
  $ref?: string;
  type?: string | string[];
  properties?: Record<string, JsonSchema>;
  required?: string[];
  additionalProperties?: boolean | JsonSchema;
  items?: JsonSchema;
  anyOf?: JsonSchema[];
  oneOf?: JsonSchema[];
  allOf?: JsonSchema[];
  enum?: unknown[];
  const?: unknown;
  format?: string;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  minItems?: number;
  maxItems?: number;
}

interface Parameter {
  name: string;
  in: 'query' | 'header' | 'path' | 'cookie';
  required?: boolean;
  schema?: JsonSchema;
}

export interface Operation {
  parameters?: Parameter[];
  requestBody?: { required?: boolean; content?: Record<string, { schema?: JsonSchema }> };
}

export interface OpenApiDoc {
  info: { version: string };
  paths: Record<string, Record<string, Operation>>;
  components: { schemas: Record<string, JsonSchema> };
}

export interface MatchedOperation {
  template: string;
  method: string;
  op: Operation;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function findOperation(doc: OpenApiDoc, method: string, pathname: string): MatchedOperation | null {
  const m = method.toLowerCase();
  for (const [template, ops] of Object.entries(doc.paths)) {
    const re = new RegExp(`^${template.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{[^}]+\}/g, '[^/]+')}$`);
    if (re.test(pathname) && ops[m]) return { template, method: m.toUpperCase(), op: ops[m] };
  }
  return null;
}

function resolve(doc: OpenApiDoc, s: JsonSchema): JsonSchema {
  let cur = s;
  while (cur.$ref) cur = doc.components.schemas[cur.$ref.split('/').pop()!] ?? {};
  return cur;
}

function typeMatches(t: string, v: unknown): boolean {
  switch (t) {
    case 'string':
      return typeof v === 'string';
    case 'integer':
      return typeof v === 'number' && Number.isInteger(v);
    case 'number':
      return typeof v === 'number' && Number.isFinite(v);
    case 'boolean':
      return typeof v === 'boolean';
    case 'null':
      return v === null;
    case 'array':
      return Array.isArray(v);
    case 'object':
      return typeof v === 'object' && v !== null && !Array.isArray(v);
    default:
      return true;
  }
}

/** Возвращает список нарушений (пустой — значение соответствует схеме). */
export function validateValue(doc: OpenApiDoc, schema: JsonSchema, value: unknown, path = '$'): string[] {
  const s = resolve(doc, schema);
  if (s.anyOf || s.oneOf) {
    const variants = (s.anyOf ?? s.oneOf)!;
    const results = variants.map((v) => validateValue(doc, v, value, path));
    if (results.some((r) => r.length === 0)) return [];
    return [`${path}: не подходит ни под один вариант (${results.map((r) => r[0]).join(' | ')})`];
  }
  if (s.allOf) return s.allOf.flatMap((v) => validateValue(doc, v, value, path));
  const errs: string[] = [];
  if (s.enum && !s.enum.includes(value)) errs.push(`${path}: ${JSON.stringify(value)} не из enum ${JSON.stringify(s.enum)}`);
  if ('const' in s && s.const !== value) errs.push(`${path}: ожидалось ${JSON.stringify(s.const)}`);
  if (s.type) {
    const types = Array.isArray(s.type) ? s.type : [s.type];
    if (!types.some((t) => typeMatches(t, value))) {
      errs.push(`${path}: тип ${value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value}, ожидался ${types.join('|')}`);
      return errs;
    }
  }
  if (typeof value === 'number') {
    if (s.minimum !== undefined && value < s.minimum) errs.push(`${path}: ${value} < minimum ${s.minimum}`);
    if (s.maximum !== undefined && value > s.maximum) errs.push(`${path}: ${value} > maximum ${s.maximum}`);
    if (s.exclusiveMinimum !== undefined && value <= s.exclusiveMinimum) errs.push(`${path}: ${value} <= exclusiveMinimum ${s.exclusiveMinimum}`);
    if (s.exclusiveMaximum !== undefined && value >= s.exclusiveMaximum) errs.push(`${path}: ${value} >= exclusiveMaximum ${s.exclusiveMaximum}`);
  }
  if (typeof value === 'string') {
    if (s.minLength !== undefined && value.length < s.minLength) errs.push(`${path}: длина < ${s.minLength}`);
    if (s.maxLength !== undefined && value.length > s.maxLength) errs.push(`${path}: длина > ${s.maxLength}`);
    if (s.pattern && !new RegExp(s.pattern).test(value)) errs.push(`${path}: не соответствует pattern ${s.pattern}`);
    if (s.format === 'uuid' && !UUID.test(value)) errs.push(`${path}: не UUID`);
  }
  if (Array.isArray(value)) {
    if (s.minItems !== undefined && value.length < s.minItems) errs.push(`${path}: элементов < ${s.minItems}`);
    if (s.maxItems !== undefined && value.length > s.maxItems) errs.push(`${path}: элементов > ${s.maxItems}`);
    if (s.items) value.forEach((v, i) => errs.push(...validateValue(doc, s.items!, v, `${path}[${i}]`)));
  }
  if (typeMatches('object', value) && (s.properties || s.required || s.additionalProperties !== undefined)) {
    const obj = value as Record<string, unknown>;
    for (const r of s.required ?? []) if (!(r in obj)) errs.push(`${path}.${r}: обязательное поле отсутствует`);
    for (const [k, v] of Object.entries(obj)) {
      const ps = s.properties?.[k];
      if (ps) errs.push(...validateValue(doc, ps, v, `${path}.${k}`));
      else if (s.additionalProperties === false) errs.push(`${path}.${k}: лишнее поле (extra=forbid)`);
      else if (s.additionalProperties && typeof s.additionalProperties === 'object') errs.push(...validateValue(doc, s.additionalProperties, v, `${path}.${k}`));
    }
  }
  return errs;
}

export interface RecordedRequest {
  method: string;
  url: string;
  headers: Headers;
  body: unknown;
  /** multipart/form-data: имя поля → число переданных файлов/значений. */
  form?: Record<string, number>;
}

/** Поля FormData для проверки multipart-запросов. */
export function formFields(fd: FormData): Record<string, number> {
  const out: Record<string, number> = {};
  fd.forEach((_v, k) => {
    out[k] = (out[k] ?? 0) + 1;
  });
  return out;
}

/** Полная проверка запроса. Возвращает список нарушений. */
export function validateRequest(doc: OpenApiDoc, req: RecordedRequest): { match: MatchedOperation | null; errors: string[] } {
  const u = new URL(req.url, 'http://localhost');
  const match = findOperation(doc, req.method, u.pathname);
  if (!match) return { match, errors: [`${req.method} ${u.pathname}: операции нет в OpenAPI`] };
  const errors: string[] = [];
  const params = match.op.parameters ?? [];
  for (const [name, val] of u.searchParams) {
    const p = params.find((x) => x.in === 'query' && x.name === name);
    if (!p) {
      errors.push(`query ${name}: не объявлен в контракте`);
      continue;
    }
    if (p.schema) {
      const s = resolve(doc, p.schema);
      const types = Array.isArray(s.type) ? s.type : s.type ? [s.type] : [];
      const coerced = types.includes('integer') || types.includes('number') ? Number(val) : val;
      errors.push(...validateValue(doc, p.schema, coerced, `query.${name}`));
    }
  }
  for (const p of params) {
    if (p.in === 'query' && p.required && !u.searchParams.has(p.name)) errors.push(`query ${p.name}: обязателен`);
    if (p.in === 'header' && p.required && !req.headers.get(p.name)) errors.push(`header ${p.name}: обязателен`);
  }
  const rb = match.op.requestBody;
  const multipart = rb?.content?.['multipart/form-data']?.schema;
  if (rb && multipart) {
    const s = resolve(doc, multipart);
    if (!req.form) errors.push('ожидается multipart/form-data');
    else {
      for (const r of s.required ?? []) if (!req.form[r]) errors.push(`form.${r}: обязательное поле отсутствует`);
      for (const [k, n] of Object.entries(req.form)) {
        const ps = s.properties?.[k];
        if (!ps) errors.push(`form.${k}: лишнее поле`);
        else if (n > 1 && resolve(doc, ps).type !== 'array') errors.push(`form.${k}: поле принимает одно значение`);
      }
    }
  } else if (rb) {
    const schema = rb.content?.['application/json']?.schema;
    if (req.body === undefined || req.body === null) {
      if (rb.required) errors.push('тело запроса обязательно');
    } else if (schema) {
      errors.push(...validateValue(doc, schema, req.body, 'body'));
    }
  } else if (req.body !== undefined && req.body !== null) {
    errors.push('операция не принимает тело запроса');
  }
  return { match, errors };
}
