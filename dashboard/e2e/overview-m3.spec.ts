/**
 * Overview M3 (spec F09 — R13, R4, R8 ; P3, P8) : indicateurs, classement, derniers signaux.
 * Valeurs attendues lues dans la fixture `m3`.
 */
import data from "../tests/fixtures/m3/overview.json" with { type: "json" };
import { formatAmount, formatConfidence, formatDecimal } from "../src/lib/format";
import { orderRows } from "../src/lib/leaderboard";
import type { OverviewFile } from "../src/types/export_overview";
import { expect, gotoRoute, test, useFixture } from "./support";

const overview = data as OverviewFile;

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
  await gotoRoute(page);
});

const BASELINES = overview.leaderboard.filter((r) => r.kind === "baseline").map((r) => r.strategy_id);
const leaderboard = (page: import("@playwright/test").Page) =>
  page.getByRole("table", { name: "Classement des stratégies" }).locator("tbody tr");
const signals = (page: import("@playwright/test").Page) =>
  page.getByRole("table", { name: "Derniers signaux" }).locator("tbody tr");

test("indicateurs : meilleure stratégie sur 30 jours et equity de chaque stratégie (R13)", async ({ page }) => {
  const kpis = page.getByRole("region", { name: "Indicateurs clés" });
  const best = overview.kpis.best_strategy_30d;
  if (best === null) throw new Error("fixture m3 : best_strategy_30d attendu");

  await expect(kpis.getByRole("link", { name: best })).toHaveAttribute("href", `#/portfolio/${best}`);
  for (const row of overview.leaderboard) {
    await expect(kpis.getByTestId(`kpi-equity-${row.strategy_id}`)).toHaveText(formatAmount(row.equity));
  }
});

test("classement : modèles puis baselines, toutes présentes et marquées (R13, P3)", async ({ page }) => {
  expect(BASELINES).toHaveLength(4);
  const ordered = orderRows(overview.leaderboard);
  await expect(leaderboard(page)).toHaveCount(ordered.length);

  for (const [index, row] of ordered.entries()) {
    const tr = leaderboard(page).nth(index);
    await expect(tr.getByRole("link", { name: row.strategy_id })).toHaveAttribute("href", `#/portfolio/${row.strategy_id}`);
    await expect(tr.locator(".badge")).toHaveText(row.kind === "model" ? "modèle" : "baseline");
    await expect(tr).toContainText(formatAmount(row.equity));
    await expect(tr).toContainText(formatDecimal(row.sharpe_oos));
  }
});

test("une ligne du classement mène au portefeuille", async ({ page }) => {
  await leaderboard(page).getByRole("link", { name: "sma_cross" }).click();
  await expect(page).toHaveURL(/#\/portfolio\/sma_cross$/);
  await expect(page.getByRole("heading", { level: 1, name: "Portefeuille sma_cross" })).toBeVisible();
});

test("chaque signal affiche action, confiance, stratégie, modèle et Sharpe OOS (R13, P8)", async ({ page }) => {
  await expect(signals(page)).toHaveCount(overview.latest_signals.length);
  for (const [index, s] of overview.latest_signals.entries()) {
    const tr = signals(page).nth(index);
    await expect(tr.getByRole("link", { name: s.symbol, exact: true })).toBeVisible();
    await expect(tr.locator("[data-action]")).toHaveText(s.action);
    await expect(tr).toContainText(formatConfidence(s.confidence));
    await expect(tr).toContainText(s.strategy_id);
    await expect(tr).toContainText(s.model_id ?? "baseline");
    await expect(tr).toContainText(formatDecimal(s.sharpe_oos));
  }
});

test("filtres stratégie, action et symbole, seuls et combinés (R13)", async ({ page }) => {
  const strategy = page.getByLabel("Stratégie", { exact: true });
  const action = page.getByLabel("Action", { exact: true });
  const symbol = page.getByLabel("Symbole", { exact: true });

  await strategy.selectOption("lgbm_dir5");
  await expect(signals(page)).toHaveCount(3);
  await action.selectOption("BUY");
  await expect(signals(page)).toHaveCount(1);
  await expect(signals(page).first()).toContainText("AAPL");
  await symbol.selectOption("NVDA");
  await expect(signals(page)).toHaveCount(0);
  await expect(page.getByText("Aucun signal pour ces filtres.")).toBeVisible();

  await strategy.selectOption("");
  await expect(signals(page)).toHaveCount(1); // random_s42 BUY NVDA
  await action.selectOption("");
  await symbol.selectOption("");
  await expect(signals(page)).toHaveCount(overview.latest_signals.length);
});

test("les filtres s'utilisent au clavier (R8)", async ({ page }) => {
  const action = page.getByLabel("Action", { exact: true });
  await action.focus();
  await expect(action).toBeFocused();
  await action.press("ArrowDown"); // première option après « Toutes »
  await expect(signals(page).locator("[data-action]").first()).toHaveText("BUY");
});

test("aucune requête de portefeuille ni de ticker depuis l'Overview (R2)", async ({ page }) => {
  const requested: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  await page.reload();
  await expect(leaderboard(page)).toHaveCount(overview.leaderboard.length);
  expect(requested.filter((url) => /\/data\/(tickers|portfolios)\//.test(url))).toEqual([]);
});
