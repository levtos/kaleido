import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const prefix = "/api/hassio_ingress/test/";
const id = "room.lamp";
const row = {
  id,
  enabled: true,
  available: true,
  published: "2026-12-10T09:00:00Z",
  quality: "degraded",
  fields: [
    {
      name: "power",
      status: "held",
      quality: "degraded",
      origins: ["forecast"],
      freshness: "stale",
      reasons: ["input_stale"],
    },
    { name: "contact", status: "unknown", quality: "degraded", origins: [], reasons: [] },
  ],
};
async function fixture(page: Page, mode: string, recovery = false, bound = true) {
  const calls: string[] = [];
  const data = {
    mode,
    revision: 7,
    sequence: 23,
    pending_ref: "operation-a",
    activation_supported: bound,
    pending: recovery ? "one" : "",
    contracts: [row, { ...row, id: "garage.contact", quality: "healthy", fields: [] }],
  };
  const effects: Record<string, string>[] = [];
  const drafts: { id: string; name: string; version: number; current: boolean }[] = [];
  const change = { id, template: "demo.type", before: 1, after: 2, versions: [2] };
  let action = "";
  let error = "";
  await page.route("**/api/hassio_ingress/test/", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      body: (await response.text()).replace("<head>", `<head><base href="${prefix}">`),
    });
  });
  await page.route("**/api/v1/**", async (route) => {
    const r = route.request();
    const path = new URL(r.url()).pathname;
    expect(path.startsWith(prefix)).toBeTruthy();
    const name = path.split("api/v1/")[1];
    calls.push(name);
    if (name === "status")
      return route.fulfill({
        json: {
          prisma_configured: mode !== "none",
          prisma: true,
          database: true,
          home_assistant: true,
          catalog: [],
          changed_actions: [],
          removed_actions: [],
        },
      });
    if (name === "prisma")
      return error && error !== "activation_effects_conflict"
        ? route.fulfill({ status: 503, json: { error } })
        : route.fulfill({ json: data });
    if (!name.startsWith("prisma/")) return route.fulfill({ json: [] });
    expect(r.headers()["x-kaleido-request"]).toBe("1");
    const body = r.postDataJSON();
    if (name === "prisma/confirm") {
      if (error === "uncertain") return route.fulfill({ status: 409, json: { error } });
      expect(body).toEqual({ ref: "opaque", confirmed: true });
      if (action === "prepare")
        drafts.push({ id: "one", name: "Testentwurf", version: 1, current: true });
      if (action === "validate") data.pending = "one";
      return route.fulfill({ json: { state: data.pending ? "pending" : "saved" } });
    }
    const op = name.slice(7);
    if (["validate", "prepare", "preview"].includes(op)) action = op;
    if (op === "status") expect(body.ref).toBe("operation-a");
    if (op === "status" && error === "activation_effects_conflict") {
      data.pending = "";
      return route.fulfill({ status: 409, json: { error } });
    }
    if (op === "status" && recovery)
      return route.fulfill({ json: { state: "uncertain", retry: !calls.includes("prisma/retry") } });
    if (op === "retry") {
      expect(body).toEqual({ id: "one", ref: "operation-a", confirmed: true });
      return route.fulfill({ json: { state: "pending" } });
    }
    if (op === "status") data.pending = "";
    const responses: Record<string, object> = {
      names: { names: { [id]: "Leselicht", "garage.contact": "" } },
      metadata:
        error === "uncertain"
          ? { row_version: 5, display_name: "Leselicht", description: "" }
          : { row_version: 4, display_name: "Lampe", description: "" },
      preview: {
        ref: "opaque",
        before: { display_name: "Lampe" },
        after: { display_name: "Leselicht" },
      },
      drafts: { options: { [id]: change }, drafts },
      draft: { change },
      prepare: { ref: "opaque", change },
      validate: { ref: "opaque", change, effects, draft: "one", version: 1, revision: 7 },
      status: { state: "activated" },
    };
    return route.fulfill({ json: responses[op] });
  });
  return {
    calls,
    effects,
    fail: (code: string) => {
      error = code;
    },
  };
}

