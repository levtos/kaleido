import { expect, test, type Page } from "@playwright/test";

// Prisma stands in a frame of the same origin (#38). The page inside is a small stand-in
// that navigates like Prisma's router does; all data is invented.
const prefix = "/api/hassio_ingress/test/";
const prismaPath = "/api/hassio_ingress/prismatest/";
const stand = `<!doctype html><html lang="de"><title>Prisma</title><h1></h1>
<label>Entwurf <input></label> <button id="open">Raum öffnen</button>
<button id="dark">Dunkel wählen</button>
<script>
const show = () => document.querySelector("h1").textContent = "Seite " + (location.hash || "#/");
addEventListener("popstate", show); addEventListener("hashchange", show);
document.querySelector("#open").onclick = () => { history.pushState(null, "", "#/contracts/view/room"); show(); };
document.querySelector("#dark").onclick = () => localStorage.setItem("prisma.appearance.v1", JSON.stringify({ palette: "graphit", mode: "dark" }));
addEventListener("beforeunload", event => {
  if (document.querySelector("input").value) event.preventDefault();
});
show();
</script></html>`;

async function setup(page: Page, ui: Record<string, unknown> = { state: "ok", path: prismaPath }) {
  const answers = {
    ui,
    status: {
      version: "test",
      database: true,
      home_assistant: true,
      prisma: true,
      prisma_configured: true,
      prisma_reason: "snapshot_confirmed",
      configuration_reason: null,
      configuration_error: false,
      sending: false,
      catalog: [],
      changed_actions: [],
      removed_actions: [],
    } as Record<string, unknown>,
  };
  await page.route(`**${prefix}`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      body: (await response.text()).replace("<head>", `<head><base href="${prefix}">`),
    });
  });
  await page.route(`**${prismaPath}`, (route) =>
    route.fulfill({ contentType: "text/html", body: stand }),
  );
  await page.route("**/api/v1/**", (route) => {
    const name = new URL(route.request().url()).pathname.split("api/v1/")[1];
    if (name === "status") return route.fulfill({ json: answers.status });
    if (name === "prisma-ui") return route.fulfill({ json: answers.ui });
    if (name === "plugins") return route.fulfill({ json: [] });
    return route.fulfill({ status: 503 });
  });
  return answers;
}
const frame = (page: Page) => page.frameLocator('iframe[title="Prisma"]');
const title = (page: Page) => frame(page).locator("h1");
const bar = (page: Page) => page.getByRole("navigation", { name: "Module" });
const back = (page: Page) => page.evaluate(() => history.back());

