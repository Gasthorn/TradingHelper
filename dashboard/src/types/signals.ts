/* Généré par `npm run gen:types` depuis schemas/signals.schema.json — ne pas modifier. */

/**
 * Signaux des stratégies avancées à la séance `date`, triés par `(strategy_id, symbol)`
 * sans doublon (F07 R11).
 */
export interface SignalsFile {
  schema_version: 1;
  date: string;
  generated_at: string;
  signals: Signal[];
}
/**
 * Signal d'une stratégie pour un symbole à une séance (F07 R10).
 *
 * `confidence`, `horizon_days` et `explanation` valent `null` pour une baseline (ou un symbole
 * sans prédiction) ; `model_id` = modèle qui a décidé (stratégie ML), `null` sinon (P8).
 * `confidence` et `horizon_days` sont toujours présents ; `model_id` absent vaut `null`
 * (fichiers antérieurs à F07).
 */
export interface Signal {
  strategy_id: string;
  symbol: string;
  action: "BUY" | "HOLD" | "SELL";
  confidence: number | null;
  target_weight: number;
  horizon_days: number | null;
  model_id?: string | null;
  explanation?:
    | []
    | [FeatureContribution]
    | [FeatureContribution, FeatureContribution]
    | [FeatureContribution, FeatureContribution, FeatureContribution]
    | [FeatureContribution, FeatureContribution, FeatureContribution, FeatureContribution]
    | [FeatureContribution, FeatureContribution, FeatureContribution, FeatureContribution, FeatureContribution]
    | null;
}
/**
 * Contribution d'une feature à la prédiction (SHAP / gain).
 */
export interface FeatureContribution {
  feature: string;
  contribution: number;
}
