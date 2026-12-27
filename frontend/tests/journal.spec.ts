import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "@playwright/test";

const prefix = "/api/hassio_ingress/test/";
const correlation = "a".repeat(32);
const event = {
  id: 100,
  at: "2026-12-10T10:12:34Z",
  kind: "feedback",
  plugin: "synthetic",
  payload: {
    correlation_id: correlation,
    resource: "fixture.request",
    execution: "sent",
    origin: "accepted",
  },
};
const decision = {
  ...event,
  id: 30,
  kind: "decision",
  payload: {
    correlation_id: correlation,
    cause: "deadline",
    plugin_version: "0.1.0",
    config_revision: 1,
    settings_revision: 2,
    inputs: {
      contract: {
        power: { value: false, status: "held", quality: "stale" },
        mode: { value: null, status: "not_applicable", quality: "unknown" },
        signal: { value: 0, status: "valid", quality: "degraded", freshness: "expired" },
        other: { value: null, status: "unresolved", quality: "fixture_future" },
      },
    },
    context: { colors: { screen: { state: "black", sequence: 14 } } },
    epoch: "epoch-a",
    publication_seq: 30,
    result: {
      reasons: [{ rule_id: "timeout", message: "Frist abgelaufen" }],
      desired: { "fixture.request": { value: true } },
    },
    bindings: { "fixture.request": null },
  },
};

test("Journal filtert serverseitig, hält den Cursor im Filter und lädt die Begründung seitenübergreifend", async ({
  page,
}) => {
  const requests: URL[] = [];
  await page.route("**/api/hassio_ingress/test/", async (route) => {
    const response = await route.fetch();
    const html = await response.text();
    await route.fulfill({ response, body: html.replace("<head>", `<head><base href="${prefix}">`) });
  });
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    expect(request.method()).toBe("GET");
    const url = new URL(request.url());
    expect(url.pathname.startsWith(prefix)).toBe(true);
    if (!url.pathname.endsWith("/journal")) return route.fulfill({ json: [] });
    requests.push(url);
    const params = url.searchParams;
    if (params.get("kind") === "decision" && params.get("correlation_id") === correlation)
      return route.fulfill({ json: [decision] });
    if (params.get("correlation_id") === correlation)
      return route.fulfill({
        json: [
          event,
          {
            ...event,
            id: 99,
            kind: "execution",
            payload: {
              correlation_id: correlation,
              resource: "fixture.request",
              sent_at: "2026-12-10T10:12:32Z",
              acknowledged_at: "2026-12-10T10:12:33Z",
            },
          },
        ],
      });
    if (params.get("before")) return route.fulfill({ json: [] });
    if (!params.size) return route.fulfill({ json: [{ ...event, kind: "worker", payload: {} }] });
    return route.fulfill({
      json: Array.from({ length: 50 }, (_, i) => ({ ...event, id: event.id - i })),
    });
  });
  await page.setViewportSize({ width: 390, height: 820 });
  await page.goto("./#journal");
  await expect(page.locator(".disclosure > summary")).toHaveCount(1);
  await page.getByLabel("Zeitraum").selectOption("24");
  await page.getByLabel("Art oder Ergebnis").selectOption("sent");
  await page.getByLabel("Plugin", { exact: true }).fill("synthetic");
  await page.getByLabel("Ressource").fill("fixture.request");
  await page.getByRole("button", { name: "Filtern", exact: true }).click();
  await expect(page.locator(".disclosure > summary")).toHaveCount(50);
  const filters = requests.at(-1)?.searchParams;
  expect(filters?.get("execution")).toBe("sent");
  expect(filters?.get("plugin")).toBe("synthetic");
  expect(filters?.get("resource")).toBe("fixture.request");
  expect(filters?.get("since")).toMatch(/Z$/);
  expect(requests.some((r) => r.searchParams.has("correlation_id"))).toBeFalsy();
  await page.locator(".disclosure > summary").first().click();
  await page.getByRole("button", { name: "Warum?" }).click();
  await expect(page.getByText("Frist abgelaufen", { exact: false }).first()).toBeVisible();
  await expect(page.getByText(/Ziel nicht gefunden/)).toBeVisible();
  await expect(page.getByText(/^Gesendet /)).toBeVisible();
  await expect(page.getByText(/^Aufruf beendet /)).toBeVisible();
  await expect(
    page.getByText(/Wert nein · Status letzter Wert beibehalten · Qualität veraltet/),
  ).toBeVisible();
  await expect(page.getByText(/Status nicht anwendbar · Qualität unbekannt/)).toBeVisible();
  await expect(
    page.getByText(/Wert 0 · Status gültig · Qualität eingeschränkt · Aktualität abgelaufen/),
  ).toBeVisible();
  await expect(page.getByText(/Status nicht aufgelöst · Qualität fixture_future/)).toBeVisible();
  await expect(page.getByText(/Farbquelle screen · schwarzes Bild · Sequenz 14/)).toBeVisible();
  await expect(page.locator(".journal-explanation").first()).not.toContainText(/\b(held|stale)\b/);
  await expect(page.getByText(/Prüfe den tatsächlichen Gerätezustand/)).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
  const violations = (await new AxeBuilder({ page }).include(".journal-filters").analyze()).violations;
  expect(violations.map((v) => v.id)).toEqual([]);
  await page.getByRole("button", { name: "Ältere Einträge" }).click();
  await expect(page.getByText("Keine Einträge", { exact: true })).toBeVisible();
  const cursor = requests.find((url) => url.searchParams.has("before"))?.searchParams;
  expect(cursor?.get("before")).toBe("51");
  expect(cursor?.get("since")).toBe(filters?.get("since"));
  expect(cursor?.get("resource")).toBe("fixture.request");
  await page.getByRole("button", { name: "Filter zurücksetzen" }).click();
  await expect(page.locator(".disclosure > summary")).toHaveCount(1);
  await expect(page.getByLabel("Plugin", { exact: true })).toHaveValue("");
});

test("Warum erklärt den Status, technische Angaben behalten die ursprünglichen Werte", async ({
  page,
}) => {
  await page.route("**/api/v1/**", (route) =>
    route.fulfill({
      json: new URL(route.request().url()).pathname.endsWith("/journal") ? [decision] : [],
    }),
  );
  await page.goto("./#journal");
  await page.locator(".disclosure > summary").first().click();
  await page.getByRole("button", { name: "Warum?" }).click();
  await expect(page.getByText(/Status letzter Wert beibehalten · Qualität veraltet/)).toBeVisible();
  await page.getByText("Technische Angaben", { exact: true }).click();
  const raw = page.locator(".technical pre");
  await expect(raw).toContainText('"status": "held"');
  await expect(raw).toContainText('"quality": "stale"');
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBeTruthy();
});
