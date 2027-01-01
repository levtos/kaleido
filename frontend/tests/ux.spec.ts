import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";

const prefix = "/api/hassio_ingress/test/";
const api = `${prefix}api/v1/`;
const status = {
  version: "0.1.0-beta.3",
  database: true,
  home_assistant: true,
  prisma: true,
  prisma_reason: "snapshot_confirmed",
  configuration_reason: null,
  configuration_error: false,
  sending: false,
  catalog: ["light.turn_on", "light.turn_off", "switch.turn_on"],
  changed_actions: [],
  removed_actions: [],
};
const plugin = {
  id: "synthetic",
  version: "0.1.0",
  state: "paused",
  faults: 0,
  actions: { test: ["light.turn_on"] },
};
const entries = Array.from({ length: 50 }, (_, i) => ({
  id: 100 - i,
  at: "2026-12-10T10:12:34Z",
  kind: "execution",
  plugin: plugin.id,
  payload: { execution: "rejected", reason: "no_authority" },
}));

async function setup(page: Page, overrides: Record<string, unknown> = {}) {
  const responses: Record<string, unknown> = {
    status: { ...status },
    plugins: [{ ...plugin }],
    authority: [{ entity: "light.test", name: "Testlampe", owner: plugin.id, only_on: true }],
    journal: entries,
    "journal?before=51": [],
    ...overrides,
  };
  const writes: unknown[] = [];
  const external: string[] = [];
  page.on("request", (r) => {
    const url = new URL(r.url());
    if (url.hostname !== "127.0.0.1" || (url.port === "4173" && !url.pathname.startsWith(prefix)))
      external.push(url.pathname);
  });
  // Match the base element injected by the existing Ingress host.
  await page.route("**/api/hassio_ingress/test/", async (route) => {
    const response = await route.fetch();
    const html = await response.text();
    await route.fulfill({ response, body: html.replace("<head>", `<head><base href="${prefix}">`) });
  });
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.split("api/v1/")[1] + url.search;
    if (request.method() === "PUT") {
      const body = request.postDataJSON();
      writes.push([
        url.pathname,
        request.headers()["x-kaleido-request"],
        request.headers()["content-type"],
        body,
      ]);
      if (path === "sending") responses.status = { ...status, sending: body.enabled };
      else if (overrides.conflict) return route.fulfill({ status: 409 });
      else responses.plugins = [{ ...plugin, state: body.enabled ? "active" : "paused" }];
      return route.fulfill({ json: body });
    }
    const json = responses[path];
    if (json == null) return route.fulfill({ status: 503 });
    return route.fulfill({ json });
  });
  return { writes, external, responses };
}
async function checkContrastAndLabels(page: Page) {
  const violations = (await new AxeBuilder({ page }).analyze()).violations;
  expect(violations.map((v) => [v.id, v.nodes.map((n) => [n.target, n.failureSummary])])).toEqual([]);
}
async function capture(page: Page, name: string) {
  if (process.env.UX_SCREENSHOTS)
    await page.screenshot({ path: `../docs/ux/${name}.png`, fullPage: true });
}

const checkResult = {
  items: [],
  file_issues: [],
  inbox_unavailable: false,
  restored: {},
  update_check: { checking: false, last_checked: 1_798_795_200, error: null, retry_at: null },
};
const newerPlugin = {
  plugin: "synthetic",
  name: "Synthetic",
  description: "Ein Plugin für den Test.",
  installed: "0.1.0-beta.13",
  version: "0.1.0-rc.2",
  changes: "Eine neue Anzeige.",
  digest: "a".repeat(64),
  online: true,
};
const fileIssues = [
  { filename: "noch-nicht-fertig.kaleido", reason: "incomplete" },
  { filename: "anderer-stand.kaleido", reason: "kaleido_version" },
  { filename: `andere-quelle-${"x".repeat(85)}.kaleido`, reason: "repository" },
];

