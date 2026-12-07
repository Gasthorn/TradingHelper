/**
 * Page Portfolios (spec F09 — R19, R7, R2 ; P3). Graphique canvas lu via ses attributs `data-*`
 * (décision 3 du plan M1). Valeurs attendues lues dans la fixture `m3`.
 */
import manifestData from "../tests/fixtures/m3/manifest.json" with { type: "json" };
import type { ManifestFile } from "../src/types/export_manifest";
import { expect, gotoRoute, test, useFixture } from "./support";

const manifest = manifestData as ManifestFile;
/** Stratégies ayant au moins une séance dans la fixture (buy_hold_spy n'en a pas). */
const WITH_SESSION = manifest.strategies.filter((s) => s.id !== "buy_hold_spy");
const chart = (page: import("@playwright/test").Page) => page.getByTestId("equity-chart");

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m3");
  await gotoRoute(page, "#/portfolios");
});

test.describe("graphique des equity (R19)", () => {
  test("une courbe par stratégie ayant une séance, chacune à 100 au premier point", async ({ page }) => {
    await expect(chart(page)).toHaveAttribute("data-series", WITH_SESSION.map((s) => s.id).join(","));
    await expect(chart(page)).toHaveAttribute("data-first-values", WITH_SESSION.map(() => "100").join(","));
  });

  test("baselines en tirets, modèles en trait plein (P3)", async ({ page }) => {
    const styles = WITH_SESSION.map((s) => (s.kind === "baseline" ? "dashed" : "solid")).join(",");
    await expect(chart(page)).toHaveAttribute("data-styles", styles);
    expect(styles).toContain("solid");
    expect(styles).toContain("dashed");
  });

  test("second panneau : drawdown de chaque stratégie", async ({ page }) => {
    await expect(chart(page)).toHaveAttribute("data-lower-series", WITH_SESSION.map((s) => s.id).join(","));
    await expect(chart(page)).toHaveAttribute("data-panes", "2");
  });

  test("le changement de thème recolore le graphique sans le recréer (R7)", async ({ page }) => {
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
