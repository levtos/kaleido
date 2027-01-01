import { expect, test } from "@playwright/test";

test("Modulverlauf lädt aus dem Modul und erst beim Sichtbarwerden", async ({ page }) => {
  const requested: string[] = [];
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/api/v1/")[1];
    if (path === "plugins")
      return route.fulfill({
        json: [
          {
            id: "fixture",
            version: "0.1.0",
            state: "active",
            actions: {},
            faults: 0,
            dashboard: {
              seen: { label: "Raumlicht", display: "timeline" },
              later: { label: "Weitere Änderungen", display: "status" },
            },
          },
        ],
      });
    if (path === "dashboards/home") {
      const tiles = ["seen", "later"].map((id, index) => {
        const area = { x: 0, y: index * 36, h: 5 };
        return {
          id,
          source: `plugin:fixture/element/${id}`,
          display: index ? "status" : "timeline",
          desktop: { ...area, w: 6 },
          mobile: { ...area, w: 4 },
        };
      });
      return route.fulfill({ json: { revision: 1, configuration: { version: 1, tiles } } });
    }
    if (path?.startsWith("plugins/fixture/dashboard/")) {
      const far = path.endsWith("/later");
      requested.push(path);
      return route.fulfill({
        json: {
          state: "active",
          reading: {
            headline: far ? "Neuer Stand" : "Raum ist hell",
            events: far
              ? []
              : [{ id: "changed", at: "2027-01-01T10:00:00Z", label: "Lampe eingeschaltet" }],
          },
        },
      });
    }
    return route.fulfill({ json: {} });
  });
  await page.goto("./");
  await expect(page.getByText("Lampe eingeschaltet")).toBeVisible();
  expect(requested).not.toContain("plugins/fixture/dashboard/later");
  await page.getByRole("heading", { name: "Weitere Änderungen" }).scrollIntoViewIfNeeded();
  await expect(page.getByText("Neuer Stand")).toBeVisible();
});
