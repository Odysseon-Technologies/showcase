import { defineConfig } from '@playwright/test'

// Uses the Edge or Chrome that is already installed, so no browser is downloaded.
// The two files use different workspaces, so they can run side by side.
export default defineConfig({
  testDir: 'e2e',
  outputDir: '../../test-results',
  workers: 2,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: 'line',
  use: {
    baseURL: process.env.PRISM_URL,
    channel: process.env.PRISM_BROWSER ?? (process.platform === 'win32' ? 'msedge' : 'chrome'),
    viewport: { width: 1440, height: 900 },
    screenshot: 'only-on-failure',
  },
})
