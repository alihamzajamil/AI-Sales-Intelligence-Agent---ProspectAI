import { defineConfig, devices } from '@playwright/test'

/**
 * End-to-end tests run against the full Docker Compose stack (nginx + API + worker +
 * Postgres + Redis) with seeded demo data. Start it with `scripts/e2e.sh`, which sets
 * E2E_BASE_URL and E2E_PASSWORD.
 */
export default defineConfig({
  testDir: './e2e',
  // The tests share one seeded database and some of them change it.
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8180',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
      testIgnore: /screenshots\.spec\.ts/,
    },
    // README screenshots. Only defined when asked for, since it creates a proposal:
    //   E2E_SCREENSHOTS=1 scripts/e2e.sh --project=screenshots
    ...(process.env.E2E_SCREENSHOTS
      ? [
          {
            name: 'screenshots',
            use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
            testMatch: /screenshots\.spec\.ts/,
          },
        ]
      : []),
  ],
})
