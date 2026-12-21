import { defineConfig, devices } from "@playwright/test";

const baseURL = "http://127.0.0.1:31579";

export default defineConfig({
  testDir: "./browser-tests",
  workers: 1,
  use: { baseURL, channel: process.env.PLAYWRIGHT_CHANNEL },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: "node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 31579",
    url: baseURL + "/login",
    reuseExistingServer: false,
    timeout: 90000,
  },
});
