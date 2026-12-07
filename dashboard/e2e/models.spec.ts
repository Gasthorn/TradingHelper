/**
 * Page Models (spec F09 — R21, R8 ; P3, Q12, Q13). Valeurs attendues lues dans la fixture `m3` ;
 * boîtes à moustaches en SVG, vérifiées dans le DOM.
 */
import data from "../tests/fixtures/m3/models.json" with { type: "json" };
import { formatConfidence, formatCount, formatDate, formatDecimal, formatPercent, METRIC_LABELS } from "../src/lib/format";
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

test.describe("model cards et calibration (R21, §5)", () => {
  const family = models.families[0];
  if (family === undefined) throw new Error("fixture m3 : une famille attendue");
  const cards = (page: import("@playwright/test").Page) => page.locator("article.model-card");

  test.beforeEach(async ({ page }) => {
    await useFixture(page, "m3");
  });

  test("une card par modèle non supprimé, avec les champs du contrat", async ({ page }) => {
    await gotoRoute(page, "#/models");
    await expect(cards(page)).toHaveCount(family.models.length);
    for (const m of family.models) {
      const c = m.card;
      const card = cards(page).filter({ has: page.getByRole("heading", { name: c.model_id }) });
      await expect(card).toContainText(m.status === "champion" ? "champion" : "candidat");
      await expect(card).toContainText(c.family);
      await expect(card).toContainText(`Séance ${formatDate(c.session)}`);
      await expect(card).toContainText(`${formatDate(String(c.train_period[0]))} → ${formatDate(String(c.train_period[1]))}`);
      await expect(card).toContainText(`${formatDate(String(c.oos_period[0]))} → ${formatDate(String(c.oos_period[1]))}`);
      await expect(card).toContainText(`AUC ${formatDecimal(c.metrics_oos.ml.auc)}`);
      await expect(card).toContainText(`${formatCount(c.metrics_oos.ml.n_predictions)} prédictions`);
      await expect(card).toContainText(`Sharpe ${formatDecimal(c.metrics_oos.financial.sharpe ?? null)}`);
      await expect(card).toContainText(`horizon ${String(c.params.h)} séances`);
      await expect(card.getByText(c.data_hash)).toBeAttached();
    }
  });

  test("segments et features repliés dans des <details>", async ({ page }) => {
    await gotoRoute(page, "#/models");
    const c = family.models[0]?.card;
    if (c === undefined) throw new Error("fixture m3 : un modèle attendu");
    const card = cards(page).filter({ has: page.getByRole("heading", { name: c.model_id }) });
    const segments = card.locator("details", { hasText: `Segments walk-forward (${String(c.segments.length)})` });
    const features = card.locator("details", { hasText: `Features (${String(c.features.length)})` });
    await expect(segments).not.toHaveAttribute("open", "");
    await expect(segments.locator("tbody tr")).toHaveCount(c.segments.length);
    await features.locator("summary").click();
    await expect(features).toHaveAttribute("open", "");
    await expect(features.getByRole("listitem")).toHaveCount(c.features.length);
  });

  test("calibration : diagonale de référence et un point par classe", async ({ page }) => {
    await gotoRoute(page, "#/models");
    for (const m of family.models) {
      const card = cards(page).filter({ has: page.getByRole("heading", { name: m.card.model_id }) });
      const chart = card.locator("figure.calibration");
      await expect(chart.locator("[data-role=diagonal]")).toHaveCount(1);
      await expect(chart.locator("[data-bin]")).toHaveCount(m.card.metrics_oos.calibration.length);
      await expect(chart.locator("svg")).toHaveAttribute("aria-label", /Calibration/);
    }
  });

  test("famille sans champion : mention « Pas de champion »", async ({ page }) => {
    const noChampion = {
      ...models,
      families: models.families.map((f) => ({
        ...f,
        champion: null,
        models: f.models.map((m) => ({ ...m, status: "candidate" })),
      })),
    };
    await page.route("**/data/models.json*", (route) => route.fulfill({ json: noChampion }));
    await gotoRoute(page, "#/models");
    await expect(page.getByRole("region", { name: `Famille ${family.family}` })).toContainText("Pas de champion");
  });
});

test("fixture m1 : aucun modèle ni référence → état vide", async ({ page }) => {
  await useFixture(page, "m1");
  await gotoRoute(page, "#/models");
  await expect(page.getByText("Aucun modèle ni backtest de référence pour l'instant.")).toBeVisible();
  await expect(page.locator("figure.boxplot")).toHaveCount(0);
});