test("unconfigured deep link does not fetch Prisma", async ({ page }) => {
  const app = await fixture(page, "none");
  await page.goto("./#prisma");
  await expect(page.getByRole("navigation", { name: "Seiten von Kaleido" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Prisma" })).toHaveCount(0);
  expect(app.calls).not.toContain("prisma");
});

test("mobile Ingress, read only, filters, keyboard and recovery", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  const app = await fixture(page, "read");
  await page.goto("./#prisma");
  await expect(page.getByText(/Nur Lesen/)).toBeVisible();
  await page.getByRole("searchbox").fill("lamp");
  await page.getByRole("combobox").selectOption("stale");
  const link = page.getByRole("link", { name: id });
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Gehalten/)).toBeVisible();
  await expect(page.getByText(/Prognose/)).toBeVisible();
  await expect(page.getByText(/Unbekannt · Eingeschränkt/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Bearbeiten" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByRole("link", { name: "Alle Verträge" }).click();
  await expect(link).toBeFocused();
  await expect(page.getByRole("searchbox")).toHaveValue("lamp");
  await page.getByRole("combobox").selectOption("not_applicable");
  await page.getByText("Filter zurücksetzen").click();
  await expect(page.getByText("garage.contact")).toBeVisible();
  app.fail("consumer");
  await page.getByText("Neu laden").click();
  await expect(page.getByRole("alert")).toContainText("Lesezugang");
  app.fail("unavailable");
  await page.getByText("Erneut versuchen").click();
  await expect(page.getByRole("alert")).toContainText("nicht erreichbar");
  app.fail("");
  await page.getByText("Erneut versuchen").click();
  await expect(link).toBeVisible();
  expect(app.calls.some((c) => c.startsWith("prisma/"))).toBeFalsy();
});

test("optional names and explicit metadata confirmation", async ({ page }) => {
  const app = await fixture(page, "admin");
  await page.goto("./#prisma");
  await page.getByText("Namen laden").click();
  await page.getByRole("searchbox").fill("Leselicht");
  await page.getByRole("link", { name: /Leselicht/ }).click();
  await page.getByText("Bearbeiten").click();
  await page.getByLabel("Anzeigename").fill("Leselicht");
  const preview = page.getByRole("button", { name: "Änderung prüfen" });
  await preview.click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("Lampe → Leselicht");
  await expect(page.getByRole("button", { name: "Abbrechen" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(preview).toBeFocused();
  expect(app.calls).not.toContain("prisma/confirm");
  await preview.click();
  await page.getByText("Änderung übernehmen").click();
  await expect(page.getByText("In Prisma gespeichert.")).toBeVisible();
  expect(app.calls.filter((c) => c === "prisma/confirm")).toHaveLength(1);
  const result = await new AxeBuilder({ page }).include(".prisma").analyze();
  expect(result.violations.map((v) => v.id)).toEqual([]);
});

test("separate draft and activation, status after reload", async ({ page }) => {
  const app = await fixture(page, "admin");
  await page.goto("./#prisma/drafts");
  await page.getByRole("combobox", { name: "Vertrag", exact: true }).selectOption(id);
  await page.getByRole("combobox", { name: /demo.type/ }).selectOption("2");
  await page.getByText("Entwurf prüfen").click();
  await page.getByText("Entwurf speichern").click();
  await page.getByRole("button", { name: "Öffnen", exact: true }).click();
  const check = page.getByText("Übernahme prüfen");
  await check.click();
  await expect(page.getByRole("alertdialog")).toContainText("Keine zusätzlichen Auswirkungen");
  await page.getByText("Abbrechen").click();
  expect(app.calls.filter((c) => c === "prisma/confirm")).toHaveLength(1);
  app.effects.push(
    ...Array.from({ length: 18 }, (_, i) => ({
      contract_id: id,
      storage: "rules",
      slot: `Platz-${i}`,
      case: "c",
      reason: "stored_context_unproven",
    })),
  );
  await check.click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("Entwurf one · Version 1 · Basisrevision 7");
  await expect(dialog).toContainText("Platz-0 · Fall c");
  await expect(dialog).toContainText("Platz-17 · Fall c · Gespeicherter Kontext ist nicht bestätigt");
  await page.getByText("Version aktivieren").click();
  await expect(page.getByText("Status prüfen")).toBeVisible();
  await page.reload();
  await page.getByText("Status prüfen").click();
  await expect(page.getByText("Prisma hat die Änderung übernommen.")).toBeVisible();
  expect(app.calls.filter((c) => c === "prisma/confirm")).toHaveLength(2);
});

test("unclear activation requires a separate click and can only be repeated once", async ({ page }) => {
  const app = await fixture(page, "admin", true);
  await page.goto("./#prisma/drafts");
  const status = page.getByText("Status prüfen");
  await status.click();
  const retry = page.getByText("Wiederholung prüfen");
  await retry.click();
  await page.getByText("Abbrechen").click();
  expect(app.calls).not.toContain("prisma/retry");
  await retry.click();
  await page.getByText("Einmal erneut senden").click();
  await expect(retry).toHaveCount(0);
  await status.click();
  await expect(page.getByText(/Ergebnis unklar/)).toBeVisible();
  await expect(retry).toHaveCount(0);
  expect(app.calls.filter((c) => c === "prisma/retry")).toHaveLength(1);
});

test("lost save response reconciles object version without claiming success", async ({ page }) => {
  const app = await fixture(page, "admin");
  await page.goto("./#prisma");
  await page.getByRole("link", { name: id }).click();
  await page.getByText("Bearbeiten").click();
  await page.getByLabel("Anzeigename").fill("Leselicht");
  await page.getByRole("button", { name: "Änderung prüfen" }).click();
  app.fail("uncertain");
  await page.getByText("Änderung übernehmen").click();
  await expect(page.getByText(/Ergebnis unklar/)).toBeVisible();
  await expect(page.getByText("Zeilenversion 5")).toBeVisible();
  await expect(page.getByLabel("Anzeigename")).toHaveValue("Leselicht");
  await expect(page.getByText("In Prisma gespeichert.")).toHaveCount(0);
  expect(app.calls.filter((c) => c === "prisma/confirm")).toHaveLength(1);
  expect(app.calls.filter((c) => c === "prisma/metadata")).toHaveLength(2);
});

test("legacy Prisma allows draft editing but no activation", async ({ page }) => {
  const app = await fixture(page, "admin", false, false);
  await page.goto("./#prisma/drafts");
  await expect(page.getByText(/Aktivierung gesperrt/)).toBeVisible();
  await page.getByRole("combobox", { name: "Vertrag", exact: true }).selectOption(id);
  await page.getByRole("combobox", { name: /demo.type/ }).selectOption("2");
  await page.getByText("Entwurf prüfen").click();
  await page.getByText("Entwurf speichern").click();
  await page.getByRole("button", { name: "Öffnen", exact: true }).click();
  await expect(page.getByText("Übernahme prüfen")).toBeDisabled();
  expect(app.calls).not.toContain("prisma/validate");
});

test("terminaler Folgenkonflikt verlangt eine neue Bestätigung", async ({ page }) => {
  const app = await fixture(page, "admin", true);
  await page.goto("./#prisma/drafts");
  await expect(page.getByText("Status prüfen")).toBeVisible();
  app.fail("activation_effects_conflict");
  await page.getByText("Status prüfen").click();
  await expect(page.getByText(/Auswirkungen haben sich geändert/)).toBeVisible();
  await expect(page.getByText("Status prüfen")).toHaveCount(0);
  await expect(page.getByText("Wiederholung prüfen")).toHaveCount(0);
  expect(app.calls).not.toContain("prisma/retry");
});
