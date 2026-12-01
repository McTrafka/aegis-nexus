import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Контрастность цветов текста по токенам global.css (WCAG 2.1: обычный текст ≥ 4.5:1).
// Проверяются пары «цвет текста — фон», которые встречаются в интерфейсе.

const css = readFileSync(new URL('./global.css', import.meta.url), 'utf-8');
const root = css.slice(css.indexOf(':root {'), css.indexOf('}', css.indexOf(':root {')));

function token(name: string): string {
  const m = root.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`));
  if (!m) throw new Error(`token --${name} not found`);
  return m[1];
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

describe('контрастность токенов', () => {
  const backgrounds = ['bg', 'bg-deep', 'surface', 'surface-2'];
  for (const text of ['text', 'text-2', 'muted', 'accent', 'steel', 'warn', 'coral']) {
    for (const bg of backgrounds) {
      it(`--${text} на --${bg} ≥ 4.5:1`, () => {
        expect(contrast(token(text), token(bg))).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
  it('текст основной кнопки на акцентном фоне ≥ 4.5:1', () => {
    expect(contrast(token('accent-ink'), token('accent'))).toBeGreaterThanOrEqual(4.5);
  });
});
