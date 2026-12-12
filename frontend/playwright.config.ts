import { defineConfig } from "@playwright/test";

const prefix = "/api/hassio_ingress/test/";
export default defineConfig({
  testDir: "./tests",
  testIgnore: "plugin-host.spec.ts",
  use: {
    baseURL: `http://127.0.0.1:4173${prefix}`,
    locale: "de-DE",
    timezoneId: "Europe/Berlin",
    reducedMotion: "reduce",
  },
  webServer: [
    {
      command: `npm run preview -- --host 127.0.0.1 --port 4173 --strictPort --base ${prefix}`,
      url: `http://127.0.0.1:4173${prefix}`,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173 --strictPort",
      url: "http://127.0.0.1:5173",
    },
  ],
});
