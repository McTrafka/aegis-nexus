import { describe, expect, it } from 'vitest';
import type { InfrastructureApprovalRead } from '../api/types';
import { assetSources, infrastructureErrorHint, INFRA_STAGE_LABEL, summarizeInfrastructure } from './infrastructureApproval';

const V = 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee';
const SUB = '00000000-0000-4000-8000-0000000000aa';
const A1 = '00000000-0000-4000-8000-0000000000bb';
const A2 = '00000000-0000-4000-8000-0000000000cc';
const SHA = 'a'.repeat(60) + 'b072';
const T = '2026-11-28T10:00:00Z';

function state(status: 'pending' | 'approved' | 'rejected' | 'revoked' | null, approvers: string[] = [], active = false): InfrastructureApprovalRead {
  return {
    purpose: 'infrastructure_model',
    records_schema: 'infrastructure-records-1.0',
    review: status && {
      id: '10000000-0000-4000-8000-000000000001', status, submitted_by: SUB, profile_checksum: 'p1', source_sha256: SHA,
      records_schema: 'infrastructure-records-1.0', summary: { component: 3, dependency: 2, business_service: 1, service_component: 2 },
      submitted_at: T, decided_at: null, revoked_at: status === 'revoked' ? T : null, revoked_by: status === 'revoked' ? A1 : null,
    },
    decisions: approvers.map((by, i) => ({ id: `20000000-0000-4000-8000-00000000000${i}`, decision: 'approved' as const, decided_by: by, decided_at: T, profile_checksum: 'p1' })),
    active,
    active_review_id: active ? '10000000-0000-4000-8000-000000000001' : null,
    previous_reviews: 0,
  };
}

describe('summarizeInfrastructure', () => {
  it('walks the stages of the four-eyes approval', () => {
    expect(summarizeInfrastructure(state(null)).stage).toBe('not_submitted');
    expect(summarizeInfrastructure(state('pending')).stage).toBe('awaiting_first');
    expect(summarizeInfrastructure(state('pending', [A1])).stage).toBe('awaiting_second');
    expect(summarizeInfrastructure(state('approved', [A1, A2], true))).toMatchObject({ stage: 'approved', approvals: 2 });
    expect(summarizeInfrastructure(state('rejected')).stage).toBe('rejected');
    expect(summarizeInfrastructure(state('revoked', [A1, A2])).stage).toBe('revoked');
  });
  it('an approved review that is no longer active (profile, file or blockers changed) is not presented as permission', () => {
    const s = summarizeInfrastructure(state('approved', [A1, A2], false));
    expect(s.stage).toBe('inactive');
    expect(INFRA_STAGE_LABEL[s.stage]).toContain('не действует');
  });
  it('knows whether the user submitted or already voted', () => {
    expect(summarizeInfrastructure(state('pending', [A1]), SUB)).toMatchObject({ userSubmitted: true, userVoted: false });
    expect(summarizeInfrastructure(state('pending', [A1]), A1)).toMatchObject({ userSubmitted: false, userVoted: true });
    expect(summarizeInfrastructure(state('pending', [A1]), A2)).toMatchObject({ userSubmitted: false, userVoted: false });
  });
  it('the same reviewer twice counts once', () => {
    expect(summarizeInfrastructure(state('pending', [A1, A1])).approvals).toBe(1);
  });
});

describe('infrastructureErrorHint', () => {
  it('explains that an ML approval is not enough', () => {
    expect(infrastructureErrorHint(409, 'infrastructure_dataset.not_approved')).toContain('ML-одобрение не считается');
    expect(infrastructureErrorHint(422, 'infrastructure_dataset.schema_invalid')).toContain('infrastructure-records-1.0');
    expect(infrastructureErrorHint(409, 'infrastructure_dataset.policy_violation')).toContain('cyber_risk_modelling');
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
