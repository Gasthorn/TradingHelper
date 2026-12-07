/**
 * Page Models (spec F09 — R21, Q12, Q13) : leaderboard OOS, boîtes à moustaches des random
 * traders et courbes de calibration. Module pur : les métriques et percentiles viennent de
 * `models.json` (P2) ; seule la géométrie d'affichage est calculée ici.
 */
import type { ModelCard, ModelsFile, PercentileSummary } from "../types/export_models";
import type { CivilDate } from "./dates";
import { METRIC_NAMES, type MetricName } from "./format";
import { orderRows, type StrategyKind } from "./leaderboard";

/** Ligne du leaderboard OOS : baseline (`id` = stratégie) ou modèle (`id` = `model_id`). */
export interface OosRow {
  id: string;
  kind: StrategyKind;
  status: "candidate" | "champion" | "retired" | null; // null pour une baseline
  sharpe: number | null;
  cagr: number | null;
  maxDrawdown: number | null;
  randomPercentile: number | null;
  period: [CivilDate, CivilDate]; // référence des baselines ou OOS du modèle : elles diffèrent
}

function pair(period: [unknown, unknown]): [CivilDate, CivilDate] {
  return [String(period[0]), String(period[1])];
}

/** Baselines de la référence et modèles exportés (non supprimés), modèles d'abord (P3). */
export function oosRows(models: ModelsFile): OosRow[] {
  const rows: OosRow[] = [];
  const reference = models.reference;
  if (reference !== null) {
    for (const b of reference.baselines) {
      rows.push({
        id: b.strategy_id,
        kind: "baseline",
        status: null,
        sharpe: b.metrics.sharpe ?? null,
        cagr: b.metrics.cagr ?? null,
        maxDrawdown: b.metrics.max_drawdown ?? null,
        randomPercentile: b.random_percentile,
        period: pair(reference.period),
      });
    }
  }
  for (const family of models.families) {
    for (const m of family.models) {
      const metrics = m.card.metrics_oos.financial;
      rows.push({
        id: m.card.model_id,
        kind: "model",
        status: m.status,
        sharpe: metrics.sharpe ?? null,
        cagr: metrics.cagr ?? null,
        maxDrawdown: metrics.max_drawdown ?? null,
        randomPercentile: m.promotion?.random_percentile ?? null,
        period: pair(m.card.oos_period),
      });
    }
  }
  return orderRows(rows.map((row) => ({ strategy_id: row.id, kind: row.kind, row }))).map((entry) => entry.row);
}

/** Percentiles complets d'une métrique. */
export interface Box {
  p5: number;
  p25: number;
  p50: number;
  p75: number;
  p95: number;
}

function completeBox(p: PercentileSummary | undefined): Box | null {
  if (p === undefined) return null;
  const { p5, p25, p50, p75, p95 } = p;
  if (p5 === null || p25 === null || p50 === null || p75 === null || p95 === null) return null;
  return { p5, p25, p50, p75, p95 };
}

/** Boîte d'une métrique (`null` si un percentile manque ou sans référence). */
export function boxOf(models: ModelsFile, metric: MetricName): Box | null {
  return completeBox(models.reference?.random.percentiles[metric]);
}

/** Métriques à boîte : cinq percentiles non nuls, dans l'ordre du contrat (Q13). */
export function boxMetrics(models: ModelsFile): MetricName[] {
  return METRIC_NAMES.filter((name) => boxOf(models, name) !== null);
}

/** Position d'une stratégie sur une boîte. */
export interface BoxPoint {
  id: string;
  kind: StrategyKind;
  value: number;
}

/** Valeurs non nulles de la métrique pour chaque ligne du leaderboard OOS (même ordre). */
export function boxPoints(models: ModelsFile, metric: MetricName): BoxPoint[] {
  const metricsOf = new Map<string, Partial<Record<MetricName, number | null>>>();
  for (const b of models.reference?.baselines ?? []) metricsOf.set(b.strategy_id, b.metrics);
  for (const f of models.families) for (const m of f.models) metricsOf.set(m.card.model_id, m.card.metrics_oos.financial);
  const points: BoxPoint[] = [];
  for (const row of oosRows(models)) {
    const value = metricsOf.get(row.id)?.[metric];
    if (value !== undefined && value !== null && Number.isFinite(value)) points.push({ id: row.id, kind: row.kind, value });
  }
  return points;
}

/** Échelle horizontale. */
export interface Scale {
  min: number;
  max: number;
}

/** Échelle englobant la boîte et tous les points ; élargie si elle est plate. */
export function boxScale(box: Box, points: readonly number[]): Scale {
  const values = [box.p5, box.p95, ...points];
  const min = Math.min(...values);
  const max = Math.max(...values);
  if (max > min) return { min, max };
  const pad = Math.abs(min) * 0.1 || 1;
  return { min: min - pad, max: max + pad };
}

/** Abscisse d'une valeur sur une largeur `width` (échelle non plate). */
export function toX(value: number, scale: Scale, width: number): number {
  return ((value - scale.min) / (scale.max - scale.min)) * width;
}

/** Point de calibration : probabilité moyenne prédite `x`, fréquence observée `y`. */
export interface CalibrationPoint {
  x: number;
  y: number;
  n: number;
}

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/** Classes de calibration de la card, bornées dans [0, 1] (diagonale de référence : y = x). */
export function calibrationPoints(card: ModelCard): CalibrationPoint[] {
  return card.metrics_oos.calibration.map((bin) => ({ x: clamp01(bin.p_mean), y: clamp01(bin.observed), n: bin.n }));
}
