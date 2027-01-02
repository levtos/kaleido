import { expect, test } from "@playwright/test";

test("Übersicht speichern, Handy separat anpassen und Standard wiederherstellen", async ({ page }, info) => {
  let revision = 0;
  let configuration: { tiles: unknown[] } | null = null;
  await page.route("**/api/v1/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split("/api/v1/")[1];
    if (path === "plugins") return route.fulfill({ json: [] });
    if (path === "status")
      return route.fulfill({
        json: { database: true, prisma: true, home_assistant: true, sending: true },
      });
    if (path === "dashboards/home/history") return route.fulfill({ json: { revisions: [1] } });
    if (request.method() !== "GET") {
      expect(request.headers()["x-kaleido-request"]).toBe("1");
      const body = request.postDataJSON();
      expect(body.revision).toBe(revision);
      if (path === "dashboards/home/restore") {
        expect(body.restore_revision).toBe(0);
        configuration = null;
      } else {
        expect(path).toBe("dashboards/home");
        expect(body.configuration.tiles[0].desktop.w).toBe(5);
        expect(body.configuration.tiles[0].mobile.w).toBe(3);
        configuration = body.configuration;
      }
      return route.fulfill({ json: { revision: ++revision } });
    }
    return route.fulfill({ json: { revision, configuration } });
  });
  await page.goto("./");
  await expect(page.getByRole("heading", { name: "Übersicht", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verbindungen" })).toBeVisible();
  const pencil = page.getByRole("button", { name: "Ansicht bearbeiten" });
  if (info.project.use.hasTouch) await pencil.tap();
  else await pencil.press("Enter");
  const device = page.getByLabel("Anordnung");
  const drag = async (selector: string, dy: number) => {
    const handle = page.locator(selector).first();
    await handle.scrollIntoViewIfNeeded();
    const box = await handle.boundingBox();
    if (!box) throw new Error("Griff fehlt");
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    if (info.project.use.hasTouch) {
      // Playwright exposes taps only. Send a continuous contact to the real handle.
      for (const [type, offset] of [
        ["touchstart", 0], ["touchmove", dy / 2], ["touchmove", dy], ["touchend", dy],
      ] as const) {
        await handle.evaluate((node, point) => {
          const contact = { identifier: 1, target: node, clientX: point.x, clientY: point.y };
          const contacts = point.type === "touchend" ? [] : [contact];
          const event = new Event(point.type, { bubbles: true, cancelable: true });
          Object.assign(event, { touches: contacts, targetTouches: contacts, changedTouches: [contact] });
          node.dispatchEvent(event);
        }, { type, x, y: y + offset });
      }
    } else {
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x, y + dy, { steps: 6 });
      await page.mouse.up();
    }
  };
  await drag(".dashboard-element > .react-resizable-handle", -49);
  await expect(page.getByLabel("Höhe")).toHaveValue("3");
  await drag(".dashboard-handle", 49);
  await expect(page.getByLabel("Zeile")).toHaveValue("2");
  await device.selectOption("desktop");
  await page.getByLabel("Breite").selectOption("5");
  await device.selectOption("mobile");
  await page.getByLabel("Breite").selectOption("3");
  await page.getByRole("button", { name: "Hinzufügen" }).click();
  await expect(page.getByRole("heading", { name: "Verbindungen" })).toHaveCount(2);
  await page.getByRole("button", { name: "Änderungen prüfen" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Speichern" }).click();
  await expect(page.getByText("Ansicht gespeichert.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Verbindungen" })).toHaveCount(2);
  await page.getByRole("button", { name: "Wiederherstellen" }).click();
  await page.getByRole("button", { name: "Diese Ansicht übernehmen" }).click();
  await expect(page.getByText("Ansicht wiederhergestellt.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verbindungen" })).toHaveCount(1);
});
