/**
 * Page Portfolios (spec F09 — R19, R7, R2 ; P3). Graphique canvas lu via ses attributs `data-*`
 * (décision 3 du plan M1). Valeurs attendues lues dans la fixture `m3`.
 */
import buyHold from "../tests/fixtures/m3/portfolios/buy_hold.json" with { type: "json" };
import lgbm from "../tests/fixtures/m3/portfolios/lgbm_dir5.json" with { type: "json" };
import random42 from "../tests/fixtures/m3/portfolios/random_s42.json" with { type: "json" };
import smaCross from "../tests/fixtures/m3/portfolios/sma_cross.json" with { type: "json" };
import manifestData from "../tests/fixtures/m3/manifest.json" with { type: "json" };
import { METRIC_LABELS, METRIC_NAMES, formatDate, formatMetric } from "../src/lib/format";
import type { ManifestFile } from "../src/types/export_manifest";
import type { PortfolioExportFile } from "../src/types/export_portfolio";
import { expect, failFile, gotoRoute, test, useFixture } from "./support";

const manifest = manifestData as ManifestFile;
/** Stratégies ayant au moins une séance dans la fixture (buy_hold_spy n'en a pas). */
const WITH_SESSION = manifest.strategies.filter((s) => s.id !== "buy_hold_spy");
const chart = (page: import("@playwright/test").Page) => page.getByTestId("equity-chart");
const metricsRows = (page: import("@playwright/test").Page) =>
  page.getByRole("table", { name: "Métriques live" }).locator("tbody tr");

const PORTFOLIOS = new Map<string, PortfolioExportFile>(
  [buyHold, lgbm, random42, smaCross].map((p) => [p.strategy_id, p as PortfolioExportFile]),
);

function portfolio(id: string): PortfolioExportFile {
  const file = PORTFOLIOS.get(id);
  if (file === undefined) throw new Error(`fixture m3 : portfolios/${id}.json non importé`);
  return file;
}

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
});

/** Ouvre la page sur `m3` (les tests qui changent les données naviguent eux-mêmes ensuite). */
const open = (page: import("@playwright/test").Page) => gotoRoute(page, "#/portfolios");

test.describe("graphique des equity (R19)", () => {
  test("une courbe par stratégie ayant une séance, chacune à 100 au premier point", async ({ page }) => {
    await open(page);
    await expect(chart(page)).toHaveAttribute("data-series", WITH_SESSION.map((s) => s.id).join(","));
    await expect(chart(page)).toHaveAttribute("data-first-values", WITH_SESSION.map(() => "100").join(","));
  });

  test("baselines en tirets, modèles en trait plein (P3)", async ({ page }) => {
    await open(page);
    const styles = WITH_SESSION.map((s) => (s.kind === "baseline" ? "dashed" : "solid")).join(",");
    await expect(chart(page)).toHaveAttribute("data-styles", styles);
    expect(styles).toContain("solid");
    expect(styles).toContain("dashed");
  });

  test("second panneau : drawdown de chaque stratégie", async ({ page }) => {
    await open(page);
    await expect(chart(page)).toHaveAttribute("data-lower-series", WITH_SESSION.map((s) => s.id).join(","));
    await expect(chart(page)).toHaveAttribute("data-panes", "2");
  });

  test("le changement de thème recolore le graphique sans le recréer (R7)", async ({ page }) => {
    await open(page);
    await expect(chart(page)).toHaveAttribute("data-series", /,/);
    await expect(chart(page)).toHaveAttribute("data-theme", "light");
    const chartId = await chart(page).getAttribute("data-chart-id");

    const toggle = page.getByRole("button", { name: /Thème/ });
    await toggle.click(); // clair
    await toggle.click(); // sombre
    await expect(chart(page)).toHaveAttribute("data-theme", "dark");
    expect(await chart(page).getAttribute("data-chart-id")).toBe(chartId);
    await expect(chart(page)).toHaveAttribute("data-series", /,/);
  });
});

test.describe("métriques live (R19, P2)", () => {
  test("une ligne par stratégie du manifest, baselines marquées, lien vers le portefeuille", async ({ page }) => {
    await open(page);
    await expect(metricsRows(page)).toHaveCount(manifest.strategies.length);
    for (const [index, s] of manifest.strategies.entries()) {
      const row = metricsRows(page).nth(index);
      await expect(row.getByRole("link", { name: s.id, exact: true })).toHaveAttribute("href", `#/portfolio/${s.id}`);
      await expect(row.locator(".badge")).toHaveText(s.kind === "model" ? "modèle" : "baseline");
    }
  });

  test("chaque métrique est celle du fichier exporté, formatée, sans recalcul", async ({ page }) => {
    await open(page);
    const headers = page.getByRole("table", { name: "Métriques live" }).locator("thead th");
    await expect(headers).toHaveText(["Stratégie", "Type", "Au", ...METRIC_NAMES.map((name) => METRIC_LABELS[name])]);

    for (const s of WITH_SESSION) {
      const file = portfolio(s.id);
      const row = metricsRows(page).filter({ has: page.getByRole("link", { name: s.id, exact: true }) });
      await expect(row.locator("[data-metric]")).toHaveText(METRIC_NAMES.map((name) => formatMetric(name, file.metrics[name])));
      await expect(row).toContainText(formatDate(file.as_of));
    }
  });

  test("une stratégie sans séance est signalée « Pas encore de séance »", async ({ page }) => {
    await open(page);
    const row = metricsRows(page).filter({ has: page.getByRole("link", { name: "buy_hold_spy", exact: true }) });
    await expect(row).toContainText("Pas encore de séance");
    await expect(page.getByRole("list", { name: "Légende des courbes" })).toContainText("buy_hold_spy : pas encore de séance");
  });

  test("légende textuelle : style de trait de chaque courbe (R8, P3)", async ({ page }) => {
    await open(page);
    const legend = page.getByRole("list", { name: "Légende des courbes" }).getByRole("listitem");
    await expect(legend).toHaveCount(manifest.strategies.length);
    await expect(legend.filter({ hasText: "lgbm_dir5" })).toContainText("trait plein");
    await expect(legend.filter({ hasText: "sma_cross" })).toContainText("tirets");
  });
});

test.describe("erreurs et états vides (R3, R4, P7)", () => {
  test("un portefeuille illisible : message nommant le fichier, le reste de la page affiché", async ({ page, consoleErrors }) => {
    consoleErrors.allow(/404/);
    await failFile(page, "portfolios/random_s42.json", "missing");
    await gotoRoute(page, "#/portfolios");

    await expect(page.getByRole("alert")).toContainText("data/portfolios/random_s42.json");
    await expect(chart(page)).toHaveAttribute("data-series", WITH_SESSION.filter((s) => s.id !== "random_s42").map((s) => s.id).join(","));
    await expect(metricsRows(page)).toHaveCount(manifest.strategies.length - 1);
  });

  test("fixture m1 : aucune stratégie suivie", async ({ page }) => {
    await useFixture(page, "m1");
    await gotoRoute(page, "#/portfolios");
    await expect(page.getByText("Aucune stratégie suivie pour l'instant.")).toBeVisible();
    await expect(chart(page)).toHaveCount(0);
  });
});
