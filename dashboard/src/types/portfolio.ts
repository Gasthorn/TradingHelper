/* Généré par `npm run gen:types` depuis schemas/portfolio.schema.json — ne pas modifier. */

/**
 * Portefeuille fictif d'une stratégie — `data/portfolios/{strategy_id}.json` (contrat §3).
 */
export interface PortfolioFile {
  schema_version: 1;
  strategy_id: string;
  inception: string;
  initial_capital: number;
  seed: number | null;
  as_of: string | null;
  cash: number;
  positions: PortfolioPosition[];
  equity_curve: [unknown, unknown, unknown][];
  trades: PortfolioTrade[];
  pending_orders: PendingOrderModel[];
  events: PortfolioEvent[];
}
/**
 * Position détenue à `as_of` ; `last_close` = clôture de référence (détection des splits).
 */
export interface PortfolioPosition {
  symbol: string;
  qty: number;
  avg_cost: number;
  last_close: number;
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
