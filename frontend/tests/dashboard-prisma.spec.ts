import { expect, test } from "@playwright/test";

test("Benannter Prisma-Vertrag zeigt tatsächlich verfügbare Änderungen", async ({ page }) => {
  let historyRequests = 0;
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.split("/api/v1/")[1];
    if (path === "plugins") return route.fulfill({ json: [] });
    if (path === "dashboards/home") return route.fulfill({ json: { revision: 0, configuration: null } });
    if (path === "dashboard-prisma") return route.fulfill({
      json: { items: [{ id: "prisma:fixture.dark", label: "Raum dunkel", display: "timeline" }] },
    });
    if (path === "dashboard-prisma/fixture.dark") {
      expect(url.searchParams.get("history")).toBe("1");
      historyRequests++;
      return route.fulfill({ json: {
        state: "active",
        reading: { headline: "Ja", events: [{ id: "one", at: "2027-01-01T10:00:00Z", label: "Nein" }] },
      } });
    }
    return route.fulfill({ json: {} });
  });
  await page.goto("./");
  await page.getByRole("button", { name: "Ansicht bearbeiten" }).click();
  await page.getByLabel("Datenquelle").selectOption({ label: "Raum dunkel" });
  await page.getByRole("button", { name: "Hinzufügen" }).click();
  await expect(page.getByRole("heading", { name: "Raum dunkel" })).toBeVisible();
  await expect(page.getByText("Nein", { exact: false })).toBeVisible();
  expect(historyRequests).toBeGreaterThanOrEqual(1);
});
