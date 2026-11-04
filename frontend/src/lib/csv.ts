// Генерация CSV (RFC 4180) с защитой от CSV/formula injection.

export type CsvValue = string | number | boolean | null | undefined;

const FORMULA_PREFIX = /^[=+\-@\t\r]/;

export function csvCell(v: CsvValue): string {
  if (v === null || v === undefined) return '';
  let s = typeof v === 'number' ? (Number.isFinite(v) ? String(v) : '') : String(v);
  // Ячейки, начинающиеся с = + - @ TAB CR, Excel интерпретирует как формулы.
  // Отрицательные числа оставляем числами.
  if (typeof v !== 'number' && FORMULA_PREFIX.test(s)) s = `'${s}`;
  if (/[",\r\n;]/.test(s)) s = `"${s.replace(/"/g, '""')}"`;
  return s;
}

export function toCsv(headers: string[], rows: CsvValue[][]): string {
  const lines = [headers.map(csvCell).join(',')];
  for (const r of rows) lines.push(r.map(csvCell).join(','));
  // BOM — чтобы Excel корректно открыл UTF-8 (кириллица)
  return `﻿${lines.join('\r\n')}\r\n`;
}

/** Плоское представление объекта: a.b.c => value. Для экспорта «ключ/значение». */
export function flatten(obj: unknown, prefix = '', out: Array<[string, CsvValue]> = []): Array<[string, CsvValue]> {
  if (obj === null || obj === undefined || typeof obj !== 'object') {
    out.push([prefix || 'value', obj as CsvValue]);
    return out;
  }
  if (Array.isArray(obj)) {
    if (obj.every((x) => x === null || typeof x !== 'object')) {
      out.push([prefix, obj.join('; ')]);
    } else {
      obj.forEach((v, i) => flatten(v, `${prefix}[${i}]`, out));
    }
    return out;
  }
  for (const [k, v] of Object.entries(obj as Record<string, unknown>)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v !== null && typeof v === 'object') flatten(v, key, out);
    else out.push([key, v as CsvValue]);
  }
  return out;
}