test("Plugins suchen beim Öffnen und auf Klick, nicht beim Neuladen der Liste", async ({ page }) => {
  const { writes, responses } = await setup(page, {
    plugins: [{ ...plugin, version: newerPlugin.installed }],
    packages: checkResult,
    "packages/check?when=stale": checkResult,
  });
  let releaseSearch = () => {};
  const pending = new Promise<void>((resolve) => { releaseSearch = resolve; });
  const searches: string[] = [];
  await page.route("**/api/v1/packages/check?*", async (route) => {
    const request = route.request();
    const when = new URL(request.url()).searchParams.get("when") ?? "";
    searches.push(when);
    expect(request.method()).toBe("POST");
    expect(request.headers()["x-kaleido-request"]).toBe("1");
    if (when === "stale") return route.fulfill({ json: checkResult });
    await pending;
    responses.packages = { ...checkResult, items: [newerPlugin] };
    return route.fulfill({ json: responses.packages });
  });

  await page.goto(`${prefix}#plugins`);
  await expect(page.getByText("Alles aktuell")).toBeVisible();
  await expect(page.getByText(/Zuletzt geprüft: \d\d:\d\d/)).toBeVisible();
  await page.waitForRequest((request) => request.url().endsWith("/api/v1/packages"));
  expect(searches).toEqual(["stale"]);
  const checkButton = page.getByRole("button", { name: "Nach Updates suchen" });
  await checkButton.click();
  try {
    await expect(checkButton).toBeDisabled();
    await expect(page.getByText("Kaleido sucht nach Updates …")).toBeVisible();
  } finally {
    releaseSearch();
  }
  await expect(page.getByText("Neu: Synthetic 0.1.0-rc.2", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Aktualisieren", exact: true })).toBeEnabled();
  expect(writes).toEqual([]);
  expect(searches).toEqual(["stale", "now"]);
});

for (const width of [360, 1058, 1920]) {
  for (const scheme of ["light", "dark"] as const) {
    test(`Plugin-Updates und Dateihinweise bei ${width} px in ${scheme}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.emulateMedia({ colorScheme: scheme });
      const catalog = {
        ...checkResult,
        items: [newerPlugin],
        file_issues: fileIssues,
        update_check: {
          ...checkResult.update_check, error: "rate_limit", retry_at: 1_798_795_800,
        },
      };
      await setup(page, {
        plugins: [{ ...plugin, version: newerPlugin.installed }],
        packages: catalog,
        "packages/check?when=stale": catalog,
      });
      await page.goto(`${prefix}#plugins`);
      await expect(page.getByText(/Nächste Suche möglich ab/)).toBeVisible();
      await expect(page.getByText("Installiert: 0.1.0-beta.13 · Neu: 0.1.0-rc.2")).toBeVisible();
      for (const { filename } of fileIssues)
        await expect(page.getByText(filename, { exact: true })).toBeVisible();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
      await checkContrastAndLabels(page);
      if (process.env.KALEIDO_PLUGIN_SHOTS)
        await page.screenshot({
          path: `${process.env.KALEIDO_PLUGIN_SHOTS}/plugins-${width}-${scheme}.png`,
          fullPage: true,
        });
    });
  }
}

for (const width of [360, 1058, 1920]) {
  for (const scheme of ["light", "dark"] as const) {
    test(`Status bei ${width} px in ${scheme}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.emulateMedia({ colorScheme: scheme });
      await setup(page, {
        status: {
          ...status,
          removed_actions: ["light.turn_on", "switch.turn_off"],
          action_users: { "light.turn_on": ["synthetic"] },
        },
      });
      await page.goto("./#status");
      const notice = page.getByText("Schalten ist aus", { exact: true });
      await expect(notice).toBeVisible();
      await notice.click();
      const control = page.getByRole("switch", { name: "Kaleido darf schalten" });
      await expect(control).toBeFocused();
      await expect(control).not.toBeChecked();
      await expect(page.getByText("Aus. Kein Plugin schaltet deine Geräte.")).toBeVisible();
      await expect(page.getByText(/Synthetic braucht.*Licht einschalten/)).toBeVisible();
      await expect(page.getByText(/braucht.*Schalter ausschalten/)).toHaveCount(0);
      await control.click();
      await expect(control).toBeChecked();
      await expect(page.getByText("An", { exact: true })).toBeVisible();
      await expect(notice).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}

test("Ingress, Seiten, gefilterte Navigation und unveränderte Schreibwege", async ({ page }) => {
  const { writes, external } = await setup(page);
  await page.goto("./#status");
  await expect(page.getByText("Verbunden.", { exact: true })).toBeVisible();
  await expect(page.locator("nav[aria-label=Module] a")).toHaveCount(2);
  await page.getByText("Verfügbare Aktionen").click();
  await expect(page.getByText("Schalter einschalten")).toBeVisible();
  const control = page.getByRole("switch");
  await control.focus();
  await page.keyboard.press("Space");
  await expect(control).toBeChecked();
  await control.click();
  await expect(control).not.toBeChecked();
  await page.getByRole("button", { name: "Seitenleiste einklappen" }).click();
  const moduleLink = page.getByRole("link", { name: "Synthetic" });
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Shift+Tab");
  await expect(moduleLink).toBeFocused();
  // Base UI can keep the closing tooltip mounted for one frame during focus changes.
  const tooltips = page.getByRole("tooltip");
  await expect(tooltips).toHaveText(["Synthetic"]);
  await expect(tooltips).toHaveAttribute("data-open", "");
  await expect(tooltips).toBeVisible();
  await moduleLink.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Synthetic");
  await control.click();
  await expect(control).toBeChecked();
  await page.getByRole("link", { name: "Kaleido" }).click();
  await page.getByRole("link", { name: "Plugins" }).click();
  await expect(page.getByText("Licht einschalten")).toBeVisible();
  await control.click();
  await expect(control).not.toBeChecked();
  await page.getByRole("link", { name: "Hoheitsliste" }).click();
  await expect(page.getByText("Nur einschalten")).toBeVisible();
  await expect(page.getByRole("switch")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "Seitenleiste ausklappen" })).toBeVisible();
  expect(writes).toEqual(
    ["sending", "sending", "plugins/synthetic/active", "plugins/synthetic/active"].map((path, i) => [
      api + path,
      "1",
      "application/json",
      { enabled: i % 2 === 0 },
    ]),
  );
  expect(external).toEqual([]);
});
test("Statusdiagnose, keine erfundenen Plugins oder Freigaben", async ({ page }) => {
  const { writes, responses } = await setup(page, {
    plugins: [],
    authority: [],
    status: {
      ...status,
      database: false,
      configuration_error: true,
      configuration_reason: "database_tls",
      changed_actions: ["test.changed"],
      removed_actions: ["test.removed"],
    },
  });
  await page.goto("./#status");
  await expect(page.getByRole("alert")).toContainText("TLS-Prüfung");
  await expect(page.getByRole("switch")).toBeDisabled();
  await expect(page.getByText("test.changed")).toHaveCount(0);
  await expect(page.getByText("test.removed")).toHaveCount(0);
  await expect(page.locator("nav[aria-label=Module] a")).toHaveCount(1);
  responses.status = { ...status, prisma: false, prisma_reason: "token_rejected" };
  await page.getByText("Aktualisieren").click();
  await expect(page.getByText(/Prisma hat den Token/)).toBeVisible();
  await expect(page.getByText("Lampen", { exact: true })).toHaveCount(0);
  responses.status = {
    ...status,
    prisma_targets: { resolved: 1, waiting: 2, reason: "target_token_missing" },
    prisma_events: { streams: 2, reason: "events_stream_refused" },
  };
  await page.getByText("Aktualisieren").click();
  await expect(page.getByText("1 von 3 gefunden")).toBeVisible();
  await expect(page.getByText(/Ergänze prisma_target_read_token/)).toBeVisible();
  await expect(page.getByText(/mindestens einen Bewegungsvertrag nicht/)).toBeVisible();
  await page.getByRole("link", { name: "Plugins" }).click();
  await expect(page.getByText("Noch keine Plugins")).toBeVisible();
  await page.getByRole("link", { name: "Hoheitsliste" }).click();
  await expect(page.getByText("Keine Freigaben")).toBeVisible();
  expect(writes).toHaveLength(0);
});
test("Versandsperre erscheint vor der manuellen Aktivierung", async ({ page }) => {
  const { writes } = await setup(page, { plugins: [{ ...plugin, guarded: ["__upgrade__"] }] });
  await page.goto("./#plugins");
  await expect(page.getByText(/Nach dem Versionswechsel schaltet/)).toContainText("prüfe die Geräte");
  await expect(page.getByRole("switch")).not.toBeChecked();
  expect(writes).toEqual([]);
});
test("Eine gesperrte Lampe lässt sich einzeln freigeben", async ({ page }) => {
  const { responses } = await setup(page, {
    plugins: [{ ...plugin, guarded: ["example"], guard_labels: { example: "Leselampe" } }],
  });
  let released = false;
  await page.route("**/guards/example/release", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["x-kaleido-request"]).toBe("1");
    released = true;
    responses.plugins = [plugin];
    await route.fulfill({ json: { released } });
  });
  await page.goto("./#plugins");
  await expect(page.getByText(/Leselampe ist gesperrt/)).toBeVisible();
  page.once("dialog", async (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Wieder freigeben", exact: true }).click();
  await expect(page.getByText(/Leselampe ist gesperrt/)).toHaveCount(0);
  expect(released).toBe(true);
});
test("409 lässt die Plugin-Aktivierung gesperrt", async ({ page }) => {
  await setup(page, { conflict: true });
  await page.goto("./#plugins");
  await page.getByRole("switch").click();
  await expect(page.getByRole("alert")).toContainText("Aktivierung gesperrt");
  await expect(page.getByRole("switch")).not.toBeChecked();
});
test("Journal, Zeit, Ergebnis, Rohdaten, Cursor und Fehler", async ({ page }) => {
  const { responses } = await setup(page, { journal: null });
  await page.goto("./#journal");
  await expect(page.getByRole("alert")).toBeVisible();
  responses.journal = entries;
  await page.getByText("Erneut versuchen").click();
  const first = page.locator("details").first();
  await expect(first).toContainText("11:12:34");
  await expect(first).toContainText("Abgelehnt");
  await first.locator("> summary").click();
  await first.getByText("Technische Angaben").click();
  await expect(first.locator("pre")).toBeVisible();
  await expect(first.locator("pre")).toContainText("no_authority");
  await page.getByText("Ältere Einträge").click();
  await expect(page.getByText("Keine Einträge", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Neueste Einträge" }).click();
  await expect(page.locator("details.disclosure")).toHaveCount(50);
});
test("Systemmodus, Farben, Persistenz und eigene Farbwelt aus Prisma", async ({ page }) => {
  const { writes } = await setup(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("./#appearance");
  const root = page.locator("html");
  await expect(root).toHaveAttribute("data-mode", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(root).toHaveAttribute("data-mode", "light");
  await page.getByText("Dunkel", { exact: true }).click();
  await expect(root).toHaveAttribute("data-mode", "dark");
  await page.getByText("Graphit", { exact: true }).click();
  await expect(root).toHaveCSS("--primary", "#ced8e7");
  await page.reload();
  await expect(root).toHaveAttribute("data-mode", "dark");
  await expect(root).toHaveAttribute("data-palette", "graphit");
  await page.evaluate(() => {
    const shades = {
      background: "#101010",
      surface: "#181818",
      text: "#f0f0f0",
      accent: "#88cc88",
      good: "#66dd99",
      warn: "#ffcc77",
      bad: "#ff9999",
    };
    localStorage.setItem(
      "prisma.colours.v1",
      JSON.stringify({ id: "forest", name: "Wald", light: shades, dark: shades }),
    );
    localStorage.setItem(
      "prisma.appearance.v1",
      JSON.stringify({ palette: "own:forest", mode: "dark" }),
    );
  });
  await page.reload();
  await expect(page.getByText(/Eigene Farbwelt „Wald“/)).toBeVisible();
  await expect(root).toHaveCSS("--primary", "#88cc88");
  expect(writes).toHaveLength(0);
});
for (const mode of ["light", "dark"] as const) {
  test(`Status und Editor · ${mode}`, async ({ page }) => {
    await page.setViewportSize({ width: 1360, height: 900 });
    await page.emulateMedia({ colorScheme: mode });
    await setup(page);
    await page.goto("./#status");
    await expect(page.getByText("Hier liegen Einstellungen und Journal.")).toBeVisible();
    await expect(page.getByRole("link", { name: "synthetic" })).toBeVisible();
    await capture(page, `status-${mode}`);
    await checkContrastAndLabels(page);
    await page.getByRole("link", { name: "Erscheinungsbild" }).click();
    await expect(page.getByText("Graphit", { exact: true })).toBeVisible();
    await capture(page, `appearance-${mode}`);
    await checkContrastAndLabels(page);
  });
}
test("Mobile Navigation und keine Referenz im Produktivbuild", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await setup(page);
  await page.goto("./#ui-kit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Systemstatus");
  await page.getByRole("button", { name: "Module öffnen" }).click();
  await page.getByRole("link", { name: "synthetic" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Synthetic");
  await page.getByRole("button", { name: "Module öffnen" }).click();
  await page.getByRole("link", { name: "Kaleido" }).click();
  for (const name of ["Status", "Plugins", "Hoheitsliste", "Journal", "Erscheinungsbild"]) {
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.locator("main h1")).toHaveText(name === "Status" ? "Systemstatus" : name);
    await expect(page.locator("main .kd-surface").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  }
  await capture(page, "mobile");
});
test("Entwicklungsreferenz ist interaktiv", async ({ page }) => {
  await setup(page);
  await page.goto("http://127.0.0.1:5173/#ui-kit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("UI Kit");
  await page.getByRole("combobox", { name: "Suchen" }).fill("Mit");
  await page.getByRole("option", { name: "Mittag" }).click();
  await page.getByRole("button", { name: "Dialog", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "Leer" }).click();
  await expect(page.getByText("Keine Daten")).toBeVisible();
  await page.getByRole("button", { name: "Toast" }).click();
  await expect(page.getByText("Auswahl gespeichert")).toBeVisible();
});
test("Fehlgeschlagene Aktualisierung zeigt den letzten Stand und sperrt den Schalter", async ({
  page,
}) => {
  const { responses, writes } = await setup(page);
  await page.goto("./#status");
  await expect(page.getByRole("switch")).toBeEnabled();
  responses.status = null;
  await page.getByText("Aktualisieren").click();
  await expect(page.getByText(/möglicherweise veraltet/)).toBeVisible();
  await expect(page.getByRole("switch")).toBeDisabled();
  responses.status = status;
  await page.getByText("Erneut versuchen").click();
  await expect(page.getByRole("switch")).toBeEnabled();
  expect(writes).toEqual([]);
});
test("Kein Browserspeicher, Modusmenü und große Modulliste", async ({ page }) => {
  await setup(page, {
    plugins: Array.from({ length: 30 }, (_, i) => ({ ...plugin, id: `plugin-${i}` })),
  });
  await page.addInitScript(() =>
    Object.defineProperty(window, "localStorage", {
      get() {
        throw new Error("blocked");
      },
    }),
  );
  await page.goto("./#appearance");
  await expect(page.getByText(/keine dauerhafte Speicherung/)).toBeVisible();
  await page.getByRole("button", { name: "Farbmodus wählen" }).click();
  await page.getByRole("menuitem", { name: "Dunkel" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "dark");
  await page.getByRole("link", { name: "Plugin 29" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Plugin 29");
  await expect(page.getByRole("link", { name: "Kaleido" })).toBeInViewport();
});

for (const mode of ["light", "dark"] as const) {
  for (const width of [360, 1440]) {
    test(`Poppy One und vier eigene Farben · ${mode} · ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.emulateMedia({ colorScheme: mode });
      await setup(page);
      await page.goto("./#status");
      const root = page.locator("html");
      const check = async ([accent, primary, good, bad]: string[]) => {
        for (const [name, value] of Object.entries({
          accent, button: accent, primary, success: good, secondary: good, error: bad, ring: accent,
        })) await expect(root).toHaveCSS(`--${name}`, value);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      };
      await check(mode === "light"
        ? ["#f59e0b", "#4f46e5", "#14b8a6", "#ef4444"]
        : ["#fcd34d", "#818cf8", "#2dd4bf", "#f87171"]);
      await page.evaluate((mode) => {
        const roles = { accent: "#ffbb33", primary: "#6366dd", good: "#22bb99", bad: "#dd3355", warn: "#995500" };
        const light = { ...roles, background: "#ffffff", surface: "#ffffff", text: "#111111" };
        const dark = { ...roles, background: "#000000", surface: "#111111", text: "#eeeeee" };
        localStorage.setItem("prisma.colours.v1", JSON.stringify({ id: "demo", name: "Test", light, dark }));
        localStorage.setItem("prisma.appearance.v1", JSON.stringify({ palette: "own:demo", mode }));
      }, mode);
      await page.reload();
      await check(["#ffbb33", "#6366dd", "#22bb99", "#dd3355"]);
    });
  }
}
