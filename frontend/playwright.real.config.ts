import { defineConfig, devices } from '@playwright/test';

// Browser E2E against a REAL backend (PostgreSQL 17 + uvicorn); nothing is mocked.
// The stack is started by scripts/run_e2e_real_stack.sh; see e2e-real/README.md.
// Required env: E2E_BASE_URL (frontend that proxies /api to the backend), AEGIS_E2E_WORK (password files).
export default defineConfig({
  testDir: './e2e-real',
  timeout: 120_000,
  workers: 1,
  fullyParallel: false,
  retries: 0,
  reporter: [['list'], ['json', { outputFile: 'test-results/real-e2e.json' }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:4173',
    viewport: { width: 1366, height: 860 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 860 } } }],
});
