import { defineConfig, devices } from '@playwright/test'

// Use the real running frontend and its media proxy. A Vite preview on a
// different port has no media backend. Codec availability depends on the build.
const channel = process.env.VIDEO_BROWSER_CHANNEL || 'chrome'

export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.ts',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  timeout: 60000,
  reporter: [['list'], ['html', { outputFolder: '../playwright-report', open: 'never' }]],
  outputDir: '../test-results/',
  use: {
    baseURL: process.env.VIDEO_PLAYER_URL || 'http://127.0.0.1:17828',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    actionTimeout: 15000,
    navigationTimeout: 20000,
  },
  projects: [
    {
      name: channel,
      use: {
        ...devices['Desktop Chrome'],
        channel: channel === 'bundled' ? undefined : channel,
        launchOptions: { args: ['--autoplay-policy=no-user-gesture-required'] },
      },
    },
  ],
})
