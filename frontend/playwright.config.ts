// Browser tests: the real app (started by tests/e2e_serve.py in an empty data folder) driven by Chromium.
// Run from the frontend folder:  npm run test:e2e
// The first run needs the internet once, for the small listening model and the sample recordings.
import { defineConfig } from "@playwright/test";
import { mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { FAKE_PLATFORMS_PORT, PORT } from "./e2e/ports";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
// One data folder for the whole run, emptied at the start (workers inherit it through the environment).
if (!process.env.CLIPMAKER_E2E_DATA) {
  const data = join(tmpdir(), "clipmaker-e2e");
  rmSync(data, { recursive: true, force: true });
  mkdirSync(data, { recursive: true });
  process.env.CLIPMAKER_E2E_DATA = data;
}

export default defineConfig({
  testDir: "./e2e",
  timeout: 300_000,
  expect: { timeout: 15_000 },
  workers: 1,
  fullyParallel: false,
  // On the shared CI machines a test sometimes runs out of time under load (a different one each run, all passing
  // locally); one retry there tells those apart from real failures, which fail twice. Locally: no retries.
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "off",
    viewport: { width: 1280, height: 900 },
    // The editor's first-time tour would cover what the tests click; e2e/help.spec.ts starts without this.
    storageState: { cookies: [], origins: [{ origin: `http://127.0.0.1:${PORT}`, localStorage: [{ name: "clipmaker-tour-done", value: "1" }] }] },
  },
  webServer: {
    command: `uv run python -m tests.e2e_serve "${process.env.CLIPMAKER_E2E_DATA}"`,
    cwd: ROOT,
    url: `http://127.0.0.1:${PORT}/api/setup`,
    // Phone access binds this second loopback address in the tests (a real phone needs a home network address).
    env: { CLIPMAKER_PORT: String(PORT), HF_HUB_DISABLE_XET: "1", CLIPMAKER_PHONE_ADDRESS: "127.0.0.2", CLIPMAKER_FAKE_PLATFORMS_PORT: String(FAKE_PLATFORMS_PORT) },
    timeout: 600_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
