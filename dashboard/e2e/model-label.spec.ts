/**
 * Libellé du modèle (spec F09 — Définitions, Q17 ; R13, R17, R18, R20, P8) : une stratégie
 * `model` sans `model_id` (famille sans champion, cas réel du dépôt au 2026-12-04) affiche
 * « aucun champion », jamais « baseline ». Variante de la fixture `m3` où `lgbm_dir5` n'a pas
 * de champion, servie par surcharge des routes.
 */
import manifestData from "../tests/fixtures/m3/manifest.json" with { type: "json" };
import overviewData from "../tests/fixtures/m3/overview.json" with { type: "json" };
import portfolioData from "../tests/fixtures/m3/portfolios/lgbm_dir5.json" with { type: "json" };
import type { ManifestFile } from "../src/types/export_manifest";
import type { OverviewFile } from "../src/types/export_overview";
import { expect, gotoRoute, test, useFixture } from "./support";

const ID = "lgbm_dir5";
const manifest = manifestData as ManifestFile;
const overview = overviewData as OverviewFile;

const noChampionManifest = {
  ...manifest,
  strategies: manifest.strategies.map((s) => (s.id === ID ? { ...s, model_id: null, sharpe_oos: null } : s)),
};
const noChampionOverview = {
  ...overview,
  latest_signals: overview.latest_signals.map((s) =>
    s.strategy_id === ID ? { ...s, model_id: null, explanation: null, sharpe_oos: null } : s,
  ),
};
const noChampionPortfolio = { ...portfolioData, model_id: null };

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
  await page.route("**/data/manifest.json*", (route) => route.fulfill({ json: noChampionManifest }));
  await page.route("**/data/overview.json*", (route) => route.fulfill({ json: noChampionOverview }));
  await page.route(`**/data/portfolios/${ID}.json*`, (route) => route.fulfill({ json: noChampionPortfolio }));
});

test("Derniers signaux : « aucun champion » pour la stratégie modèle, « baseline » pour les baselines (R13)", async ({
  page,
}) => {
  await gotoRoute(page);
  const rows = page.getByRole("region", { name: "Derniers signaux" }).locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const lgbm = rows.filter({ hasText: ID });
  expect(await lgbm.count()).toBeGreaterThan(0);
  for (let i = 0; i < (await lgbm.count()); i++) {
    await expect(lgbm.nth(i).locator(".model-id")).toHaveText("aucun champion");
  }
  const baseline = rows.filter({ hasText: "buy_hold" }).first();
  await expect(baseline.locator(".model-id")).toHaveText("baseline");
});

test("Signal du jour et détail des marqueurs : « aucun champion » (R18, R17)", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");
  const card = page
    .getByRole("region", { name: "Signal du jour" })
    .getByRole("article")
    .filter({ has: page.getByRole("heading", { name: ID }) });
  await expect(card).toContainText("Modèle aucun champion");
  await expect(card).not.toContainText("baseline");

  const markers = page.getByRole("list", { name: "Signaux affichés" }).getByRole("listitem").filter({ hasText: ID });
  expect(await markers.count()).toBeGreaterThan(0);
  for (let i = 0; i < (await markers.count()); i++) {
    await expect(markers.nth(i)).toContainText("modèle aucun champion");
  }
});

test("page Portfolio : « Modèle aucun champion » (R20)", async ({ page }) => {
  await gotoRoute(page, `#/portfolio/${ID}`);
  const facts = page.locator("dl.facts");
  await expect(facts.locator(".model-id")).toHaveText("aucun champion");
});

test("page Portfolio d'une baseline : « Modèle baseline » (R20)", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/buy_hold");
  await expect(page.locator("dl.facts .model-id")).toHaveText("baseline");
});
