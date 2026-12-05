/* Généré par `npm run gen:types` depuis schemas/baselines.schema.json — ne pas modifier. */

export type OptionalFinite = number | null;

/**
 * Backtests de référence — `data/backtests/baselines.json` (contrat §8, ADR 0003).
 */
export interface BaselinesFile {
  schema_version: 1;
  generated_at: string;
  git_sha: string | null;
  data_hash: string;
  /**
   * @minItems 2
   * @maxItems 2
   */
  period: [unknown, unknown];
  config: SimulationConfig;
  baselines: BaselineRun[];
  random: RandomDistribution;
}
/**
 * Configuration de simulation utilisée (copie de `BacktestConfig`, F04 R17, F05 R4).
 */
export interface SimulationConfig {
  initial_capital: number;
  commission_fixed: number;
  commission_pct: number;
  slippage_bps: number;
  min_rebalance: number;
  risk_free_rate: number;
  train_years: number;
}
/**
 * Métriques d'une baseline sur la période de référence.
 */
export interface BaselineRun {
  strategy_id: string;
  type: string;
  seed: number | null;
  metrics: Metrics;
}
/**
 * Métriques d'une courbe d'equity (F04 R18) ; `None` si indéfinie (R19), jamais `NaN`.
 *
 * Calculées par `backtest.metrics.compute` (qui ré-exporte ce modèle) ; partie du contrat §8
 * (F05) et de l'export des portefeuilles (F08 R17).
 */
export interface Metrics {
  total_return?: number | null;
  cagr?: number | null;
  volatility?: number | null;
  sharpe?: number | null;
  sortino?: number | null;
  max_drawdown?: number | null;
  max_drawdown_duration?: number | null;
  calmar?: number | null;
  hit_rate?: number | null;
  turnover?: number | null;
  exposure?: number | null;
  beta?: number | null;
  alpha?: number | null;
  excess_vs_buy_hold?: number | null;
}
/**
 * Distribution des métriques des random traders, une valeur par seed (F05 R13, R14).
 */
export interface RandomDistribution {
  p_trade: number;
  /**
   * @minItems 1
   */
  seeds: [number, ...number[]];
  metrics: {
    [k: string]: OptionalFinite[];
  };
  percentiles: {
    [k: string]: PercentileSummary;
  };
}
/**
 * P5, P25, P50, P75, P95 d'une métrique sur les seeds (valeurs non nulles) ; tous `None`
 * s'il n'y a aucune valeur (F05 R14).
 */
export interface PercentileSummary {
  p5: OptionalFinite;
  p25: OptionalFinite;
  p50: OptionalFinite;
  p75: OptionalFinite;
  p95: OptionalFinite;
}
