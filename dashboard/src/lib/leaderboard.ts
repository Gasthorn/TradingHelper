/**
 * Classement des stratégies (spec F09 — R13, R21 ; P3) : ordre d'affichage et libellé du type.
 * Module pur ; l'ordre ne dépend d'aucune métrique (aucun classement recalculé, P2).
 */

export type StrategyKind = "baseline" | "model";

/** Modèles puis baselines, chacun par `strategy_id` ; copie triée, entrée inchangée. */
export function orderRows<
  T extends { strategy_id: string; kind: StrategyKind },
>(rows: readonly T[]): T[] {
  const rank = (kind: StrategyKind) => (kind === "model" ? 0 : 1);
  return [...rows].sort(
    (a, b) =>
      rank(a.kind) - rank(b.kind) ||
      (a.strategy_id < b.strategy_id
        ? -1
        : a.strategy_id > b.strategy_id
          ? 1
          : 0),
  );
}

/** Libellé textuel du type de stratégie (badge, R8 : jamais la couleur seule). */
export function kindLabel(kind: StrategyKind): string {
  return kind === "model" ? "modèle" : "baseline";
}
