/* Généré par `npm run gen:types` depuis schemas/oos_equity.schema.json — ne pas modifier. */

/**
 * Courbe d'equity out-of-sample du walk-forward — `{model_id}/oos_equity.json` (contrat §5).
 */
export interface OosEquityFile {
  schema_version: 1;
  model_id: string;
  /**
   * @minItems 1
   */
  equity_curve: [[unknown, unknown, unknown], ...[unknown, unknown, unknown][]];
}
