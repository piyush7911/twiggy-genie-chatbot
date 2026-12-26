import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 35000,
  use: {
    baseURL: "http://localhost:8147",
    channel: process.env.CI ? "chromium" : "chrome",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: "cd .. && .venv/bin/python -m scripts.web_test",
    url: "http://127.0.0.1:8147/readyz",
    timeout: 40000,
  },
  outputDir: "../.local/browser-tests",
});
