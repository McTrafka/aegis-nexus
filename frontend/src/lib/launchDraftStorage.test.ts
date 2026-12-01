import { describe, expect, it } from 'vitest';
import { clearLaunchDraft, loadLaunchDraft, saveLaunchDraft } from './launchDraftStorage';
import { emptyDraft } from './simulationLaunch';

function memory() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
}
const STEPS = ['model', 'scenario', 'confirm'];

describe('launch draft storage', () => {
  it('round-trips step and draft, then clears', () => {
    const s = memory();
    saveLaunchDraft({ step: 'scenario', draft: { ...emptyDraft(), modelId: 'm1' } }, s);
    expect(loadLaunchDraft(STEPS, s)).toEqual({ step: 'scenario', draft: { ...emptyDraft(), modelId: 'm1' } });
    clearLaunchDraft(s);
    expect(loadLaunchDraft(STEPS, s)).toBeNull();
  });
  it('rejects corrupt or unknown-step data', () => {
    const s = memory();
    s.setItem('aegis.launchDraft.v1', '{bad');
    expect(loadLaunchDraft(STEPS, s)).toBeNull();
    saveLaunchDraft({ step: 'zzz', draft: emptyDraft() }, s);
    expect(loadLaunchDraft(STEPS, s)).toBeNull();
  });
  it('does not throw when storage throws', () => {
    const bad = { getItem: () => { throw new Error('x'); }, setItem: () => { throw new Error('x'); }, removeItem: () => { throw new Error('x'); } };
    expect(() => saveLaunchDraft({ step: 'model', draft: emptyDraft() }, bad)).not.toThrow();
    expect(loadLaunchDraft(STEPS, bad)).toBeNull();
    expect(() => clearLaunchDraft(bad)).not.toThrow();
  });
});
