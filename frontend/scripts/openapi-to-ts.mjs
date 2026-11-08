// Генератор TypeScript-типов из OpenAPI 3.1 (components.schemas) без внешних зависимостей.
// Формат вывода совместим с openapi-typescript: `components['schemas']['Name']`.
// Используется командой `npm run gen:api` и тестом актуальности src/api/contract.test.ts.

const IDENT = /^[A-Za-z_$][A-Za-z0-9_$]*$/;

function key(name) {
  return IDENT.test(name) ? name : JSON.stringify(name);
}

function lit(v) {
  return JSON.stringify(v);
}

function typeOf(schema, indent) {
  if (!schema || typeof schema !== 'object' || Object.keys(schema).length === 0) return 'unknown';
  if (schema.$ref) {
    const name = schema.$ref.split('/').pop();
    return `components["schemas"][${lit(name)}]`;
  }
  if (Array.isArray(schema.anyOf) || Array.isArray(schema.oneOf)) {
    const parts = [...new Set((schema.anyOf ?? schema.oneOf).map((s) => typeOf(s, indent)))];
    return parts.join(' | ');
  }
  if (Array.isArray(schema.allOf)) return schema.allOf.map((s) => typeOf(s, indent)).join(' & ');
  if (Array.isArray(schema.enum)) return schema.enum.map(lit).join(' | ');
  if ('const' in schema) return lit(schema.const);

  const t = schema.type;
  if (Array.isArray(t)) return t.map((x) => typeOf({ ...schema, type: x }, indent)).join(' | ');
  switch (t) {
    case 'string':
      return 'string';
    case 'integer':
    case 'number':
      return 'number';
    case 'boolean':
      return 'boolean';
    case 'null':
      return 'null';
    case 'array':
      return `(${typeOf(schema.items, indent)})[]`;
    case 'object':
    case undefined:
      return objectType(schema, indent);
    default:
      return 'unknown';
  }
}

function objectType(schema, indent) {
  const props = schema.properties ?? {};
  const required = new Set(schema.required ?? []);
  const pad = '  '.repeat(indent + 1);
  const lines = [];
  for (const [name, prop] of Object.entries(props)) {
    const opt = required.has(name) ? '' : '?';
    lines.push(`${pad}${key(name)}${opt}: ${typeOf(prop, indent + 1)};`);
  }
  const ap = schema.additionalProperties;
  if (ap === true || (ap === undefined && lines.length === 0)) {
    lines.push(`${pad}[key: string]: unknown;`);
  } else if (ap && typeof ap === 'object') {
    lines.push(`${pad}[key: string]: ${typeOf(ap, indent + 1)};`);
  }
  if (!lines.length) return 'Record<string, never>';
  return `{\n${lines.join('\n')}\n${'  '.repeat(indent)}}`;
}

/** @param {any} doc OpenAPI document @returns {string} содержимое schema.d.ts */
export function openapiToTs(doc) {
  const schemas = doc?.components?.schemas ?? {};
  const out = [];
  out.push('// АВТОГЕНЕРИРУЕМЫЙ ФАЙЛ — не редактировать вручную.');
  out.push(`// Источник: ${doc?.info?.title ?? 'OpenAPI'} ${doc?.info?.version ?? ''} (OpenAPI ${doc?.openapi ?? '?'})`);
  out.push('// Обновление: npm run gen:api');
  out.push('');
  out.push('export interface components {');
  out.push('  schemas: {');
  for (const name of Object.keys(schemas).sort()) {
    const s = schemas[name];
    if (s.description) out.push(`    /** ${String(s.description).replace(/\*\//g, '*\\/').split('\n')[0]} */`);
    out.push(`    ${key(name)}: ${typeOf(s, 2)};`);
  }
  out.push('  };');
  out.push('}');
  out.push('');
  return out.join('\n');
}

/** Модуль с версией контракта для рантайма (в .d.ts значения не попадают в сборку). */
export function contractVersionModule(doc) {
  return [
    '// АВТОГЕНЕРИРУЕМЫЙ ФАЙЛ — не редактировать вручную. Обновление: npm run gen:api',
    `export const OPENAPI_VERSION = ${lit(doc?.info?.version ?? '')};`,
    '',
  ].join('\n');
}
