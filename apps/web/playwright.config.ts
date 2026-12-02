import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests drive a real browser against the real web app AND real backend.
 * Start the backend first (see e2e/README.md); this config starts the web app.
 */
const port = Number(process.env.E2E_WEB_PORT ?? 3100);
const chrome = process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {};

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  // One retry on CI only; a first failure is still reported as flaky, with a trace.
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: chrome,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], launchOptions: chrome } },
    { name: "phone", use: { ...devices["Pixel 7"], launchOptions: chrome } },
  ],
  webServer: {
    command: `npx next start --port ${port}`,
    url: `http://127.0.0.1:${port}/login`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { API_ORIGIN: process.env.API_ORIGIN ?? "http://127.0.0.1:8801" },
  },
});
