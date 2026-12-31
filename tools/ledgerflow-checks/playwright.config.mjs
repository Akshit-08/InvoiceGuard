import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: ".",
  use: {
    baseURL: "http://localhost:5197",
    channel: process.env.LF_CHROME_CHANNEL || undefined,
  },
  webServer: {
    command: "npm run dev:ledgerflow --workspace frontend -- --port 5197",
    cwd: "../..",
    url: "http://localhost:5197",
    env: {
      VITE_SUPABASE_URL: "https://aaaaaaaaaaaaaaaaaaaa.supabase.co",
      VITE_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_demo_only",
    },
  },
  outputDir: "../../.venv/browser-results",
});
