import { describe, expect, it } from 'vitest';
import { buildControlSet, buildParameterSet, buildScenario } from './editors';

const C1 = '22222222-2222-4222-8222-222222222201';
const C2 = '22222222-2222-4222-8222-222222222202';
const M = '11111111-1111-4111-8111-111111111111';

describe('buildScenario', () => {
  it('собирает тело по схеме', () => {
    const { body, errors } = buildScenario('Ransomware', '', M, [{ component_id: C1, initial_state: 'failed', start_step: '0', p: '0.4' }], [{ component_id: C1, delay: '1', time: '3' }], [
      { external_key: 'power', name: 'Power', start_step: '2', p: '', shock: '0.7', targets: [C1, C2] },
    ]);
    expect(errors).toEqual([]);
    expect(body).toEqual({
      name: 'Ransomware', description: null, model_id: M,
      seeds: [{ component_id: C1, initial_state: 'failed', start_step: 0, initial_failure_probability: 0.4 }],
      recoveries: [{ component_id: C1, recovery_start_delay_steps: 1, recovery_time_steps: 3 }],
      common_cause_events: [{ external_key: 'power', name: 'Power', start_step: 2, conditional_probability: null, shock_strength: 0.7, target_component_ids: [C1, C2] }],
    });
  });
  it('нужен отказ или common-cause', () => expect(buildScenario('x', '', M, [], [], []).errors[0]).toContain('хотя бы один'));
  it('дубликаты как в backend', () => {
    const seed = { component_id: C1, initial_state: 'failed' as const, start_step: '0', p: '' };
    expect(buildScenario('x', '', M, [seed, seed], [], []).errors.some((e) => e.includes('дубликат'))).toBe(true);
  });
  it('границы шага и вероятности', () => {
    const r = buildScenario('x', '', M, [{ component_id: C1, initial_state: 'failed', start_step: '101', p: '2' }], [], []);
    expect(r.errors.length).toBe(2);
  });
});

describe('buildParameterSet', () => {
  const base = { model_id: M, name: 'MC', mode: 'monte_carlo' as const, max_steps: '10', step: '60', iterations: '1000', parameters: '{"load_limit":0.8}' };
  it('monte_carlo', () => expect(buildParameterSet(base).body).toEqual({ model_id: M, name: 'MC', mode: 'monte_carlo', max_steps: 10, step_duration_minutes: 60, monte_carlo_iterations: 1000, parameters: { load_limit: 0.8 } }));
  it('deterministic — без итераций', () => expect(buildParameterSet({ ...base, mode: 'deterministic' }).body?.monte_carlo_iterations).toBeNull());
  it('итерации > 5000', () => expect(buildParameterSet({ ...base, iterations: '5001' }).errors[0]).toContain('1…5000'));
  it('parameters — только объект', () => expect(buildParameterSet({ ...base, parameters: '[1]' }).errors[0]).toContain('JSON-объект'));
});

describe('buildControlSet', () => {
  const PC = '13131313-1313-4313-8313-131313131313';
  it('собирает эффекты', () => {
    const { body } = buildControlSet(M, 'EDR', [{ control_id: PC, target_type: 'component', target_id: C1, parameter_name: 'failure_probability_multiplier', multiplier: '0.4' }]);
    expect(body).toEqual({ model_id: M, name: 'EDR', effects: [{ protective_control_id: PC, target_type: 'component', target_id: C1, parameter_name: 'failure_probability_multiplier', multiplier: 0.4 }] });
  });
  it('множитель 0…10 и цель обязательна', () => {
    const r = buildControlSet(M, 'EDR', [{ control_id: PC, target_type: 'redundancy_group', target_id: 'abc', parameter_name: 'recovery_time_multiplier', multiplier: '12' }]);
    expect(r.errors.length).toBe(2);
  });
});
