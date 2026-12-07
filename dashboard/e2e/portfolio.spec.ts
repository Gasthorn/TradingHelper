/**
 * Page d'un portefeuille (spec F09 — R20, R1, R3, R4). Valeurs attendues lues dans la fixture
 * `m3` ; graphique lu via ses attributs `data-*`.
 */
import lgbmData from "../tests/fixtures/m3/portfolios/lgbm_dir5.json" with { type: "json" };
import { formatAmount, formatDate, formatPercent } from "../src/lib/format";
import type { PortfolioExportFile } from "../src/types/export_portfolio";
import { expect, failFile, gotoRoute, test, useFixture } from "./support";

const lgbm = lgbmData as PortfolioExportFile;
const chart = (page: import("@playwright/test").Page) => page.getByTestId("portfolio-chart");
const table = (page: import("@playwright/test").Page, name: string) =>
  page.getByRole("table", { name, exact: true }).locator("tbody tr");

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
});

test("en-tête : modèle, création et date des données", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/lgbm_dir5");
  await expect(page.getByRole("heading", { level: 1, name: "Portefeuille lgbm_dir5" })).toBeVisible();
  const facts = page.getByRole("definition");
  await expect(facts.filter({ hasText: lgbm.model_id ?? "—" })).toHaveCount(1);
  await expect(page.locator("main")).toContainText(formatDate(lgbm.inception));
  await expect(page.locator("main")).toContainText(formatDate(lgbm.as_of));
});

test("equity en montants avec le changement de modèle annoté à sa date (R20)", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/lgbm_dir5");
  await expect(chart(page)).toHaveAttribute("data-series", "lgbm_dir5");
  await expect(chart(page)).toHaveAttribute("data-switches", "1");

  const switches = lgbm.events.filter((e) => e.type === "model_switch");
  const rows = table(page, "Changements de modèle");
  await expect(rows).toHaveCount(switches.length);
  for (const [index, e] of switches.entries()) {
    await expect(rows.nth(index)).toContainText(formatDate(e.date));
    await expect(rows.nth(index)).toContainText(`${e.from_model_id ?? "—"} → ${e.to_model_id ?? "—"}`);
  }
});

test("répartition : positions puis cash, total à 100 % (R20, Q16)", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/lgbm_dir5");
  const rows = table(page, "Répartition actuelle");
  await expect(rows).toHaveCount(lgbm.positions.length + 1);
  for (const [index, p] of lgbm.positions.entries()) {
    await expect(rows.nth(index)).toContainText(p.symbol);
    await expect(rows.nth(index)).toContainText(formatAmount(p.value));
    await expect(rows.nth(index)).toContainText(formatPercent(p.weight));
  }
  await expect(rows.last()).toContainText("Cash");
  await expect(rows.last()).toContainText(formatAmount(lgbm.cash));

  const total = page.getByRole("table", { name: "Répartition actuelle", exact: true }).locator("tfoot");
  const text = (await total.textContent()) ?? "";
  const percent = Number(/(\d+,\d+)\s*%/.exec(text)?.[1]?.replace(",", "."));
  expect(Math.abs(percent - 100)).toBeLessThanOrEqual(0.1);
  await expect(page.getByTestId("allocation-bar").locator("[data-weight]")).toHaveCount(lgbm.positions.length + 1);
});

test("journal des trades par date décroissante, tronqué et annoncé (R20)", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/lgbm_dir5");
  const rows = table(page, "Journal des trades");
  await expect(rows).toHaveCount(lgbm.trades.length);
  await expect(page.getByText(`250 derniers trades sur ${String(lgbm.trades_total)}`)).toBeVisible();

  const dates = await rows.locator("[data-date]").evaluateAll((cells) => cells.map((c) => c.getAttribute("data-date") ?? ""));
  expect(dates).toHaveLength(lgbm.trades.length);
  expect(dates).toEqual([...dates].sort().reverse());
});

test("journal complet : aucune mention de troncature", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/sma_cross");
  await expect(table(page, "Journal des trades").first()).toBeVisible();
  await expect(page.getByText(/derniers trades sur/)).toHaveCount(0);
});

test("ordres en attente listés s'il y en a", async ({ page }) => {
  const pending = [{ decided_on: "2026-11-23", symbol: "NVDA", side: "SELL", qty: 3, reason: "signal p=0.29" }];
  await page.route("**/data/portfolios/lgbm_dir5.json*", (route) =>
    route.fulfill({ json: { ...lgbm, pending_orders: pending } }),
  );
  await gotoRoute(page, "#/portfolio/lgbm_dir5");
  const rows = table(page, "Ordres en attente");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("NVDA");
  await expect(rows.first()).toContainText("SELL");
});

test("sans séance : état vide, sans graphique", async ({ page }) => {
  await gotoRoute(page, "#/portfolio/buy_hold_spy");
  await expect(page.getByRole("heading", { level: 1, name: "Portefeuille buy_hold_spy" })).toBeVisible();
  await expect(page.getByText("Pas encore de séance simulée.")).toBeVisible();
  await expect(chart(page)).toHaveCount(0);
});

test("fichier absent : message nommant le fichier (R3)", async ({ page, consoleErrors }) => {
  consoleErrors.allow(/404/);
  await failFile(page, "portfolios/sma_cross.json", "missing");
  await gotoRoute(page, "#/portfolio/sma_cross");
  await expect(page.getByRole("alert")).toContainText("data/portfolios/sma_cross.json");
});

test("identifiant inconnu : « Page introuvable » sans requête de portefeuille (R1)", async ({ page }) => {
  const requested: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/data/portfolios/")) requested.push(request.url());
  });
  await gotoRoute(page, "#/portfolio/inconnu");
  await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toBeVisible();
  expect(requested).toEqual([]);
});
