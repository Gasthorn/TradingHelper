import { describe, expect, it } from "vitest";

import type { ExportModel, ModelCard, ModelsFile, PercentileSummary } from "../types/export_models";
import { boxMetrics, boxPoints, boxScale, calibrationPoints, oosRows, toX } from "./models";

const BOX: PercentileSummary = { p5: -0.4, p25: 0.1, p50: 0.3, p75: 0.6, p95: 1.0 };
const NULL_BOX: PercentileSummary = { p5: null, p25: null, p50: null, p75: null, p95: null };

function card(modelId: string, sharpe: number | null, calibration: ModelCard["metrics_oos"]["calibration"]): ModelCard {
  return {
    model_id: modelId,
    family: "lgbm_dir5",
    oos_period: ["2015-01-02", "2026-10-30"],
    metrics_oos: { financial: { sharpe, cagr: 0.08, max_drawdown: -0.25 }, calibration },
  } as unknown as ModelCard; // champs non lus par models.ts omis
}

function model(status: ExportModel["status"], modelId: string, sharpe: number | null, percentile: number | null): ExportModel {
  return {
    status,
    promotion: percentile === null ? null : ({ random_percentile: percentile } as ExportModel["promotion"]),
    card: card(modelId, sharpe, [{ p_mean: 0.4, observed: 0.45, n: 10 }]),
  };
}

function file(overrides: Partial<ModelsFile> = {}): ModelsFile {
  return {
    schema_version: 1,
    ranking_metric: "sharpe",
    reference: {
      period: ["2026-07-01", "2026-12-04"],
      generated_at: "2026-12-04T23:00:00Z",
      baselines: [
        { strategy_id: "sma_cross", type: "sma_cross", seed: null, metrics: { sharpe: 1.17, cagr: 0.12, max_drawdown: -0.1 }, random_percentile: 0.97 },
        { strategy_id: "buy_hold", type: "buy_hold", seed: null, metrics: { sharpe: 0.91, cagr: null }, random_percentile: null },
      ],
      random: {
        p_trade: 0.1,
        n_seeds: 100,
        percentiles: { cagr: BOX, sharpe: BOX, total_return: BOX, hit_rate: NULL_BOX, beta: { ...BOX, p95: null } },
      },
    },
    families: [
      {
        family: "lgbm_dir5",
        champion: "lgbm_dir5_20261030_ab12cd",
        models: [model("champion", "lgbm_dir5_20261030_ab12cd", 0.81, 0.93), model("candidate", "lgbm_dir5_20261120_0f0f0f", 2.5, null)],
      },
    ],
    ...overrides,
  };
}

describe("oosRows (R21, P3, Q12)", () => {
  it("liste les modèles puis les baselines de la référence (orderRows), avec statut et période", () => {
    expect(oosRows(file())).toEqual([
      { id: "lgbm_dir5_20261030_ab12cd", kind: "model", status: "champion", sharpe: 0.81, cagr: 0.08, maxDrawdown: -0.25, randomPercentile: 0.93, period: ["2015-01-02", "2026-10-30"] },
      { id: "lgbm_dir5_20261120_0f0f0f", kind: "model", status: "candidate", sharpe: 2.5, cagr: 0.08, maxDrawdown: -0.25, randomPercentile: null, period: ["2015-01-02", "2026-10-30"] },
      { id: "buy_hold", kind: "baseline", status: null, sharpe: 0.91, cagr: null, maxDrawdown: null, randomPercentile: null, period: ["2026-07-01", "2026-12-04"] },
      { id: "sma_cross", kind: "baseline", status: null, sharpe: 1.17, cagr: 0.12, maxDrawdown: -0.1, randomPercentile: 0.97, period: ["2026-07-01", "2026-12-04"] },
    ]);
  });

  it("sans référence : modèles seuls ; sans famille : baselines seules", () => {
    expect(oosRows(file({ reference: null })).map((r) => r.kind)).toEqual(["model", "model"]);
    expect(oosRows(file({ families: [] })).map((r) => r.kind)).toEqual(["baseline", "baseline"]);
  });
});

describe("boxMetrics (R21, Q13)", () => {
  it("garde les métriques aux cinq percentiles non nuls, dans l'ordre du contrat", () => {
    expect(boxMetrics(file())).toEqual(["total_return", "cagr", "sharpe"]);
  });

  it("aucune boîte sans référence", () => {
    expect(boxMetrics(file({ reference: null }))).toEqual([]);
  });
});

describe("boxPoints (R21)", () => {
  it("donne la valeur de chaque stratégie non nulle pour la métrique", () => {
    expect(boxPoints(file(), "cagr")).toEqual([
      { id: "lgbm_dir5_20261030_ab12cd", kind: "model", value: 0.08 },
      { id: "lgbm_dir5_20261120_0f0f0f", kind: "model", value: 0.08 },
      { id: "sma_cross", kind: "baseline", value: 0.12 },
    ]);
  });
});

describe("boxScale et toX (R21)", () => {
  const box = { p5: -0.4, p25: 0.1, p50: 0.3, p75: 0.6, p95: 1.0 };

  it("englobe la boîte et les points, même extrêmes", () => {
    expect(boxScale(box, [])).toEqual({ min: -0.4, max: 1.0 });
    expect(boxScale(box, [2.5, -3])).toEqual({ min: -3, max: 2.5 });
  });

  it("élargit une échelle plate pour garder une largeur non nulle", () => {
    const flat = { p5: 0.1, p25: 0.1, p50: 0.1, p75: 0.1, p95: 0.1 };
    const scale = boxScale(flat, [0.1]);
    expect(scale.min).toBeLessThan(0.1);
    expect(scale.max).toBeGreaterThan(0.1);
    expect(toX(0.1, scale, 200)).toBeCloseTo(100, 9);
  });

  it("projette les bornes et le milieu sur la largeur", () => {
    const scale = { min: -1, max: 1 };
    expect(toX(-1, scale, 300)).toBe(0);
    expect(toX(1, scale, 300)).toBe(300);
    expect(toX(0, scale, 300)).toBe(150);
  });
});

describe("calibrationPoints (R21)", () => {
  it("reprend p_mean, observed et n, bornés dans [0, 1]", () => {
    const c = card("m", 0.5, [
      { p_mean: 0.31, observed: 0.29, n: 120 },
      { p_mean: 0.95, observed: 1.0000001, n: 3 },
    ]);
    expect(calibrationPoints(c)).toEqual([
      { x: 0.31, y: 0.29, n: 120 },
      { x: 0.95, y: 1, n: 3 },
    ]);
  });
});
