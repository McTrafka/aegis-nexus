#!/usr/bin/env node
// Проверяет, что в production-сборке нет мок-данных и тестового кода.
// Маркеры берутся из e2e/mockApi.ts автоматически: UUID фикстур, имена пользователей и файлов,
// плюс имена тестовых модулей. Запуск: node scripts/check-dist-no-mocks.mjs [dist]

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const dist = process.argv[2] ?? join(root, 'dist');
const mock = readFileSync(join(root, 'e2e/mockApi.ts'), 'utf8');

const markers = new Set(['mockApi', 'page.route', 'openapiValidator', '@playwright/test', 'vitest']);
// UUID фикстур (полные и префиксы, из которых строятся id через padStart)
for (const m of mock.matchAll(/'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{10,12})/g)) markers.add(m[1]);
// имена пользователей фикстур
for (const m of mock.matchAll(/username: '([^']+)'/g)) markers.add(m[1]);
// имена файлов фикстур (например customers.csv)
for (const m of mock.matchAll(/original_filename: '([^']+)'/g)) markers.add(m[1]);

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) yield* files(p);
    else if (/\.(js|mjs|html|css|json|map)$/.test(name)) yield p;
  }
}

let bad = 0;
let scanned = 0;
for (const f of files(dist)) {
  scanned++;
  const text = readFileSync(f, 'utf8');
  for (const m of markers) {
    if (text.includes(m)) {
      bad++;
      console.error(`::error file=${relative(root, f)}::мок-маркер «${m}» в production-сборке`);
    }
  }
}
if (scanned === 0) {
  console.error(`::error::в ${dist} нет файлов сборки — сначала npm run build`);
  process.exit(1);
}
if (bad) process.exit(1);
console.log(`dist чист: ${scanned} файлов, ${markers.size} маркеров мок-данных не найдено`);
