/* Généré par `npm run gen:types` depuis schemas/export_models.schema.json — ne pas modifier. */

export type OptionalFinite = number | null;
export type JsonValue = unknown;

/**
 * `models.json` (R18, contrat §7) ; toujours produit, vide sans source (Q13).
 */
export interface ModelsFile {
  schema_version: 1;
  ranking_metric:
    | "total_return"
    | "cagr"
    | "volatility"
    | "sharpe"
    | "sortino"
    | "max_drawdown"
    | "max_drawdown_duration"
    | "calmar"
    | "hit_rate"
    | "turnover"
    | "exposure"
    | "beta"
    | "alpha"
    | "excess_vs_buy_hold";
  reference: ReferenceSummary | null;
  families: ExportFamily[];
}
/**
 * Backtests de référence (§8) : période, baselines (toutes, P3) et distribution random.
 */
export interface ReferenceSummary {
  /**
   * @minItems 2
   * @maxItems 2
   */
  period: [unknown, unknown];
  generated_at: string;
  baselines: ExportBaseline[];
  random: RandomSummary;
}
/**
 * Baseline de `baselines.json` (§8) et son rang dans la distribution des random traders.
 */
export interface ExportBaseline {
  strategy_id: string;
  type: string;
  seed: number | null;
  metrics: Metrics;
  random_percentile: number | null;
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
 * Distribution des random traders réduite à ses percentiles, une entrée par métrique.
 */
export interface RandomSummary {
  p_trade: number;
  n_seeds: number;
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
/**
 * Famille du registre ; `models` par séance décroissante puis `model_id`.
 */
export interface ExportFamily {
  family: string;
  champion: string | null;
  models: ExportModel[];
}
/**
 * Modèle non supprimé du registre : statut, promotion (§5) et model card complète.
 */
export interface ExportModel {
  status: "candidate" | "champion" | "retired";
  promotion: PromotionResult | null;
  card: ModelCard;
}
/**
 * Résultat de l'évaluation d'un candidat par `th promote` (F06 R5, R7, R8).
 */
export interface PromotionResult {
  evaluated_on: string;
  promoted: boolean;
  random_percentile: number | null;
  common_period: [unknown, unknown] | null;
  sharpe_common: OptionalFinite;
  champion_sharpe_common: OptionalFinite;
  refresh: boolean;
  failed: ("beats_champion" | "random_percentile" | "excess_vs_buy_hold")[];
}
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
