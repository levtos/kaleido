import { spawn } from "node:child_process";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createInterface } from "node:readline";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const prefix = "/api/hassio_ingress/kaleido-browser/";
const settings = "api/v1/plugins/timer_probe/settings";

async function withHost(plugins: string[], run: (base: URL) => Promise<void>) {
  const child = spawn(
    "uv",
    ["run", "--locked", "--no-sync", "python", "tests/browser_host.py", ...plugins],
    { cwd: "..", stdio: ["pipe", "pipe", "inherit"] },
  );
  const closed = once(child, "close");
  const lines = createInterface({ input: child.stdout });
  try {
    const base = await Promise.race([
      once(lines, "line").then(([line]) => new URL(line)),
      closed.then(([code]) => {
        throw Error(`Browser host exited before startup (${code})`);
      }),
    ]);
    await run(base);
  } finally {
    lines.close();
    child.stdin.end();
    const [code] = await closed;
    expect(code).toBe(0);
  }
}

async function expectPlugins(request: APIRequestContext, base: URL, ids: string[]) {
  // A successful journal request proves that host startup has installed the runtime.
  await expect
    .poll(async () => (await request.get(new URL("api/v1/journal", base).href)).status())
    .toBe(200);
  const plugins = await (await request.get(new URL("api/v1/plugins", base).href)).json();
  expect(plugins.map((plugin: { id: string }) => plugin.id).sort()).toEqual(ids);
  for (const plugin of plugins) expect(plugin.state).toBe("setup");
  expect(await (await request.get(new URL("api/v1/status", base).href)).json()).toMatchObject({
    database: true,
    sending: false,
  });
  expect(await (await request.get(new URL("api/v1/authority", base).href)).json()).toEqual([]);
}

function expectDelay(page: Page, seconds: number) {
  return expect(page.locator(".kd-row").filter({ hasText: "Wartezeit" })).toHaveText(
    new RegExp(`\\b${seconds} s$`),
  );
}

test.use({
  extraHTTPHeaders: { "X-Ingress-Path": prefix },
  viewport: { width: 375, height: 730 },
});

