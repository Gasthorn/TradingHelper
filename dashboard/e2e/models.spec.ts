/**
 * Page Models (spec F09 — R21, R8 ; P3, Q12, Q13). Valeurs attendues lues dans la fixture `m3` ;
 * boîtes à moustaches en SVG, vérifiées dans le DOM.
 */
import data from "../tests/fixtures/m3/models.json" with { type: "json" };
import { formatConfidence, formatDate, formatDecimal, formatPercent, METRIC_LABELS } from "../src/lib/format";
import { boxMetrics, boxPoints, oosRows } from "../src/lib/models";
import type { ModelsFile } from "../src/types/export_models";
import { expect, gotoRoute, test, useFixture } from "./support";

const models = data as unknown as ModelsFile;
const ROWS = oosRows(models);
const oos = (page: import("@playwright/test").Page) =>
  page.getByRole("table", { name: "Classement hors échantillon" }).locator("tbody tr");

test.describe("fixture m3", () => {
  test.beforeEach(async ({ page }) => {
    await useFixture(page, "m3");
    await gotoRoute(page, "#/models");
  });

  test("classement OOS : modèles puis les 4 baselines, statut et période (R21, P3, Q12)", async ({ page }) => {
    expect(ROWS.filter((r) => r.kind === "baseline")).toHaveLength(4);
    expect(ROWS.map((r) => r.status)).toContain("champion");
    expect(ROWS.map((r) => r.status)).toContain("candidate");
    await expect(oos(page)).toHaveCount(ROWS.length);

    for (const [index, r] of ROWS.entries()) {
      const tr = oos(page).nth(index);
      await expect(tr.locator("th")).toHaveText(r.id);
      await expect(tr.locator(".badge")).toHaveText(r.kind === "model" ? "modèle" : "baseline");
      if (r.status !== null) await expect(tr).toContainText(r.status === "champion" ? "champion" : "candidat");
      await expect(tr.locator("[data-col=sharpe]")).toHaveText(formatDecimal(r.sharpe));
      await expect(tr.locator("[data-col=cagr]")).toHaveText(formatPercent(r.cagr));
      await expect(tr.locator("[data-col=max_drawdown]")).toHaveText(formatPercent(r.maxDrawdown));
      await expect(tr.locator("[data-col=random_percentile]")).toHaveText(formatConfidence(r.randomPercentile));
      await expect(tr).toContainText(`${formatDate(r.period[0])} → ${formatDate(r.period[1])}`);
    }
    await expect(page.getByText(/ne portent pas sur la même période/)).toBeVisible();
  });

  test("une boîte à moustaches par métrique, avec ses 5 repères (R21, Q13)", async ({ page }) => {
    const metrics = boxMetrics(models);
    const boxes = page.locator("figure.boxplot");
    await expect(boxes).toHaveCount(metrics.length);
    for (const [index, metric] of metrics.entries()) {
      const box = boxes.nth(index);
      await expect(box).toHaveAttribute("data-metric", metric);
      await expect(box.locator("figcaption")).toContainText(METRIC_LABELS[metric]);
      await expect(box.locator("svg title").first()).toContainText(METRIC_LABELS[metric]);
      await expect(box.locator("[data-mark]")).toHaveCount(5);
    }
    await expect(page.getByText(`${String(models.reference?.random.n_seeds)} random traders`)).toBeVisible();
  });

  test("position de chaque stratégie sur la boîte, baselines et modèles de formes distinctes (R21, P3)", async ({ page }) => {
    const box = page.locator('figure.boxplot[data-metric="sharpe"]');
    const points = boxPoints(models, "sharpe");
    await expect(box.locator("[data-strategy]")).toHaveCount(points.length);
    for (const p of points) {
      const point = box.locator(`[data-strategy="${p.id}"]`);
      await expect(point).toHaveAttribute("data-kind", p.kind);
      await expect(point.locator(p.kind === "model" ? "circle" : "rect")).toHaveCount(1);
      await expect(point.locator("title")).toHaveText(`${p.id} : ${formatDecimal(p.value)}`);
    }
  });
});

test("fixture m1 : aucun modèle ni référence → état vide", async ({ page }) => {
  await useFixture(page, "m1");
  await gotoRoute(page, "#/models");
  await expect(page.getByText("Aucun modèle ni backtest de référence pour l'instant.")).toBeVisible();
  await expect(page.locator("figure.boxplot")).toHaveCount(0);
});
