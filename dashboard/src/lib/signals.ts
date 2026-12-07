/**
 * Derniers signaux (spec F09 — R13, R18) : options et application des filtres de l'Overview,
 * signaux d'un symbole pour la fiche Ticker. Module pur ; aucun signal n'est recalculé (P2).
 */
import type { ManifestFile, ManifestStrategy } from "../types/export_manifest";
import type { ExportSignal } from "../types/export_overview";
import { EMPTY } from "./format";

export type Action = ExportSignal["action"];

const ACTIONS: readonly Action[] = ["BUY", "HOLD", "SELL"];

/** Filtres de l'Overview ; `null` = pas de filtre. */
export interface SignalFilters {
  strategy: string | null;
  action: Action | null;
  symbol: string | null;
}

export const NO_FILTERS: SignalFilters = {
  strategy: null,
  action: null,
  symbol: null,
};

/** Options des sélecteurs : valeurs présentes, uniques et triées (vides → sélecteurs masqués, R4). */
export function signalOptions(signals: readonly ExportSignal[]): {
  strategies: string[];
  actions: Action[];
  symbols: string[];
} {
  const unique = (values: Iterable<string>) => [...new Set(values)].sort();
  const present = new Set(signals.map((s) => s.action));
  return {
    strategies: unique(signals.map((s) => s.strategy_id)),
    actions: ACTIONS.filter((a) => present.has(a)),
    symbols: unique(signals.map((s) => s.symbol)),
  };
}

/** Signaux satisfaisant tous les filtres actifs, dans l'ordre reçu. */
export function filterSignals(
  signals: readonly ExportSignal[],
  filters: SignalFilters,
): ExportSignal[] {
  return signals.filter(
    (s) =>
      (filters.strategy === null || s.strategy_id === filters.strategy) &&
      (filters.action === null || s.action === filters.action) &&
      (filters.symbol === null || s.symbol === filters.symbol),
  );
}

/** Signaux d'un symbole (fiche « signal du jour »), triés par stratégie. */
export function signalsForSymbol(
  signals: readonly ExportSignal[],
  symbol: string,
): ExportSignal[] {
  return signals
    .filter((s) => s.symbol === symbol)
    .sort((a, b) =>
      a.strategy_id < b.strategy_id
        ? -1
        : a.strategy_id > b.strategy_id
          ? 1
          : 0,
    );
}

export type StrategyKind = ManifestStrategy["kind"];

/**
 * Libellé du modèle d'un signal ou d'une stratégie (Définitions, Q17 ; P8) : `model_id` s'il est
 * renseigné ; sinon « baseline » (baseline), « aucun champion » (stratégie modèle sans modèle
 * promu) ou « — » (stratégie absente du manifest, `kind` inconnu).
 */
export function modelLabel(modelId: string | null, kind: StrategyKind | undefined): string {
  if (modelId !== null) return modelId;
  if (kind === "baseline") return "baseline";
  if (kind === "model") return "aucun champion";
  return EMPTY;
}

/** `kind` d'une stratégie de `manifest.strategies`, `undefined` si elle n'y figure pas. */
export function strategyKind(manifest: ManifestFile, strategyId: string): StrategyKind | undefined {
  return manifest.strategies.find((s) => s.id === strategyId)?.kind;
}
