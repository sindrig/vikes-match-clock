import { defineConfig, devices } from "@playwright/test";

import {
  initializeExecutionToken,
  requireEmulatorSelection,
} from "./e2e/fixtures/local-fixture";

requireEmulatorSelection();
initializeExecutionToken();

const port = process.env.PORT ? parseInt(process.env.PORT, 10) : 3000;
const baseURL = `http://localhost:${port}`;
const artifactDir = process.env.PLAYWRIGHT_ARTIFACT_DIR;
const reportDir = artifactDir || "test-results";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  // Bespoke suites and global rules overlays still require one browser worker.
  workers: 1,
  outputDir: artifactDir ? `${artifactDir}/captures` : "test-results",
  // Keep retry attempts and final outcomes in machine-readable reports.
  reporter: [
    ["list"],
    [
      "html",
      {
        open: "never",
        outputFolder: artifactDir ? `${artifactDir}/html` : "playwright-report",
      },
    ],
    ["json", { outputFile: `${reportDir}/results.json` }],
    ["junit", { outputFile: `${reportDir}/junit.xml` }],
  ],
  use: {
    baseURL,
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "emulators",
      testMatch: /emulator\.setup\.ts$/,
      retries: 0,
    },
    {
      name: "chromium",
      dependencies: ["emulators"],
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  // In CI, Vite is started separately before running tests
  // Locally, Playwright starts Vite via webServer config
  webServer: process.env.CI
    ? undefined
    : {
        command: "pnpm start",
        url: baseURL,
        reuseExistingServer: false,
        timeout: 120 * 1000,
        stdout: "pipe",
        stderr: "pipe",
        env: {
          ...process.env,
          PORT: String(port),
          VITE_USE_EMULATOR: process.env.VITE_USE_EMULATOR || "",
        },
      },
});
