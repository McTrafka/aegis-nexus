import { describe, expect, it } from 'vitest';
import { capabilityLabel } from './labels';

describe('подписи возможностей ML', () => {
  it('известные ключи получают русскую подпись, неизвестные остаются как есть', () => {
    expect(capabilityLabel('synthetic_only')).toBe('Только синтетические данные');
    expect(capabilityLabel('local_execution')).toBe('Локальный расчёт');
    expect(capabilityLabel('other_flag')).toBe('other_flag');
  });
});
