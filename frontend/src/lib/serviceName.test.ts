import { describe, expect, it } from 'vitest';
import { serviceDisplayName } from '../components/ResultView';
import { statusText } from '../components/ui';

const ID = '3f2a9c1e-1111-4222-8333-444455556666';

describe('serviceDisplayName', () => {
  it('prefers the model catalogue name', () => {
    expect(serviceDisplayName({ id: ID, name: ID }, new Map([[ID, 'Платежи']]))).toBe('Платежи');
  });
  it('uses a readable name from the result', () => {
    expect(serviceDisplayName({ id: ID, name: 'Payments' })).toBe('Payments');
  });
  it('never shows a bare UUID', () => {
    expect(serviceDisplayName({ id: ID, name: ID })).toBe('Бизнес-сервис');
  });
});

describe('statusText', () => {
  it('localizes known codes and keeps unknown ones', () => {
    expect(statusText('cancel_requested')).toBe('отменяется');
    expect(statusText('failed')).toBe('ошибка');
    expect(statusText('completed')).toBe('завершён');
    expect(statusText('weird')).toBe('weird');
  });
});
