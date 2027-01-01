import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

export default defineConfig({
  ...base,
  testMatch: ["legacy-luma.compat.ts", "dashboard.spec.ts"],
  testIgnore: [],
  projects: (["chromium", "firefox", "webkit"] as const).flatMap((browserName) =>
    [360, 390, 1280, 1920].map((width) => ({
      name: `${browserName}-${width}`,
      use: {
        browserName,
        viewport: { width, height: width < 400 ? 780 : 1000 },
        hasTouch: width < 400,
      },
    })),
  ),
  webServer: Array.isArray(base.webServer) ? base.webServer.slice(0, 1) : base.webServer,
});
