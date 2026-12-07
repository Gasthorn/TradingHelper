import { describe, expect, it } from "vitest";

import { kindLabel, orderRows } from "./leaderboard";

const rows = [
  { strategy_id: "sma_cross", kind: "baseline" },
  { strategy_id: "lgbm_dir5", kind: "model" },
  { strategy_id: "buy_hold", kind: "baseline" },
  { strategy_id: "alpha_ml", kind: "model" },
] as const;

describe("orderRows (R13, P3)", () => {
  it("place les modèles puis les baselines, chacun par strategy_id", () => {
    expect(orderRows(rows).map((r) => r.strategy_id)).toEqual([
      "alpha_ml",
      "lgbm_dir5",
      "buy_hold",
      "sma_cross",
    ]);
  });

  it("conserve les champs et ne modifie pas l'entrée", () => {
    const input = [
      { strategy_id: "b", kind: "baseline" as const, equity: 1 },
      { strategy_id: "a", kind: "model" as const, equity: 2 },
    ];
    const copy = structuredClone(input);
    expect(orderRows(input)).toEqual([input[1], input[0]]);
    expect(input).toEqual(copy);
  });

  it("accepte une liste vide", () => {
    expect(orderRows([])).toEqual([]);
  });
});

describe("kindLabel (R8, P3)", () => {
  it("donne un libellé textuel, pas seulement une couleur", () => {
    expect(kindLabel("baseline")).toBe("baseline");
    expect(kindLabel("model")).toBe("modèle");
  });
});