test("Timer im Ingress mit echtem Host und PostgreSQL", async ({ page, request }) => {
  await withHost([], async (base) => {
    await expectPlugins(request, base, []);
  });

  await withHost(["timer_probe", "synthetic"], async (base) => {
    await expectPlugins(request, base, ["synthetic", "timer_probe"]);
    const module = page.waitForResponse(
      (response) =>
        response.url() === new URL("api/v1/plugins/timer_probe/view.mjs?version=0.1.0", base).href,
    );
    await page.goto(new URL("#module/timer_probe", base).href);
    expect((await module).ok()).toBe(true);
    await expectDelay(page, 5);
    expect(await page.evaluate(() => document.baseURI)).toBe(base.href);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

    await page.getByRole("link", { name: "Einstellungen" }).click();
    const field = page.getByRole("spinbutton", { name: "Wartezeit" });
    const save = page.getByRole("button", { name: "Speichern" });
    const saved = page.getByText("Einstellungen gespeichert.");
    await expect(field).toHaveValue("5");

    const editor = await page.context().newPage();
    try {
      await editor.goto(new URL("#module/timer_probe/settings", base).href);
      const competing = editor.getByRole("spinbutton", { name: "Wartezeit" });
      await expect(competing).toHaveValue("5");
      await competing.fill("11");
      await field.fill("9");
      await save.click();
      await expect(saved).toBeVisible();

      const conflict = editor.waitForResponse(
        (response) =>
          response.url() === new URL(settings, base).href && response.request().method() === "PUT",
      );
      await editor.getByRole("button", { name: "Speichern" }).click();
      expect((await conflict).status()).toBe(409);
      await editor.getByRole("button", { name: "Aktuellen Stand laden" }).click();
      await expect(competing).toHaveValue("9");
    } finally {
      await editor.close();
    }

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Exportieren" }).click();
    const exported = await download;
    expect(exported.suggestedFilename()).toBe("timer_probe-v1.json");
    const exportPath = await exported.path();
    expect(JSON.parse(await readFile(exportPath, "utf8"))).toEqual({
      plugin: "timer_probe",
      schema_version: 1,
      configuration: { delay_seconds: 9 },
    });

    await page.getByRole("button", { name: "Alle zurücksetzen" }).click();
    await expect(field).toHaveValue("5");
    await save.click();
    await expect(saved).toBeVisible();
    await expect(page.getByText("Stand 2", { exact: true })).toBeVisible();

    const file = page.getByLabel("Einstellungsdatei");
    await file.setInputFiles({
      name: "timer_probe-v2.json",
      mimeType: "application/json",
      buffer: Buffer.from(
        JSON.stringify({
          plugin: "timer_probe",
          schema_version: 2,
          configuration: { delay_seconds: 99 },
        }),
      ),
    });
    await expect(page.getByText(/Die Datei passt nicht zu diesem Plugin/)).toBeVisible();
    await expect(field).toHaveValue("5");
    await expect(save).toBeDisabled();
    await file.setInputFiles(exportPath);
    await expect(page.getByText(/Import zur Prüfung geladen/)).toBeVisible();
    await expect(field).toHaveValue("9");
    const beforeImport = await (await request.get(new URL(settings, base).href)).json();
    expect(beforeImport.configuration).toEqual({ delay_seconds: 5 });
    await save.click();
    await expect(saved).toBeVisible();
    await expect(page.getByText("Stand 3", { exact: true })).toBeVisible();
  });

  // Starting a new host without the other reference leaves the timer configuration intact.
  await withHost(["timer_probe"], async (base) => {
    await expectPlugins(request, base, ["timer_probe"]);
    await page.goto(new URL("#module/timer_probe", base).href);
    await expectDelay(page, 9);
    await page.getByRole("link", { name: "Einstellungen" }).click();
    await expect(page.getByRole("spinbutton", { name: "Wartezeit" })).toHaveValue("9");
    await expect(page.getByText("Stand 3", { exact: true })).toBeVisible();
  });
});

test("Ein Renderfehler lässt Host, Einstellungen und Verwaltung erreichbar", async ({
  page,
  request,
}) => {
  await withHost(["timer_probe"], async (base) => {
    await expectPlugins(request, base, ["timer_probe"]);
    await page.route("**/timer_probe/view.mjs?*", async (route) => {
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      await route.fulfill({
        response,
        body: 'export default function Probe(){throw new Error("fixture")}',
      });
    });
    await page.goto(new URL("#module/timer_probe", base).href);
    await expect(page.getByText(/Die Modulansicht konnte nicht geladen werden/)).toBeVisible();
    await page.getByRole("link", { name: "Verwaltung" }).press("Enter");
    await expect(page.getByRole("heading", { name: "Plugin-Status" })).toBeVisible();
    await expectPlugins(request, base, ["timer_probe"]);
    expect((await request.get(new URL(settings, base).href)).ok()).toBe(true);
  });
});

test("Prisma-Ausfall lässt Plugin-Ansicht und Einstellungen erreichbar", async ({ page, request }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await withHost(["timer_probe"], async (base) => {
    await expectPlugins(request, base, ["timer_probe"]);
    await page.goto(new URL("#module/timer_probe", base).href);
    await expect(page.getByRole("link", { name: "Einstellungen" })).toBeVisible();
    await page.getByRole("link", { name: "Prisma", exact: true }).click();
    await expect(page.getByText(/Prisma ist nicht erreichbar/)).toBeVisible();
    await page.getByRole("link", { name: "Timer Probe", exact: true }).click();
    await page.getByRole("link", { name: "Einstellungen" }).click();
    await expect(page.getByRole("spinbutton", { name: "Wartezeit" })).toBeVisible();
    await page.getByRole("link", { name: "Verwaltung" }).click();
    await expect(page.getByRole("heading", { name: "Plugin-Status" })).toBeVisible();
    await expectPlugins(request, base, ["timer_probe"]);
  });
});
