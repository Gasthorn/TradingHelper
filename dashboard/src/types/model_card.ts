/* Généré par `npm run gen:types` depuis schemas/model_card.schema.json — ne pas modifier. */

export type JsonValue = unknown;

/**
 * Fiche immuable d'un modèle — `models/registry/{model_id}/model_card.json` (contrat §5).
 *
 * Aucun statut : il vit dans `registry.json` (F06 R6).
 */
export interface ModelCard {
  schema_version: 1;
  model_id: string;
  family: string;
  created_at: string;
  session: string;
  git_sha: string | null;
  data_hash: string;
  recipe_hash: string;
  feature_set_version: number;
  /**
   * @minItems 1
   */
  features: [string, ...string[]];
  seed: number;
  params: ModelParams;
  backtest_config: SimulationConfig;
  /**
   * @minItems 2
   * @maxItems 2
   */
  train_period: [unknown, unknown];
  n_iter: number;
  /**
   * @minItems 2
   * @maxItems 2
   */
  oos_period: [unknown, unknown];
  /**
   * @minItems 1
   */
  segments: [SegmentInfo, ...SegmentInfo[]];
  metrics_oos: OosMetrics;
}
/**
 * Paramètres de l'entrée `ml_classifier` recopiés dans la model card (sauf `family` et
 * `seed`).
 */
export interface ModelParams {
  h: number;
  threshold: number;
  buy_threshold: number;
  sell_threshold: number;
  max_weight: number;
  test_months: number;
  val_months: number;
  hyperparams: {
    [k: string]: JsonValue;
  };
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
 * Segment du walk-forward (F04 R20) et nombre d'itérations retenu pour son modèle (F06 R3).
 */
export interface SegmentInfo {
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  n_iter: number;
}
/**
 * Métriques out-of-sample : financières (F04 R18), ML et calibration (F06 R4).
 */
export interface OosMetrics {
  financial: Metrics;
  ml: MlMetrics;
  /**
   * @minItems 1
   * @maxItems 10
   */
  calibration:
    | [CalibrationBin]
    | [CalibrationBin, CalibrationBin]
    | [CalibrationBin, CalibrationBin, CalibrationBin]
    | [CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin]
    | [CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin]
    | [CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin]
    | [CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin, CalibrationBin]
    | [
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin
      ]
    | [
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin
      ]
    | [
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin,
        CalibrationBin
      ];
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
 * Métriques ML sur les prédictions out-of-sample (F06 R4) ; `auc` à `null` si une seule
 * classe.
 */
export interface MlMetrics {
  auc: number | null;
  log_loss: number;
  accuracy: number;
  n_predictions: number;
  positive_rate: number;
}
/**
 * Classe de calibration : `p` moyen prédit, fréquence observée du label, effectif.
 */
export interface CalibrationBin {
  p_mean: number;
  observed: number;
  n: number;
}
