/**
 * Fiche Ticker M3 (spec F09 — R18, R17, R8 ; P8) : « Signal du jour » lu dans
 * `overview.latest_signals` (Q4), contributions de l'explication en barres signées.
 */
import data from "../tests/fixtures/m3/overview.json" with { type: "json" };
import manifestData from "../tests/fixtures/m3/manifest.json" with { type: "json" };
import { formatConfidence, formatDecimal, formatPercent, formatSigned } from "../src/lib/format";
import type { ManifestFile } from "../src/types/export_manifest";
import type { OverviewFile } from "../src/types/export_overview";
import { expect, gotoRoute, test, useFixture } from "./support";

const overview = data as OverviewFile;
const manifest = manifestData as ManifestFile;
const card = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Signal du jour" });

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
});

test("AAPL : un signal par stratégie avec tous les champs P8 (R18)", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");
  const expected = overview.latest_signals.filter((s) => s.symbol === "AAPL");
  const items = card(page).getByRole("article");
  await expect(items).toHaveCount(expected.length);

  for (const s of expected) {
    const item = items.filter({ has: page.getByRole("heading", { name: s.strategy_id }) });
    await expect(item.locator("[data-action]")).toHaveText(s.action);
    await expect(item).toContainText(`Confiance ${formatConfidence(s.confidence)}`);
    await expect(item).toContainText(`Horizon ${s.horizon_days === null ? "—" : `${String(s.horizon_days)} séances`}`);
    await expect(item).toContainText(`Poids cible ${formatPercent(s.target_weight)}`);
    await expect(item).toContainText(`Modèle ${s.model_id ?? "baseline"}`);
    await expect(item).toContainText(`Sharpe OOS ${formatDecimal(s.sharpe_oos)}`);
  }
});

test("AAPL : 5 contributions signées en barres horizontales (R18, R8)", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");
  const ml = overview.latest_signals.find((s) => s.symbol === "AAPL" && s.strategy_id === "lgbm_dir5");
  const explanation = ml?.explanation ?? [];
  expect(explanation).toHaveLength(5);

  const bars = card(page).getByRole("list", { name: "Contributions à la prédiction" }).getByRole("listitem");
  await expect(bars).toHaveCount(5);
  for (const [index, c] of explanation.entries()) {
    const bar = bars.nth(index);
    await expect(bar).toContainText(c.feature);
    await expect(bar).toContainText(formatSigned(c.contribution));
    await expect(bar).toHaveAttribute("data-sign", c.contribution >= 0 ? "positive" : "negative");
  }
  const baseline = card(page).getByRole("article").filter({ has: page.getByRole("heading", { name: "buy_hold" }) });
  await expect(baseline).toContainText("Pas d'explication disponible");
});

test("NVDA : signal ML sans explication → « Pas d'explication disponible » (R18)", async ({ page }) => {
  await gotoRoute(page, "#/ticker/NVDA");
  const ml = card(page).getByRole("article").filter({ has: page.getByRole("heading", { name: "lgbm_dir5" }) });
  await expect(ml.locator("[data-action]")).toHaveText("SELL");
  await expect(ml).toContainText("Pas d'explication disponible");
  await expect(card(page).getByRole("list", { name: "Contributions à la prédiction" })).toHaveCount(0);
});

test("SPY : aucun signal pour le symbole → état vide", async ({ page }) => {
  await gotoRoute(page, "#/ticker/SPY");
  await expect(card(page)).toContainText("Aucun signal pour l'instant.");
});

test("détail des marqueurs : modèle du champion et Sharpe OOS (R17, P8)", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");
  const lgbm = manifest.strategies.find((s) => s.id === "lgbm_dir5");
  if (lgbm?.model_id == null) throw new Error("fixture m3 : champion attendu");

  const items = page.getByRole("list", { name: "Signaux affichés" }).getByRole("listitem");
  await expect(items).toHaveCount(2);
  await expect(items.first()).toContainText(`modèle ${lgbm.model_id}`);
  await expect(items.first()).toContainText(`Sharpe OOS ${formatDecimal(lgbm.sharpe_oos)}`);
});

test("la fiche charge overview.json en plus du fichier du symbole (Q4)", async ({ page }) => {
  const requested: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/data/")) requested.push(new URL(request.url()).pathname);
  });
  await gotoRoute(page, "#/ticker/AAPL");
  await expect(card(page).getByRole("article").first()).toBeVisible();
  expect(requested.sort()).toEqual(["/data/manifest.json", "/data/overview.json", "/data/tickers/AAPL.json"]);
});
