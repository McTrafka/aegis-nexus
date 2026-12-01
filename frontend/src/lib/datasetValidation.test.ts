import { describe, expect, it } from 'vitest';
import { describeValidationFailure, initialValidation } from './datasetValidation';

const job = (p: Partial<{ based_on_version_id: string | null; status: string; outcome: string | null; failure_code: string | null }>) => ({
  based_on_version_id: null, status: 'completed', outcome: 'profiled', failure_code: null, ...p,
});

describe('initialValidation', () => {
  it('no jobs: not done', () => {
    expect(initialValidation([])).toEqual({ done: false, rejected: null });
  });
  it('accepted file', () => {
    expect(initialValidation([job({})])).toEqual({ done: true, rejected: null });
  });
  it('rejected by invalid column name shows the reason', () => {
    const r = initialValidation([job({ outcome: 'failed', failure_code: 'schema.column_name_invalid' })]);
    expect(r.done).toBe(true);
    expect(r.rejected?.code).toBe('schema.column_name_invalid');
    expect(r.rejected?.reason).toMatch(/недопустимое имя колонки/);
  });
  it('worker error is not an initial validation', () => {
    expect(initialValidation([job({ status: 'error', outcome: null })]).done).toBe(false);
  });
  it('unknown code keeps the code in text', () => {
    expect(describeValidationFailure('x.y')).toContain('x.y');
  });
});
