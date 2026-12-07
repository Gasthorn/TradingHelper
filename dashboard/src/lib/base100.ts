/**
 * Base 100 d'une courbe d'equity (spec F09 — R19) : mise à l'échelle d'affichage, chaque
 * stratégie à sa propre date de création. Module pur ; aucune métrique calculée (P2).
 */

/** `equity[i] * 100 / equity[0]` ; `null` si la série est vide ou commence à une valeur ≤ 0. */
export function base100(equity: readonly number[]): number[] | null {
  const first = equity[0];
  if (first === undefined || !(first > 0)) return null;
  return equity.map((value) => (value * 100) / first);
}
