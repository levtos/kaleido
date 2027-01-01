import { expect, test } from "@playwright/test";

test("Einstellungsverlauf stellt einen ausgewählten Stand wieder her", async ({ page }) => {
  let restored = false;
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split("/api/v1/")[1];
    if (path === "plugins") {
      return route.fulfill({
        json: [
          { id: "fixture", version: "0.1.0", settings: true, state: "active", actions: {}, faults: 0 },
        ],
      });
    }
    if (path === "plugins/fixture/settings/history") {
      return route.fulfill({
        json: { revision: restored ? 4 : 3, revisions: restored ? [3, 2, 1] : [2, 1] },
      });
    }
    if (path === "plugins/fixture/settings/restore") {
      expect(request.method()).toBe("POST");
      expect(request.headers()["x-kaleido-request"]).toBe("1");
      expect(request.postDataJSON()).toEqual({ revision: 3, restore_revision: 2 });
      restored = true;
      return route.fulfill({ json: { revision: 4 } });
    }
    return route.fulfill({ json: { database: true, sending: true } });
  });
  await page.goto("./#module/fixture/settings-history");
  await expect(page.getByRole("heading", { name: /Einstellungsverlauf/ })).toBeVisible();
  await page.getByLabel("Früherer Stand").selectOption("2");
  await page.getByRole("button", { name: "Wiederherstellen" }).click();
  await page.getByRole("button", { name: "Diesen Stand übernehmen" }).click();
  await expect(page.getByText("Einstellungen wiederhergestellt.")).toBeVisible();
  await expect(page.getByRole("option", { name: "Stand 3" })).toHaveCount(1);
});
