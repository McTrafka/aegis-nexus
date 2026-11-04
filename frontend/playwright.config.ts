import { defineConfig, devices } from '@playwright/test';

// Smoke-тест работает на production-сборке (`vite preview`). API подменяется
// через page.route внутри теста — в сборку mock-данные не попадают.
export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  fullyParallel: true,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:4173',
    viewport: { width: 1366, height: 860 },
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 860 } } }],
  webServer: {
    command: 'npm run build && npm run preview',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
    // Прокси на несуществующий backend: все /api перехватываются в тесте
    env: { VITE_DEV_API_TARGET: 'http://127.0.0.1:9' },
  },
});
