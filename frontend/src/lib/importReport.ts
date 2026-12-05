// Отчёт проверки импорта. В OpenAPI ImportPreview.validation_report — object без схемы;
// структура взята из backend (import_validation.validate_envelope): status, schema_version,
// summary{...counts, errors, warnings}, issues[{code, severity, message, entity_type?, entity_key?,
// field_name?, node_ids?, dependency_ids?, cycle_path?}].

import { lazyRecord, t } from '../i18n/core';

export interface ImportIssue {
  code: string;
  severity: 'error' | 'warning' | string;
  message: string;
  where: string;
  cyclePath: string[];
}

export interface ImportReport {
  status: 'valid' | 'invalid' | string | null;
  schemaVersion: string | null;
  counts: Array<[string, number]>;
  errors: number;
  warnings: number;
  issues: ImportIssue[];
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const str = (v: unknown) => (typeof v === 'string' ? v : v === undefined || v === null ? '' : String(v));

const COUNT_LABELS: Record<string, string> = lazyRecord<string>({
  components: () => t('infra.importCountComponents'),
  dependencies: () => t('infra.importCountDependencies'),
  business_services: () => t('infra.importCountServices'),
  service_components: () => t('infra.importCountServiceComponents'),
  redundancy_groups: () => t('infra.importCountRedundancy'),
  provenance: () => t('infra.importCountProvenance'),
});

export function countLabel(key: string): string {
  return COUNT_LABELS[key] ?? key;
}

export function normalizeImportReport(raw: unknown): ImportReport | null {
  if (!isObj(raw)) return null;
  const summary = isObj(raw.summary) ? raw.summary : {};
  const counts = Object.entries(summary)
    .filter(([k, v]) => k !== 'errors' && k !== 'warnings' && typeof v === 'number')
    .map(([k, v]) => [k, v as number] as [string, number]);
  const issues = (Array.isArray(raw.issues) ? raw.issues : []).filter(isObj).map((i) => {
    const where = [i.entity_type, i.entity_key, i.field_name].map(str).filter(Boolean).join(' · ');
    return {
      code: str(i.code) || 'issue',
      severity: str(i.severity) || 'error',
      message: str(i.message),
      where,
      cyclePath: Array.isArray(i.cycle_path) ? i.cycle_path.map(str) : [],
    };
  });
  const num = (v: unknown, fallback: number) => (typeof v === 'number' ? v : fallback);
  return {
    status: typeof raw.status === 'string' ? raw.status : null,
    schemaVersion: typeof raw.schema_version === 'string' ? raw.schema_version : null,
    counts,
    errors: num(summary.errors, issues.filter((i) => i.severity === 'error').length),
    warnings: num(summary.warnings, issues.filter((i) => i.severity === 'warning').length),
    issues,
  };
}

/** Проверка выбора файлов на клиенте — те же правила, что у backend (_detect_format). */
export const CSV_ALLOWED = [
  'manifest.json',
  'business_services.csv',
  'components.csv',
  'dependencies.csv',
  'service_components.csv',
  'redundancy_groups.csv',
  'provenance.csv',
];
const SAFE_JSON = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}\.json$/;

export function checkImportSelection(names: string[]): { format: 'json' | 'csv' | null; error: string | null } {
  if (!names.length) return { format: null, error: t('infra.importSelectFiles') };
  if (names.length === 1 && SAFE_JSON.test(names[0]) && names[0] !== 'manifest.json') return { format: 'json', error: null };
  if (names.includes('manifest.json')) {
    const extra = names.filter((n) => !CSV_ALLOWED.includes(n));
    if (extra.length) return { format: null, error: t('infra.importBadCsvFiles', { files: extra.join(', ') }) };
    const missing = CSV_ALLOWED.slice(0, 4).filter((n) => !names.includes(n));
    if (missing.length) return { format: null, error: t('infra.importMissingFiles', { files: missing.join(', ') }) };
    return { format: 'csv', error: null };
  }
  return { format: null, error: t('infra.importUploadHint') };
}