test("echtes Prisma in der Fläche, eine Leiste, Zurück, Neuladen und direkte Links", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await setup(page);
  await page.goto("./");
  await bar(page).getByRole("link", { name: "Prisma" }).click();
  await expect(title(page)).toHaveText("Seite #/");
  await expect(page.locator("aside")).toHaveCount(1);
  await expect(page.locator(".kd-tabs")).toHaveCount(0);

  await frame(page).getByRole("button", { name: "Raum öffnen" }).click();
  await expect(page).toHaveURL(/#prisma\/contracts\/view\/room$/);
  await frame(page).getByLabel("Entwurf").fill("noch nicht gespeichert");

  // Another module and back: what was typed is still there.
  await bar(page).getByRole("link", { name: "Kaleido" }).click();
  await expect(page.locator('iframe[title="Prisma"]')).toBeHidden();
  await bar(page).getByRole("link", { name: "Prisma" }).click();
  await expect(frame(page).getByLabel("Entwurf")).toHaveValue("noch nicht gespeichert");
  await expect(page).toHaveURL(/#prisma\/contracts\/view\/room$/);

  await frame(page).getByLabel("Entwurf").clear();
  await page.reload();
  await expect(title(page)).toHaveText("Seite #/contracts/view/room");

  await page.goto("./#prisma/day-phase");
  await expect(title(page)).toHaveText("Seite #/day-phase");
  await back(page);
  await expect(page).toHaveURL(/#prisma\/contracts\/view\/room$/);
  await expect(title(page)).toHaveText("Seite #/contracts/view/room");
});

test("Prisma entlädt die saubere Seite und behält einen ungesicherten Entwurf", async ({ page }) => {
  await page.clock.install();
  await setup(page);
  await page.goto("./#prisma/contracts/view/room");
  await expect(title(page)).toHaveText("Seite #/contracts/view/room");
  const draft = frame(page).getByLabel("Entwurf");
  const kaleido = bar(page).getByRole("link", { name: "Kaleido" });
  const prisma = bar(page).getByRole("link", { name: "Prisma" });

  await draft.fill("ungesichert");
  await kaleido.click();
  await expect(page.locator('iframe[title="Prisma"]')).toBeHidden();
  await page.clock.fastForward(2500);
  await expect(page.locator('iframe[title="Prisma"]')).toHaveCount(1);
  await prisma.click();
  await expect(draft).toHaveValue("ungesichert");

  await draft.clear();
  await kaleido.click();
  await expect(page.locator('iframe[title="Prisma"]')).toBeHidden();
  await page.clock.fastForward(2500);
  await expect(page.locator('iframe[title="Prisma"]')).toHaveCount(0);
  await prisma.click();
  await expect(title(page)).toHaveText("Seite #/contracts/view/room");
  await expect(page).toHaveURL(/#prisma\/contracts\/view\/room$/);
});

test("eine Änderung der Darstellung in Prisma gilt sofort auch in Kaleido", async ({ page }) => {
  await setup(page);
  await page.goto("./#prisma");
  await frame(page).getByRole("button", { name: "Dunkel wählen" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "graphit");
});

for (const [state, text] of [
  ["update", /2\.0\.0b3 oder neuer/],
  ["unknown", /nennt seine Adresse noch nicht/],
  ["unavailable", /Prisma ist nicht erreichbar/],
  ["denied", /lehnt den Lese-Schlüssel ab/],
  ["installation", /ein anderes Prisma/],
] as const) {
  test(`ohne Adresse nennt die Fläche den Grund · ${state}`, async ({ page }) => {
    await setup(page, { state });
    await page.goto("./#prisma");
    await expect(page.getByText(text)).toBeVisible();
    await expect(page.locator("iframe")).toHaveCount(0);
    await bar(page).getByRole("link", { name: "Kaleido" }).click();
    await page.getByRole("link", { name: "Status", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Systemstatus");
  });
}

test("eine fremde Adresse wird nie eingebettet", async ({ page }) => {
  await setup(page, { state: "ok", path: "https://elsewhere.invalid/" });
  await page.goto("./#prisma");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Prisma");
  await expect(page.locator("iframe")).toHaveCount(0);
});

test("am Handy genau ein Menüknopf, der von Kaleido", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await setup(page);
  await page.goto("./#prisma");
  await expect(title(page)).toBeVisible();
  await expect(page.getByRole("button", { name: "Module öffnen" })).toHaveCount(1);
  await expect(page.locator(".kd-tabs")).toHaveCount(0);
  await page.getByRole("button", { name: "Module öffnen" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Kaleido" }).click();
  await page.getByRole("link", { name: "Status", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Systemstatus");
});

test("die bisherige Kaleido-Auswahl wird einmal übernommen", async ({ page }) => {
  await setup(page);
  await page.addInitScript(() => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem(
      "kaleido.appearance.v1",
      JSON.stringify({ mode: "dark", template: "graphite", light: {}, dark: {} }),
    );
  });
  await page.goto("./#appearance");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "graphit");
  await expect(page.locator("html")).toHaveAttribute("data-mode", "dark");
  const stored = () =>
    page.evaluate(() => [
      localStorage.getItem("prisma.appearance.v1"),
      localStorage.getItem("kaleido.appearance.v1"),
    ]);
  expect(await stored()).toEqual(['{"palette":"graphit","mode":"dark"}', null]);
  await page.getByText("Poppy One", { exact: true }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-palette", "poppy");
});

test("Systemstatus hilft bei fehlgeschlagenem Plugin-Start", async ({ page }) => {
  const answers = await setup(page);
  answers.status.restore_failed = ["timer_probe"];
  await page.goto("./#status");
  const warning = page.getByText(/ist aus. Der Neustart ist fehlgeschlagen/);
  await expect(warning).toBeVisible();
  await warning.getByRole("link", { name: "Plugins" }).click();
  await expect(page).toHaveURL(/#plugins$/);
});
