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
  await page.setViewportSize({ width: 375, height: 730 });
  await page.reload();
  await expect(page.locator(".kd-row").filter({ hasText: "Wartezeit" })).toHaveText(/\b9 s$/);
  await page.getByRole("link", { name: "Einstellungen" }).click();
  await expect(field).toHaveValue("9");
  await page.getByRole("button", { name: "Wartezeit zurücksetzen" }).click();
  await expect(field).toHaveValue("5");
  await page.getByRole("button", { name: "Verwerfen" }).click();
  await expect(field).toHaveValue("9");
  expect(revision).toBe(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

for (const failure of ["inkompatibel", "Importfehler", "Renderfehler"]) {
  test(`Modulverwaltung bleibt erreichbar – ${failure}`, async ({ page }) => {
    const manifest = JSON.parse(readFileSync("../examples/plugin-timer-probe/manifest.json", "utf8"));
    if (failure === "inkompatibel") manifest.view.design_system_version = "99.0.0";
    const plugin = { ...manifest, settings: false, state: "setup", actions: {}, faults: 0 };
    let imports = 0;
    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      expect(request.method()).toBe("GET");
      if (request.url().endsWith("/plugins")) return route.fulfill({ json: [plugin] });
      if (request.url().includes("/view.mjs?")) {
        imports++;
        if (failure === "Importfehler") return route.fulfill({ status: 404 });
        return route.fulfill({
          contentType: "text/javascript",
          body: 'export default function Probe(){throw new Error("fixture")}',
        });
      }
      return route.fulfill({
        json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
      });
    });
    await page.goto("./#module/timer_probe");
    await expect(
      page.getByText(
        failure === "inkompatibel"
          ? /Diese Ansicht benötigt UI Kit 99\.0\.0/
          : /Die Modulansicht konnte nicht geladen werden/,
      ),
    ).toBeVisible();
    expect(imports).toBe(failure === "inkompatibel" ? 0 : 1);
    await page.getByRole("link", { name: "Verwaltung" }).press("Enter");
    await expect(page.getByRole("heading", { name: "Plugin-Status" })).toBeVisible();
    await expect(page.getByRole("switch", { name: /Plugin aktivieren/ })).not.toBeChecked();
  });
}

test("Eigene Navigation ohne zweites Formular", async ({ page }) => {
  const manifest = JSON.parse(readFileSync("../examples/plugin-timer-probe/manifest.json", "utf8"));
  manifest.view.standalone = true;
  await page.route("**/api/v1/**", async (route) => {
    const url = route.request().url();
    if (url.endsWith("/status"))
      return route.fulfill({
        json: {
          database: true, catalog: [], changed_actions: [], removed_actions: [],
          prisma_targets: { reason: "target_token_missing", resolved: 0, waiting: 1 },
        },
      });
    if (url.endsWith("/plugins"))
      return route.fulfill({
        json: [{ ...manifest, settings: true, state: "active", actions: {}, faults: 0 }],
      });
    if (url.includes("view.mjs?"))
      return route.fulfill({
        contentType: "text/javascript",
        body: 'import {createElement as h} from "react";export default function Probe({Navigation,host}){return h(Navigation,{},h("nav",{"data-target":host.targetState},"Meine Seiten"))}',
      });
    if (url.endsWith("/settings"))
      return route.fulfill({ json: { revision: 1, configuration: {}, schema_version: 1 } });
    return route.fulfill({
      json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
    });
  });
  await page.goto("./#module/timer_probe");
  await expect(page.locator("#module-navigation nav")).toHaveAttribute("data-target", "target_token_missing");
  await expect(page.locator("#module-navigation nav")).toHaveText("Meine Seiten");
  await expect(page.getByRole("link", { name: "Einstellungen", exact: true })).toHaveCount(0);
  await page.goto("./#plugins");
  await page.getByRole("link", { name: "Verwaltung", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Plugin-Status" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Verknüpfungen" })).toBeVisible();
});
