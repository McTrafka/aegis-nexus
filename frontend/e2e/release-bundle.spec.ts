import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

// Маркеры JS-бандла, которые install_frontend_0_6_1.sh проверяет на сервере после установки,
// сверяются здесь с настоящей production-сборкой (vite preview): извлекается функция bundle_has
// и списки BUNDLE_MARKERS / HOTFIX_MARKERS / STALE_MARKERS из самого установщика, так что
// установщик не может разойтись со сборкой незаметно.

const INSTALLER = fileURLToPath(new URL('../../install_frontend_0_6_1.sh', import.meta.url));

const CHECK = `
set -euo pipefail
eval "$(grep -E '^(BUNDLE|HOTFIX|STALE)_MARKERS=' "$1")"
eval "$(sed -n '/^bundle_has() {/,/^}/p' "$1")"
BUNDLE="$(cat "$2")"
(( \${#HOTFIX_MARKERS[@]} >= 5 && \${#STALE_MARKERS[@]} >= 1 ))
for m in "\${BUNDLE_MARKERS[@]}"; do [[ "$BUNDLE" == *"$m"* ]] || { echo "missing ascii marker: $m"; exit 1; }; done
for m in "\${HOTFIX_MARKERS[@]}"; do bundle_has "$m" || { echo "missing 0.6.1 marker: $m"; exit 1; }; done
for m in "\${STALE_MARKERS[@]}"; do if bundle_has "$m"; then echo "stale marker present: $m"; exit 1; fi; done
echo "bundle markers OK"
`;

test('production-бандл содержит маркеры 0.6.1 установщика и не содержит «Обновите frontend»', async ({ request }) => {
  const index = await (await request.get('/')).text();
  expect(index).toContain('<div id="root"></div>');
  const assets = [...index.matchAll(/src="(\/assets\/[^"]+\.js)"/g)].map((m) => m[1]);
  expect(assets.length).toBeGreaterThan(0);
  let bundle = '';
  for (const a of assets) {
    const res = await request.get(a);
    expect(res.status()).toBe(200);
    bundle += await res.text();
  }
  const dir = mkdtempSync(join(tmpdir(), 'aegis-bundle-'));
  const file = join(dir, 'bundle.js');
  writeFileSync(file, bundle, 'utf8');
  const out = execFileSync('bash', ['-c', CHECK, 'check', INSTALLER, file], { encoding: 'utf8' });
  expect(out).toContain('bundle markers OK');
});
