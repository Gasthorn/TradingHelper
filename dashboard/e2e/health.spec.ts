/**
 * Page Health (spec F09 — R22, R6, R4). Fixture `m3` : tickers à jour au lundi 23/11/2026,
 * deux runs (23/11 complet, 20/11 sans `validate` ni `paper`), 100 avertissements affichés et
 * 30 tronqués. Horloge figée en heure de New York.
 */
import data from "../tests/fixtures/m3/health.json" with { type: "json" };
import { stepStatus } from "../src/lib/health";
import type { HealthFile } from "../src/types/export_health";
import { expect, freezeClock, gotoRoute, test, useFixture } from "./support";

const health = data as unknown as HealthFile;
type Page = import("@playwright/test").Page;

const freshness = (page: Page) => page.getByRole("table", { name: "Fraîcheur par ticker" }).locator("tbody tr");
const runs = (page: Page) => page.getByRole("table", { name: "Derniers runs" }).locator("tbody tr");
const warnings = (page: Page) => page.getByRole("table", { name: "Avertissements qualité" }).locator("tbody tr");

async function open(page: Page, instant: string, fixture: "m3" | "empty" = "m3") {
  await freezeClock(page, instant);
  await useFixture(page, fixture);
  await gotoRoute(page, "#/health");
}

test.describe("fraîcheur par ticker (R22, R6)", () => {
  test("S' + 3 séances : tous les tickers à jour", async ({ page }) => {
    // Vendredi 27 → S' = jeudi 26 → 24, 25, 26.
    await open(page, "2026-11-27T12:00:00-05:00");
    await expect(freshness(page)).toHaveCount(health.tickers.length);
    for (const [i, t] of health.tickers.entries()) {
      const row = freshness(page).nth(i);
      await expect(row.locator("th")).toHaveText(t.symbol);
      await expect(row).toContainText("23/11/2026");
      await expect(row).toContainText("3 séances");
      await expect(row).toContainText("À jour");
    }
    await expect(page.getByRole("table", { name: "Fraîcheur par ticker" })).not.toContainText("Périmé");
  });

  test("S' + 4 séances : tous les tickers périmés (texte, pas seulement la couleur)", async ({ page }) => {
    // Lundi 30 → S' = vendredi 27 → 24, 25, 26, 27 (valeurs exportées ignorées : recalcul).
    await open(page, "2026-11-30T12:00:00-05:00");
    for (let i = 0; i < health.tickers.length; i++) {
      await expect(freshness(page).nth(i)).toContainText("4 séances");
      await expect(freshness(page).nth(i)).toContainText("Périmé");
    }
  });

  test("fixture empty : date et retard « — », périmé ; états vides (R4)", async ({ page }) => {
    const errors: Error[] = [];
    page.on("pageerror", (e) => errors.push(e));
    await open(page, "2026-11-27T12:00:00-05:00", "empty");
    await expect(freshness(page)).toHaveCount(4);
    const cells = freshness(page).first().locator("td");
    await expect(cells.nth(0)).toHaveText("—");
    await expect(cells.nth(1)).toHaveText("—");
    await expect(cells.nth(2)).toHaveText("Périmé");
    await expect(page.getByText("Aucun run enregistré pour l'instant.")).toBeVisible();
    await expect(page.getByText("Aucun avertissement qualité.")).toBeVisible();
    expect(errors).toEqual([]);
  });
});

test.describe("runs et avertissements (R22)", () => {
  test.beforeEach(async ({ page }) => {
    await open(page, "2026-11-24T12:00:00-05:00");
  });

  test("une ligne par séance, une cellule par étape avec statut et compteurs", async ({ page }) => {
    await expect(runs(page)).toHaveCount(health.runs.length);
    const headers = page.getByRole("table", { name: "Derniers runs" }).locator("thead th");
    await expect(headers).toHaveText(["Séance", "Ingestion", "Validation", "Paper trading"]);
    const [first] = health.runs;
    if (first === undefined) throw new Error("fixture m3 : un run attendu");
    const cells = runs(page).first().locator("td");
    await expect(runs(page).first().locator("th")).toHaveText("23/11/2026");
    for (const [i, step] of (["ingest", "validate", "paper"] as const).entries()) {
      const s = stepStatus(first, step);
      if (s.kind === "absent") throw new Error(`fixture m3 : étape ${step} attendue`);
      await expect(cells.nth(i)).toContainText("Réussi (code 0)");
      await expect(cells.nth(i)).toContainText(s.summary);
    }
    await expect(cells.nth(0)).toContainText("historique réécrit : AAPL");
    await expect(cells.nth(2)).toContainText("signaux du 23/11/2026");
  });

  test("section absente → « — »", async ({ page }) => {
    const cells = runs(page).nth(1).locator("td");
    await expect(runs(page).nth(1).locator("th")).toHaveText("20/11/2026");
    await expect(cells.nth(0)).toContainText("Réussi (code 0)");
    await expect(cells.nth(1)).toHaveText("—");
    await expect(cells.nth(2)).toHaveText("—");
  });

  test("avertissements listés et « 30 avertissements non affichés »", async ({ page }) => {
    await expect(warnings(page)).toHaveCount(health.quality_warnings.length);
    await expect(warnings(page).first()).toContainText("AAPL");
    await expect(warnings(page).first()).toContainText("Variation forte");
    await expect(warnings(page).first()).toContainText("02/01/2026");
    await expect(page.getByText("30 avertissements non affichés")).toBeVisible();
  });
});

test("étape en échec : « Échec (code 1) » en texte", async ({ page }) => {
  const [first, ...rest] = health.runs;
  if (first === undefined || first.paper === null) throw new Error("fixture m3 : section paper attendue");
  const failed = {
    ...health,
    runs: [{ ...first, paper: { ...first.paper, exit_code: 1, failed: ["sma_cross"] } }, ...rest],
  };
  await freezeClock(page, "2026-11-24T12:00:00-05:00");
  await useFixture(page, "m3");
  await page.route("**/data/health.json*", (route) => route.fulfill({ json: failed }));
  await gotoRoute(page, "#/health");
  const paper = runs(page).first().locator("td").nth(2);
  await expect(paper).toContainText("Échec (code 1)");
  await expect(paper).toContainText("en échec : sma_cross");
});
