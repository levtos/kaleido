import { expect, test } from "@playwright/test";

for (const width of [1366, 360])
  test(`Verknüpfungen bedienen bei ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const first = "fixture.alternate";
    const second = "fixture.another_long_contract_for_a_small_mobile_screen";
    const sensor = "sensor.fixture";
    const choices: Record<string, string | null> = { first, second: first };
    let revision = 0;
    await page.route("**/api/v1/**", async (route) => {
      const req = route.request();
      const path = new URL(req.url()).pathname;
      if (path.endsWith("/plugins"))
        return route.fulfill({
          json: [
            { id: "luma", version: "0.1.0", settings: true, state: "setup", actions: {}, faults: 0 },
          ],
        });
      if (path.endsWith("/links")) {
        if (req.method() === "PUT") {
          expect(req.headers()["x-kaleido-request"]).toBe("1");
          expect(req.postDataJSON().revision).toBe(revision++);
          Object.assign(choices, req.postDataJSON().changes);
        }
        const rows = ["first", "second", "color:screen"].map((key, i) => ({
          key,
          label: ["Aufenthaltsort", "Schlafzustand", "Bildfarben"][i],
          required: i === 0,
          automatic: choices[key] === first,
          selected: choices[key],
          choice: choices[key],
          value: true,
          status: choices[key]
            ? i === 2
              ? "inactive"
              : "connected"
            : i === 2
              ? "unassigned"
              : "suggestion",
          suggestion: i === 2 || choices[key] ? null : first,
          options:
            i === 2
              ? [{ id: sensor, name: "Testraster" }]
              : [first, second].map((id) => ({ id, name: id })),
        }));
        return route.fulfill({
          json: {
            revision,
            ready: true,
            rows: [
              ...rows,
              {
                key: "fixture.power",
                label: "Fernseher eingeschaltet",
                required: false,
                status: "mismatch",
                kind: "fixture.expected",
                actual_kind: "fixture.received",
                missing_fields: ["on"],
                selected: null,
                options: [],
              },
            ],
          },
        });
      }
      return route.fulfill({
        json: { database: true, catalog: [], changed_actions: [], removed_actions: [] },
      });
    });
    await page.goto("./#module/luma/links");
    await expect(page.getByText(/Automatisch gewählt/)).toHaveCount(2);
    await expect(
      page.getByText(/Erwartet: fixture.expected. Prisma meldet fixture.received/),
    ).toBeVisible();
    await expect(page.getByText(/Fehlende Angaben: on/)).toBeVisible();
    const place = page.getByRole("combobox", { name: "Aufenthaltsort" });
    await expect(place).toHaveValue(first);
    await expect(page.getByRole("button", { name: /Vorschläge übernehmen/ })).toHaveCount(0);
    await expect(page.getByRole("combobox", { name: "Schlafzustand" })).toHaveValue(first);
    await place.selectOption(second);
    await expect(place).toHaveValue(second);
    await page.getByRole("combobox", { name: "Bildfarben" }).selectOption(sensor);
    await expect(page.getByText(/Ausgeschaltet/)).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    ).toBeLessThanOrEqual(0);
    await place.selectOption("");
    await expect(place).toHaveValue("");
    expect(revision).toBe(3);
  });
