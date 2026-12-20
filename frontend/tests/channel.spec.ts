import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("Kanalansicht behält den Entwurf bei Konflikt und sendet eine Bedienung", async ({ page }) => {
  const view = readFileSync("../examples/plugin-channel-probe/ui/view.mjs", "utf8");
  const manifest = JSON.parse(readFileSync("../examples/plugin-channel-probe/manifest.json", "utf8"));
  let revision = 0;
  let levels = [80, 160];
  let submissions = 0;
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = req.url();
    if (url.endsWith("/plugins"))
      return route.fulfill({
        json: [{ ...manifest, settings: true, state: "active", actions: {}, faults: 0 }],
      });
    if (url.includes("view.mjs?")) return route.fulfill({ contentType: "text/javascript", body: view });
    if (url.endsWith("/decision"))
      return route.fulfill({
        json: { epoch: "e", lastDecision: { reasons: [{ message: "Beleg vorhanden" }] }, execution: {} },
      });
    if (url.endsWith("/events")) {
      expect(req.headers()["x-kaleido-request"]).toBe("1");
      expect(req.postDataJSON()).toMatchObject({
        kind: "toggle",
        epoch: "e",
        version: "0.1.0",
        revision: 0,
      });
      submissions++;
      return route.fulfill({ status: 202, json: { status: "pending" } });
    }
    if (url.endsWith("/settings")) {
      if (req.method() === "PUT") {
        if (req.postDataJSON().revision !== revision) return route.fulfill({ status: 409 });
        levels = req.postDataJSON().configuration.levels;
        revision++;
      }
      return route.fulfill({
        json: {
          plugin: manifest.id,
          configuration: { resources: [], levels },
          schema: manifest.config_schema,
          revision,
          schema_version: 1,
        },
      });
    }
    return route.fulfill({
      json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
    });
  });
  await page.goto("./#module/channel_probe");
  await expect(page.getByText("Beleg vorhanden")).toBeVisible();
  await page.getByRole("button", { name: "Test umschalten" }).click();
  await expect(page.getByText("Bedienung angenommen.")).toBeVisible();
  expect(submissions).toBe(1);
  const input = page.getByRole("spinbutton", { name: "Testwert 1" });
  await input.fill("55");
  revision = 1;
  levels = [99, 160];
  await page.getByRole("button", { name: "Testwerte speichern" }).click();
  await expect(page.getByText(/Prüfe deinen Entwurf/)).toBeVisible();
  await expect(input).toHaveValue("55");
  await page.getByRole("button", { name: "Entwurf verwerfen" }).click();
  await expect(input).toHaveValue("99");
  await input.fill("42");
  await page.getByRole("button", { name: "Testwerte speichern" }).click();
  await expect(page.getByText("Testwerte gespeichert.")).toBeVisible();
  expect(levels).toEqual([42, 160]);
});
