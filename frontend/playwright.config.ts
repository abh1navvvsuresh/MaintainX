import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a running stack (backend on :8000, frontend on :3000).
 * Start both first, then: E2E_PASSWORD=<DEMO_USER_PASSWORD> npm run test:e2e
 *
 * Uses the locally installed Microsoft Edge by default (no browser download);
 * set E2E_CHANNEL=chromium after `npx playwright install chromium` to use the bundled one.
 */
const channel = process.env.E2E_CHANNEL ?? "msedge";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    ...(channel === "chromium" ? {} : { channel }),
  },
});
