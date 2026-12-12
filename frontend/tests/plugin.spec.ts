import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("Vorgebaute Ansicht und Einstellungen unter Ingress", async ({ page }) => {
  const view = readFileSync("../examples/plugin-timer-probe/ui/view.mjs", "utf8");
  const manifest = JSON.parse(readFileSync("../examples/plugin-timer-probe/manifest.json", "utf8"));
  const plugin = { ...manifest, settings: true, state: "setup", actions: {}, faults: 0 };
  let revision = 0;
  let configuration = { delay_seconds: 5 };
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    expect(new URL(req.url()).pathname).toMatch(/^\/api\/hassio_ingress\/test\/api\/v1\//);
    if (req.url().endsWith("/plugins")) return route.fulfill({ json: [plugin] });
    if (req.url().includes("view.mjs?version=0.1.0"))
      return route.fulfill({ contentType: "text/javascript", body: view });
    if (req.url().endsWith("/settings")) {
      if (req.method() === "PUT") {
        expect(req.headers()["x-kaleido-request"]).toBe("1");
        expect(req.postDataJSON().revision).toBe(revision);
        revision++;
        configuration = req.postDataJSON().configuration;
      }
      return route.fulfill({
        json: {
          plugin: plugin.id,
          configuration,
          revision,
          schema_version: 1,
          schema: manifest.config_schema,
        },
      });
    }
    return route.fulfill({
      json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
    });
  });
  await page.goto("./#module/timer_probe");
  await expect(page.locator(".kd-row").filter({ hasText: "Wartezeit" })).toHaveText(/\b5 s$/);
  await page.getByRole("link", { name: "Einstellungen" }).click();
  const field = page.getByRole("spinbutton", { name: "Wartezeit" });
  await field.fill("9");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect(page.getByText("Einstellungen gespeichert.")).toBeVisible();
  await page.getByRole("link", { name: "Zeitprüfung" }).click();
  await expect(page.locator(".kd-row").filter({ hasText: "Wartezeit" })).toHaveText(/\b9 s$/);
});
