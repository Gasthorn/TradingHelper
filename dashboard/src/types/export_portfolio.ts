/* Généré par `npm run gen:types` depuis schemas/export_portfolio.schema.json — ne pas modifier. */

/**
 * `portfolios/{strategy_id}.json` (R17, contrat §7) : portefeuille fictif prêt à afficher.
 *
 * `trades` : les `MAX_EXPORT_TRADES` plus récents (`trades_total` = nombre total) ; `events` :
 * tous les `model_switch` et les `MAX_EXPORT_EVENTS` autres plus récents (`events_total`) ;
 * `metrics` calculées par `backtest.metrics.compute` sur le portefeuille complet.
 */
export interface PortfolioExportFile {
  schema_version: 1;
  strategy_id: string;
  kind: "baseline" | "model";
  model_id: string | null;
  inception: string;
  initial_capital: number;
  as_of: string | null;
  cash: number;
  equity: EquityColumns;
  positions: ExportPosition[];
  /**
   * @maxItems 250
   */
  trades: PortfolioTrade[];
  trades_total: number;
  pending_orders: PendingOrderModel[];
  events: PortfolioEvent[];
  events_total: number;
  metrics: Metrics;
}
/**
 * Courbe d'equity exportée en colonnes de même longueur (R17) : `drawdown` = `equity / plus
 * haut cumulé - 1` (`backtest.metrics.drawdown_series`), donc toujours `<= 0`.
 */
export interface EquityColumns {
  date: string[];
  equity: number[];
  drawdown: number[];
}
/**
 * Position du §3 avec sa valeur (`qty * last_close`) et son poids dans l'equity (R17).
 */
export interface ExportPosition {
  symbol: string;
  qty: number;
  avg_cost: number;
  last_close: number;
  value: number;
  weight: number;
}
/**
 * Exécution à l'ouverture (slippage inclus dans `price`) ; `realized_pnl` pour une vente.
 */
export interface PortfolioTrade {
  date: string;
  symbol: string;
  side: "BUY" | "SELL";
  qty: number;
  price: number;
  fees: number;
  reason: string;
  realized_pnl: number | null;
}
/**
 * Ordre décidé à `as_of`, exécuté à l'ouverture de la séance suivante (P1).
 */
export interface PendingOrderModel {
  decided_on: string;
  symbol: string;
  side: "BUY" | "SELL";
  qty: number;
  reason: string;
}
/**
 * Événement du portefeuille. `value` : montant (`dividend`) ou ratio (`split`).
 */
export interface PortfolioEvent {
  date: string;
  type: "dividend" | "split" | "order_cancelled" | "model_switch";
  symbol: string | null;
  value: number | null;
  from_model_id: string | null;
  to_model_id: string | null;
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
