import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests run against an already running stack (normally `docker compose up`):
 * real frontend, real API, real PostgreSQL. Nothing is mocked and no external financial
 * data source is contacted.
 *
 * Two datasets, never mixed:
 * - default: a fresh, empty database (desktop and mobile projects);
 * - E2E_SEEDED=1: a database seeded with the SYNTHETIC SEC fixtures by
 *   backend/tests/e2e_seed.py (seeded project, e2e/seeded.spec.ts only).
 */
const seeded = process.env.E2E_SEEDED === "1";
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
  },
  projects: seeded
    ? [{ name: "seeded", use: { ...devices["Desktop Chrome"] }, testMatch: /seeded\.spec\.ts/ }]
    : [
        { name: "desktop", use: { ...devices["Desktop Chrome"] }, testIgnore: /(mobile|seeded)\.spec\.ts/ },
        { name: "mobile", use: { ...devices["Pixel 7"] }, testMatch: /mobile\.spec\.ts/ },
      ],
});
