/**
 * Page d'un portefeuille (spec F09 — R20) : répartition actuelle, journal des trades, changements
 * de modèle. Module pur ; les valeurs viennent du fichier exporté, seul le poids du cash est
 * calculé (`cash / equity`, Q16).
 */
import type { PortfolioEvent, PortfolioExportFile, PortfolioTrade } from "../types/export_portfolio";
import type { CivilDate } from "./dates";
import { formatCount } from "./format";

/** Ligne de la répartition ; `symbol` vaut `null` pour le cash. */
export interface AllocationRow {
  label: string;
  symbol: string | null;
  value: number;
  weight: number;
}

/**
 * Positions (ordre du fichier, poids exportés) puis cash, en part de la dernière equity.
 * Aucune ligne si le portefeuille n'a pas de séance ou si cette equity n'est pas positive.
 */
export function allocation(p: PortfolioExportFile): AllocationRow[] {
  const equity = p.equity.equity.at(-1);
  if (equity === undefined || !(equity > 0)) return [];
  const positions = p.positions.map((pos) => ({
    label: pos.symbol,
    symbol: pos.symbol,
    value: pos.value,
    weight: pos.weight,
  }));
  return [...positions, { label: "Cash", symbol: null, value: p.cash, weight: p.cash / equity }];
}

/** Trades par date décroissante ; à date égale, ordre du fichier (tri stable). */
export function tradesNewestFirst(trades: readonly PortfolioTrade[]): PortfolioTrade[] {
  return [...trades].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
}

/** Changement de modèle à annoter sur la courbe. */
export interface ModelSwitch {
  date: CivilDate;
  from: string | null;
  to: string;
}

/** Événements `model_switch` (avec modèle d'arrivée), par date croissante. */
export function modelSwitches(events: readonly PortfolioEvent[]): ModelSwitch[] {
  const switches: ModelSwitch[] = [];
  for (const e of events) {
    if (e.type === "model_switch" && e.to_model_id !== null) {
      switches.push({ date: e.date, from: e.from_model_id, to: e.to_model_id });
    }
  }
  return switches.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
}

/** « 250 derniers trades sur 7 257 » si le journal exporté est tronqué, `null` sinon. */
export function truncationNote(shown: number, total: number): string | null {
  if (total <= shown) return null;
  return `${formatCount(shown)} derniers trades sur ${formatCount(total)}`;
}
