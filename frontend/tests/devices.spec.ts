import { expect, type Page, test } from "@playwright/test";

// A plugin view as Luma builds it: the host's picker, the plugin's own list.
const view = `
import {createElement as h, useState} from "react";
import {Button, SettingsGroup, SettingsRow} from "@kaleido/design-system";
export default function Lamps({configuration, revision, saveSettings, DevicePicker}) {
  const [draft, setDraft] = useState(null);
  const lamps = draft ?? configuration.lamps;
  const set = (i, resource) => setDraft(lamps.map((v, n) => (n === i ? resource : v)));
  return h(SettingsGroup, {title: "Lampen"},
    ...lamps.map((resource, i) => h(SettingsRow, {key: i, label: "Lampe " + (i + 1)},
      h("div", {style: {width: "24rem", maxWidth: "100%"}},
        h(DevicePicker, {label: "Gerät der Lampe " + (i + 1), value: resource,
          exclude: lamps.filter((_, n) => n !== i), onChange: v => set(i, v)})))),
    h(SettingsRow, {label: ""},
      h(Button, {onClick: async () => { await saveSettings({lamps}, revision); setDraft(null); }},
        "Speichern")));
}
`;

const devices = [
  {
    resource: "lamp.beispiel_stehlampe",
    name: "Stehlampe im Wohnzimmer",
    device: "Stehlampe",
    permission: "granted",
  },
  {
    resource: "lamp.beispiel_deckenlampe_mit_einer_sehr_langen_kennung_ohne_umbruch",
    name: "Deckenlampe im Flur",
    device: "Flurlicht",
    permission: "missing",
  },
  { resource: "lamp.beispiel_ohne_namen", name: null, device: null, permission: "unknown" },
];

async function host(page: Page, ready = true) {
  const saved: string[][] = [["lamp.beispiel_stehlampe", "lamp.beispiel_entfernt"]];
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith("/plugins"))
      return route.fulfill({
        json: [
          {
            id: "luma",
            version: "0.1.0",
            settings: true,
            state: "setup",
            actions: {},
            faults: 0,
            view: { title: "Lampenwahl", design_system_version: "0.2.0" },
          },
        ],
      });
    if (url.pathname.endsWith("/view.mjs"))
      return route.fulfill({ contentType: "text/javascript", body: view });
    if (url.pathname.endsWith("/permissions"))
      return route.fulfill({
        json: {
          revision: 1,
          items: devices.map((item) => ({ ...item, kind: "light", owner: "keiner" })),
        },
      });
    if (url.pathname.endsWith("/devices")) {
      expect(url.searchParams.get("type")).toBe("resource.light");
      return route.fulfill({ json: { ready, pending: 0, devices: ready ? devices : [] } });
    }
    if (url.pathname.endsWith("/settings")) {
      if (request.method() === "PUT") saved.push(request.postDataJSON().configuration.lamps);
      return route.fulfill({
        json: {
          plugin: "luma",
          revision: saved.length - 1,
          schema_version: 1,
          schema: {
            properties: {
              reading: { type: "string", title: "Leselampe", "x-contract": "resource.light" },
            },
          },
          configuration: url.pathname.includes("luma") ? { lamps: saved.at(-1) } : {},
        },
      });
    }
    return route.fulfill({
      json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
    });
  });
  return saved;
}

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

test("Lampen nach Namen wählen, Kennung speichern", async ({ page }) => {
  const saved = await host(page);
  await page.goto("./#module/luma");
  const first = page.getByRole("combobox", { name: "Gerät der Lampe 1" });
  await expect(first).toHaveValue("Stehlampe im Wohnzimmer");
  await expect(page.getByText("lamp.beispiel_stehlampe", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Luma darf diese Lampe schalten.")).toBeVisible();
  // A stored ID that Prisma no longer publishes stays and says so.
  await expect(page.getByRole("combobox", { name: "Gerät der Lampe 2" })).toHaveValue(
    "Bisherige Auswahl",
  );
  await expect(page.getByText("Prisma veröffentlicht nichts mit dieser Kennung.")).toBeVisible();

  const second = page.getByRole("combobox", { name: "Gerät der Lampe 2" });
  await second.fill("flur");
  // The other row's lamp is not offered, the search finds the name.
  await expect(page.getByRole("option")).toHaveCount(1);
  await page.getByRole("option", { name: /Deckenlampe im Flur/ }).click();
  await expect(page.getByText("Darf Luma diese Lampe schalten?")).toBeVisible();
  await expect(page.getByRole("button", { name: "Erlauben" })).toBeEnabled();
  await expect(page.getByText(/registry_id|kaleido:luma/)).toHaveCount(0);
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect.poll(() => saved.at(-1)).toEqual([devices[0]?.resource, devices[1]?.resource]);

  // Typing stays possible, also while the list works.
  await page.getByRole("button", { name: "Eintippen" }).first().click();
  await page.getByRole("textbox", { name: "Gerät der Lampe 1" }).fill("lamp.beispiel_neu");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect.poll(() => saved.at(-1)?.[0]).toBe("lamp.beispiel_neu");
  await page.getByRole("button", { name: "Aus Liste wählen" }).click();
  await expect(page.getByRole("combobox", { name: "Gerät der Lampe 1" })).toBeVisible();

  for (const width of [360, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      expect(await overflow(page)).toBeLessThanOrEqual(0);
      const shots = process.env.KALEIDO_SHOTS;
      if (!shots) continue;
      await page.screenshot({ path: `${shots}/view-${width}-${scheme}.png`, fullPage: true });
      await page.getByRole("button", { name: "Auswahl öffnen" }).nth(1).click();
      await expect(page.getByRole("option").first()).toBeVisible();
      expect(await overflow(page)).toBeLessThanOrEqual(0);
      await page.screenshot({ path: `${shots}/open-${width}-${scheme}.png` });
      await page.keyboard.press("Escape");
    }
  }
});

test("Ohne Liste bleibt die gespeicherte Kennung zum Eintippen", async ({ page }) => {
  await host(page, false);
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("./#module/luma");
  await page.getByRole("button", { name: "Eintippen" }).first().click();
  await expect(page.getByRole("textbox", { name: "Gerät der Lampe 1" })).toHaveValue(
    "lamp.beispiel_stehlampe",
  );
  await expect(page.getByText(/Die Liste ist gerade nicht erreichbar/).first()).toBeVisible();
  expect(await overflow(page)).toBeLessThanOrEqual(0);
});

test("Auch das allgemeine Formular wählt aus der Liste", async ({ page }) => {
  await host(page);
  await page.goto("./#module/luma");
  await page.getByRole("link", { name: "Einstellungen" }).click();
  await page.getByRole("button", { name: "Auswahl öffnen" }).click();
  await page.getByRole("option", { name: /Stehlampe im Wohnzimmer/ }).click();
  await expect(page.getByRole("combobox", { name: "Leselampe" })).toHaveValue("Stehlampe im Wohnzimmer");
  await expect(page.getByText("Ungespeichert")).toBeVisible();
});
