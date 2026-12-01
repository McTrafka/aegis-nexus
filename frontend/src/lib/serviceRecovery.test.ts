import { describe, expect, it } from 'vitest';
import { normalizeResult } from './result';
import { formatDataLoss, formatMinutes, formatRecovery } from './format';

describe('service recovery fields', () => {
  it('maps minutes, null recovery and null data loss', () => {
    const r = normalizeResult({
      service_results: [
        { service_id: 'a', rto_target_minutes: 30, rpo_target_minutes: 1440, simulated_recovery_minutes: 90, simulated_data_loss_minutes: null, availability: 0.9, first_impact_step: 2 },
        { service_id: 'b', rto_target_minutes: 5, simulated_recovery_minutes: null, simulated_data_loss_minutes: 0, availability: 0.5 },
        { service_id: 'c', simulated_recovery_minutes: null, simulated_data_loss_minutes: null, availability: 1, impact: 0 },
      ],
    });
    const [a, b, c] = r.services;
    expect(formatMinutes(a.rto)).toBe('30 мин');
    expect(formatMinutes(a.rpo)).toBe('24 ч');
    expect(formatRecovery(a.recoveryMinutes, a.hadImpact)).toBe('1 ч 30 мин');
    expect(formatDataLoss(a.dataLossMinutes)).toBe('не рассчитывается');
    expect(a.firstImpactStep).toBe(2);
    expect(formatRecovery(b.recoveryMinutes, b.hadImpact)).toBe('не восстановлен к концу сценария');
    expect(formatDataLoss(b.dataLossMinutes)).toBe('0 мин');
    expect(formatRecovery(c.recoveryMinutes, c.hadImpact)).toBe('—');
  });

  it('formats minutes with one rule', () => {
    expect(formatMinutes(5)).toBe('5 мин');
    expect(formatMinutes(60)).toBe('1 ч');
    expect(formatMinutes(1440)).toBe('24 ч');
    expect(formatMinutes(null)).toBe('—');
  });
});
