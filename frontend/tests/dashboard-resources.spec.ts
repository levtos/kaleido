import { expect, test } from "@playwright/test";

test("Systemressourcen erscheinen erst bei sichtbarer Kachel", async ({ page }) => {
  let measurements = 0;
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/api/v1/")[1];
    if (path === "plugins") return route.fulfill({ json: [] });
    if (path === "system-resources") {
      measurements += 1;
      return route.fulfill({ json: { cpu: 37, memory: 42, free: 8 * 2 ** 30, total: 32 * 2 ** 30 } });
    }
    if (path === "dashboards/home")
      return route.fulfill({
        json: {
          revision: 1,
          configuration: {
            version: 1,
            tiles: [{
              id: "resources",
              source: "system:resources",
              display: "status",
              desktop: { x: 0, y: 40, w: 6, h: 5 },
              mobile: { x: 0, y: 40, w: 4, h: 5 },
            }],
          },
        },
      });
    return route.fulfill({ json: {} });
  });
  await page.goto("./");
  const tile = page.getByRole("heading", { name: "Systemressourcen" });
  await expect(tile).toBeAttached();
  await expect(tile).not.toBeInViewport();
  expect(measurements).toBe(0);
  await tile.scrollIntoViewIfNeeded();
  await expect(page.getByRole("progressbar", { name: "Prozessor" })).toHaveAttribute("aria-valuenow", "37");
  await expect(page.getByText("Speicherplatz · 8 von 32 GiB frei")).toBeVisible();
});
