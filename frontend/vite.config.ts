import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// Frontend работает на том же origin, что и API.
// В dev-режиме запросы /api проксируются на backend (VITE_DEV_API_TARGET),
// поэтому cookie-сессия и aegis_csrf остаются same-origin.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const target = env.VITE_DEV_API_TARGET || 'http://localhost:8000';

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': { target, changeOrigin: false, secure: false },
      },
    },
    preview: {
      port: 4173,
      proxy: {
        '/api': { target, changeOrigin: false, secure: false },
      },
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
      // CSP: без inline-скриптов; Vite выносит всё в /assets/*.js
      modulePreload: { polyfill: false },
      chunkSizeWarningLimit: 900,
    },
    test: {
      environment: 'node',
      include: ['src/**/*.test.ts'],
    },
  };
});
