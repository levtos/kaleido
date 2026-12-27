import { expect, type Page, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const picture = readFileSync(resolve(import.meta.dirname, "../../kaleido/icon.png"));
const plugin = { state: "active", actions: {}, faults: 0 };
const plugins = [
  { ...plugin, id: "mit_symbol", version: "0.1.0", icon: true },
  { ...plugin, id: "kaputt", version: "0.1.0", icon: true },
  { ...plugin, id: "ohne_symbol", version: "0.1.0", icon: false },
];

async function host(page: Page) {
  const asked: string[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith("/plugins")) return route.fulfill({ json: plugins });
    if (url.pathname.endsWith("/icon.png")) {
      asked.push(`${url.pathname.split("/").at(-2)}?${url.searchParams}`);
      return url.pathname.includes("kaputt")
        ? route.fulfill({ status: 404 })
        : route.fulfill({ contentType: "image/png", body: picture });
    }
    return route.fulfill({
      json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
    });
  });
  return asked;
}

// The name of a link stays its label; the picture beside it is decoration.
async function check(page: Page) {
  const nav = page.getByRole("navigation", { name: "Module" });
  const image = (name: string) => nav.getByRole("link", { name }).locator("img");
  const neutral = (name: string) => nav.getByRole("link", { name }).locator("svg");
  await expect(image("Mit symbol")).toHaveJSProperty("naturalWidth", 128);
  await expect(neutral("Kaputt")).toBeVisible();
  await expect(image("Kaputt")).toHaveCount(0);
  await expect(neutral("Ohne symbol")).toBeVisible();
  await expect(image("Ohne symbol")).toHaveCount(0);
}

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

test("Plugin-Symbol und Kaleido-Logo in Leiste und Tab", async ({ page }) => {
  const asked = await host(page);
  const shots = process.env.KALEIDO_SHOTS;
  for (const width of [360, 768, 1280]) {
    await page.setViewportSize({ width, height: 700 });
    await page.goto("./#plugins");
    const mobile = page.getByRole("button", { name: "Module öffnen" });
    if (await mobile.isVisible()) await mobile.click();
    await check(page);
    await expect(page.locator(".brand img:visible")).toHaveJSProperty("naturalWidth", 128);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    if (shots)
      for (const scheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: scheme });
        await page.screenshot({ path: `${shots}/bar-${width}-${scheme}.png` });
      }
    await page.reload();
  }
  expect(asked).toContain("mit_symbol?version=0.1.0");
  expect(asked.filter((item) => item.startsWith("ohne_symbol"))).toEqual([]);

  const collapse = page.getByRole("button", { name: "Seitenleiste einklappen" });
  await collapse.click();
  await check(page);
  if (shots) await page.screenshot({ path: `${shots}/bar-compact.png` });

  const tab = await page.locator('link[rel="icon"]').evaluate((link: HTMLLinkElement) => link.href);
  const response = await page.request.get(tab);
  expect(response.headers()["content-type"]).toBe("image/png");
});
