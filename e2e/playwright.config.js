// @ts-check
import { defineConfig, devices } from '@playwright/test';

// Default: local dev server. Production/live only when E2E_BASE_URL is set explicitly.
const baseURL = (process.env.E2E_BASE_URL || 'http://localhost:5173').replace(/\/+$/, '');

export default defineConfig({
  testDir: '.',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: 'list',
  timeout: 600_000,
  use: {
    baseURL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
  },
});
