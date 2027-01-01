import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

for (const colorScheme of ["light", "dark"] as const) {
  test(`Luma beta.13 in der neuen Oberfläche · ${colorScheme}`, async ({ page }, info) => {
    const source = process.env.KALEIDO_COMPAT_LUMA ?? "../.compat/luma";
    const manifest = JSON.parse(readFileSync(join(source, "manifest.json"), "utf8"));
    expect(manifest.version).toBe("0.1.0-beta.13");
    const view = readFileSync(join(source, "ui/view.mjs"), "utf8");
    const external: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).hostname !== "127.0.0.1") external.push(request.url());
    });

    await page.emulateMedia({ colorScheme });
    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      expect(request.method()).toBe("GET");
      const path = new URL(request.url()).pathname.split("/api/v1/")[1];
      switch (path) {
        case "plugins":
          return route.fulfill({
            json: [{ ...manifest, state: "active", settings: true, faults: 0 }],
          });
        case "plugins/luma/view.mjs":
          return route.fulfill({ contentType: "text/javascript", body: view });
        case "plugins/luma/settings":
          return route.fulfill({
            json: {
              configuration: {},
              revision: 1,
              schema_version: 1,
              schema: manifest.config_schema,
            },
          });
        case "plugins/luma/decision":
          return route.fulfill({ json: { lastDecision: null } });
        case "plugins/luma/sequences":
          return route.fulfill({ json: [] });
        default:
          return route.fulfill({
            json: {
              database: true, home_assistant: true, prisma: true, sending: true,
              catalog: [], changed_actions: [], removed_actions: [],
              ready: true, devices: [], rows: [],
            },
          });
      }
    });

    await page.goto("./#module/luma");
    await expect(page.getByRole("heading", { name: "Übersicht", exact: true })).toBeVisible();
    const settings = page.getByRole("navigation", { name: "Luma" }).getByRole("button", {
      name: "Einstellungen",
    });
    if (info.project.use.hasTouch) await settings.tap();
    else await settings.press("Enter");
    await expect(page.getByRole("heading", { name: "Einstellungen", exact: true })).toBeVisible();
    const root = page.locator("html");
    await expect(root).toHaveAttribute("data-mantine-color-scheme", colorScheme);
    await expect(root).not.toHaveCSS("--foreground", "");
    expect(external).toEqual([]);
  });
}
