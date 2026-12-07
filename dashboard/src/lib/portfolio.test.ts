import { describe, expect, it } from "vitest";

import type { PortfolioEvent, PortfolioExportFile, PortfolioTrade } from "../types/export_portfolio";
import { allocation, modelSwitches, tradesNewestFirst, truncationNote } from "./portfolio";

function file(overrides: Partial<PortfolioExportFile> = {}): PortfolioExportFile {
  return {
    schema_version: 1,
    strategy_id: "buy_hold",
    kind: "baseline",
    model_id: null,
    inception: "2026-01-02",
    initial_capital: 10_000,
    as_of: "2026-11-23",
    cash: 1_000,
    equity: { date: ["2026-11-20", "2026-11-23"], equity: [9_800, 10_000], drawdown: [-0.02, 0] },
    positions: [
      { symbol: "NVDA", qty: 10, avg_cost: 100, last_close: 500, value: 5_000, weight: 0.5 },
      { symbol: "AAPL", qty: 20, avg_cost: 150, last_close: 200, value: 4_000, weight: 0.4 },
    ],
    trades: [],
    trades_total: 0,
    pending_orders: [],
    events: [],
    events_total: 0,
    metrics: {},
    ...overrides,
  };
}

describe("allocation (R20, Q16)", () => {
  it("liste les positions dans l'ordre du fichier puis le cash", () => {
    expect(allocation(file())).toEqual([
      { label: "NVDA", symbol: "NVDA", value: 5_000, weight: 0.5 },
      { label: "AAPL", symbol: "AAPL", value: 4_000, weight: 0.4 },
      { label: "Cash", symbol: null, value: 1_000, weight: 0.1 },
    ]);
  });

  it("calcule le poids du cash sur la dernière equity ; les poids somment à 1", () => {
    const rows = allocation(file({ cash: 1_000.4 }));
    expect(rows.at(-1)?.weight).toBeCloseTo(1_000.4 / 10_000, 12);
    const total = rows.reduce((sum, row) => sum + row.weight, 0);
    expect(Math.abs(total - 1)).toBeLessThan(1e-3);
  });

  it("portefeuille tout en cash : une seule ligne à 100 %", () => {
    expect(allocation(file({ positions: [], cash: 10_000 }))).toEqual([
      { label: "Cash", symbol: null, value: 10_000, weight: 1 },
    ]);
  });

  it("portefeuille sans séance ou equity nulle : aucune ligne", () => {
    const empty = { date: [], equity: [], drawdown: [] };
    expect(allocation(file({ as_of: null, positions: [], equity: empty }))).toEqual([]);
    expect(allocation(file({ equity: { date: ["2026-11-23"], equity: [0], drawdown: [0] } }))).toEqual([]);
  });
});

function trade(date: string, symbol: string): PortfolioTrade {
  return { date, symbol, side: "BUY", qty: 1, price: 1, fees: 0, reason: "", realized_pnl: null };
}

describe("tradesNewestFirst (R20)", () => {
  it("trie par date décroissante, ordre du fichier conservé à date égale", () => {
    const trades = [trade("2026-11-02", "A"), trade("2026-11-20", "B"), trade("2026-11-20", "C"), trade("2026-11-10", "D")];
    expect(tradesNewestFirst(trades).map((t) => t.symbol)).toEqual(["B", "C", "D", "A"]);
  });

  it("ne modifie pas l'entrée", () => {
    const trades = [trade("2026-11-02", "A"), trade("2026-11-20", "B")];
    tradesNewestFirst(trades);
    expect(trades.map((t) => t.symbol)).toEqual(["A", "B"]);
  });
});

function event(date: string, type: PortfolioEvent["type"], from: string | null = null, to: string | null = null): PortfolioEvent {
  return { date, type, symbol: null, value: null, from_model_id: from, to_model_id: to };
}

describe("modelSwitches (R20)", () => {
  it("ne garde que les changements de modèle, dans l'ordre chronologique", () => {
    const events = [
      event("2026-11-20", "model_switch", "m_a", "m_b"),
      event("2026-10-01", "dividend"),
      event("2026-10-02", "model_switch", null, "m_a"),
    ];
    expect(modelSwitches(events)).toEqual([
      { date: "2026-10-02", from: null, to: "m_a" },
      { date: "2026-11-20", from: "m_a", to: "m_b" },
    ]);
  });

  it("ignore un model_switch sans modèle d'arrivée (contrat invalide toléré)", () => {
    expect(modelSwitches([event("2026-11-20", "model_switch", "m_a", null)])).toEqual([]);
  });
});

describe("truncationNote (R20)", () => {
  it("vaut null quand tous les trades sont affichés", () => {
    expect(truncationNote(7, 7)).toBeNull();
    expect(truncationNote(0, 0)).toBeNull();
  });

  it("annonce les trades exportés sur le total", () => {
    expect(truncationNote(250, 7_257)).toBe("250 derniers trades sur 7 257");
  });
});
