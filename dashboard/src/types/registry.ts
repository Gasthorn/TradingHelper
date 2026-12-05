/* Généré par `npm run gen:types` depuis schemas/registry.schema.json — ne pas modifier. */

export type OptionalFinite = number | null;

/**
 * Index des modèles — `models/registry/registry.json` (contrat §5) ; seule source du statut.
 */
export interface Registry {
  schema_version: 1;
  families: {
    [k: string]: FamilyRegistry;
  };
  history: ChampionChange[];
}
/**
 * Modèles d'une famille, triés par séance puis `model_id` ; au plus un champion.
 *
 * This interface was referenced by `undefined`'s JSON-Schema definition
 * via the `patternProperty` "^[a-z][a-z0-9_]*$".
 */
export interface FamilyRegistry {
  champion: string | null;
  models: RegistryModel[];
}
/**
 * Entrée d'un modèle dans le registre ; `promotion` à `null` tant qu'il n'est pas évalué.
 */
export interface RegistryModel {
  model_id: string;
  session: string;
  status: "candidate" | "champion" | "retired";
  deleted?: boolean;
  promotion: PromotionResult | null;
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
 * Changement de champion (lu par F07 pour l'événement `model_switch`).
 */
export interface ChampionChange {
  session: string;
  family: string;
  from_model_id: string | null;
  to_model_id: string;
}
