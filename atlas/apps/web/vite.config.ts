import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

/**
 * ATLAS web client build + test configuration.
 *
 * The dev server proxies every `/api` request to the FastAPI service so the
 * browser talks to a single origin (no CORS, no embedded credentials in the
 * client bundle).
 */
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: 4173,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    assetsInlineLimit: 0, // the security policy allows files from our server, not data: fonts
    target: 'es2022',
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
    restoreMocks: true,
  },
});
