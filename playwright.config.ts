import { defineConfig, devices } from '@playwright/test'

const productionPreview = process.env.E2E_SERVER_MODE === 'preview'
const defaultBaseURL = productionPreview ? 'http://127.0.0.1:4173' : 'http://127.0.0.1:6001'
const externalServer = Boolean(process.env.E2E_BASE_URL)

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? 'line' : 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? defaultBaseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
  },
  webServer: externalServer
    ? undefined
    : {
        command: productionPreview ? 'npm run preview -- --host 127.0.0.1 --port 4173' : 'npm run dev -- --host 127.0.0.1',
        url: productionPreview ? 'http://127.0.0.1:4173' : 'http://127.0.0.1:6001',
        reuseExistingServer: !process.env.CI,
        timeout: 120_000,
      },
})
