import { describe, expect, it } from "vitest";

import type { ManifestFile } from "../types/export_manifest";
import type { ExportSignal } from "../types/export_overview";
import {
  filterSignals,
  modelLabel,
  NO_FILTERS,
  signalOptions,
  signalsForSymbol,
  strategyKind,
} from "./signals";

function signal(
  strategy_id: string,
  symbol: string,
  action: ExportSignal["action"],
): ExportSignal {
  return {
    strategy_id,
    symbol,
    action,
    confidence: null,
    target_weight: 0,
    horizon_days: null,
    model_id: null,
    sharpe_oos: null,
  };
}

const SIGNALS: readonly ExportSignal[] = [
  signal("sma_cross", "NVDA", "BUY"),
  signal("lgbm_dir5", "AAPL", "BUY"),
  signal("lgbm_dir5", "NVDA", "SELL"),
  signal("buy_hold", "AAPL", "HOLD"),
  signal("buy_hold", "BRK.B", "HOLD"),
];

describe("signalOptions (R13, R4)", () => {
  it("liste stratégies, actions et symboles présents, uniques et triés", () => {
    expect(signalOptions(SIGNALS)).toEqual({
      strategies: ["buy_hold", "lgbm_dir5", "sma_cross"],
      actions: ["BUY", "HOLD", "SELL"],
      symbols: ["AAPL", "BRK.B", "NVDA"],
    });
  });

  it("ne propose que les actions présentes, dans l'ordre BUY, HOLD, SELL", () => {
    expect(
      signalOptions([signal("a", "X", "SELL"), signal("a", "Y", "BUY")])
        .actions,
    ).toEqual(["BUY", "SELL"]);
  });

  it("est vide sans signal (sélecteurs masqués)", () => {
    expect(signalOptions([])).toEqual({
      strategies: [],
      actions: [],
      symbols: [],
    });
  });
});

describe("filterSignals (R13)", () => {
  it("sans filtre, renvoie tous les signaux dans leur ordre", () => {
    expect(filterSignals(SIGNALS, NO_FILTERS)).toEqual(SIGNALS);
  });

  it("filtre par stratégie, action ou symbole", () => {
    expect(
      filterSignals(SIGNALS, { ...NO_FILTERS, strategy: "lgbm_dir5" }),
    ).toHaveLength(2);
    expect(
      filterSignals(SIGNALS, { ...NO_FILTERS, action: "HOLD" }).map(
        (s) => s.symbol,
      ),
    ).toEqual(["AAPL", "BRK.B"]);
    expect(
      filterSignals(SIGNALS, { ...NO_FILTERS, symbol: "NVDA" }).map(
        (s) => s.strategy_id,
      ),
    ).toEqual(["sma_cross", "lgbm_dir5"]);
  });

  it("combine les filtres", () => {
    expect(
      filterSignals(SIGNALS, {
        strategy: "lgbm_dir5",
        action: "BUY",
        symbol: "AAPL",
      }),
    ).toEqual([SIGNALS[1]]);
    expect(
      filterSignals(SIGNALS, {
        strategy: "buy_hold",
        action: "SELL",
        symbol: null,
      }),
    ).toEqual([]);
  });

  it("ne modifie pas l'entrée", () => {
    const copy = [...SIGNALS];
    filterSignals(SIGNALS, { ...NO_FILTERS, action: "BUY" });
    expect(SIGNALS).toEqual(copy);
  });
});

describe("signalsForSymbol (R18)", () => {
  it("renvoie les signaux du symbole, triés par stratégie", () => {
    expect(signalsForSymbol(SIGNALS, "NVDA").map((s) => s.strategy_id)).toEqual(
      ["lgbm_dir5", "sma_cross"],
    );
    expect(signalsForSymbol(SIGNALS, "MSFT")).toEqual([]);
  });
});

describe("modelLabel (R13, R17, R18, Q17)", () => {
  it("affiche l'identifiant du modèle s'il est renseigné", () => {
    expect(modelLabel("lgbm_dir5_20261030_ab12cd", "model")).toBe("lgbm_dir5_20261030_ab12cd");
  });

  it("sans modèle : « baseline » pour une baseline, « aucun champion » pour une stratégie modèle", () => {
    expect(modelLabel(null, "baseline")).toBe("baseline");
    expect(modelLabel(null, "model")).toBe("aucun champion");
  });

  it("stratégie absente du manifest : « — »", () => {
    expect(modelLabel(null, undefined)).toBe("—");
  });
});

describe("strategyKind (Q17)", () => {
  const manifest = {
    strategies: [
      { id: "lgbm_dir5", kind: "model", model_id: null, sharpe_oos: null },
      { id: "buy_hold", kind: "baseline", model_id: null, sharpe_oos: 0.8 },
    ],
  } as unknown as ManifestFile;

  it("lit le kind dans manifest.strategies, undefined si absente", () => {
    expect(strategyKind(manifest, "lgbm_dir5")).toBe("model");
    expect(strategyKind(manifest, "buy_hold")).toBe("baseline");
    expect(strategyKind(manifest, "zeta")).toBeUndefined();
  });
});
