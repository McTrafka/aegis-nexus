import { describe, expect, it } from 'vitest';
import type { InfrastructureReadinessRead } from '../api/types';
import { assetSources, CHECK_LABEL, infrastructureErrorHint, reasonLabel, summarizeReadiness } from './infrastructureDataset';

const V = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';
const SHA = 'a'.repeat(60) + 'b072';
const T = '2026-11-29T10:00:00Z';
const CODES = ['schema', 'file_sha256', 'provenance', 'usage_rights', 'privacy_findings', 'organization'] as const;

function state(failing: Partial<Record<(typeof CODES)[number], string[]>>, granted: boolean): InfrastructureReadinessRead {
  const checks = CODES.map((code) => ({ code, passed: !failing[code], reasons: failing[code] ?? [] }));
  const ready = checks.every((c) => c.passed);
  return {
    purpose: 'infrastructure_model', records_schema: 'infrastructure-records-1.0', dataset_version_id: V, source_sha256: SHA,
    records: { component: 3, dependency: 2, business_service: 1, service_component: 2 }, checks, ready, granted, can_import: ready && granted,
  };
}

describe('summarizeReadiness', () => {
  it('only the granted account with all checks passed may import', () => {
    expect(summarizeReadiness(state({}, true))).toEqual({ failed: [], blockedBy: 'none' });
    expect(summarizeReadiness(state({}, false)).blockedBy).toBe('right');
  });
  it('failed data checks come first, whatever the right', () => {
    const s = summarizeReadiness(state({ privacy_findings: ['policy.finding_unresolved'] }, true));
    expect(s.blockedBy).toBe('checks');
    expect(s.failed.map((c) => c.code)).toEqual(['privacy_findings']);
    expect(summarizeReadiness(undefined).blockedBy).toBe('checks');
  });
  it('labels every check and reason code', () => {
    for (const code of CODES) expect(CHECK_LABEL[code]).toBeTruthy();
    expect(reasonLabel('usage.purpose_not_permitted')).toContain('cyber_risk_modelling');
    expect(reasonLabel('unknown.code')).toBe('unknown.code');
  });
});

describe('infrastructureErrorHint', () => {
  it('explains that the Admin role is not enough', () => {
    expect(infrastructureErrorHint(403, 'infrastructure_dataset.not_granted')).toContain('Роль администратора его не даёт');
    expect(infrastructureErrorHint(409, 'infrastructure_dataset.not_ready')).toContain('проверки');
    expect(infrastructureErrorHint(422, 'infrastructure_dataset.schema_invalid')).toContain('infrastructure-records-1.0');
    expect(infrastructureErrorHint(404, 'ml.dataset.version_not_found')).toContain('организации');
    expect(infrastructureErrorHint(500, 'other')).toBeNull();
  });
});

describe('assetSources', () => {
  it('labels a dataset source with a short sha and keeps the full one', () => {
    const [s] = assetSources([{
      source_type: 'csv', source_ref: `external-dataset-version:${V};sha256:${SHA}`, observed_at: T, confidence: '1',
      verification_status: 'reviewed', verified_by_role: null, field_name: null, note: null, source_dataset_version_id: V, source_sha256: SHA,
    }]);
    expect(s).toMatchObject({ fromDataset: true, sha256: SHA, shortSha: 'aaaaaaaa…b072', datasetVersionId: V, verified: 'проверено' });
    expect(s.label).toContain('Внешний набор данных');
  });
  it('labels other sources by type', () => {
    const [s] = assetSources([{
      source_type: 'manual', source_ref: null, observed_at: T, confidence: '0.5', verification_status: 'unverified',
      verified_by_role: null, field_name: null, note: null, source_dataset_version_id: null, source_sha256: null,
    }]);
    expect(s).toMatchObject({ fromDataset: false, label: 'ручной ввод', shortSha: null, verified: 'не проверено' });
    expect(assetSources(undefined)).toEqual([]);
  });
});
