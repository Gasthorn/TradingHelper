import { describe, expect, it } from "vitest";

import type { HealthPaper, HealthRun, HealthTicker } from "../types/export_health";
import { freshnessRows, stepStatus, warningsNote } from "./health";

function ticker(symbol: string, last_date: string | null): HealthTicker {
  // `sessions_behind` et `stale` exportés volontairement faux : le navigateur recalcule (R22, Q2).
  return { symbol, last_date, sessions_behind: 0, stale: false };
}

describe("freshnessRows (R22, R6)", () => {
  // `S'` = veille ouvrée du jour : le 26/11/2026, S' = 25/11 ; données du 20/11 → 23, 24, 25 = 3 séances.
  it("calcule le retard depuis la date du jour, périmé au-delà de 3 séances", () => {
    const tickers = [ticker("AAPL", "2026-11-20"), ticker("NVDA", "2026-11-16")];
    expect(freshnessRows(tickers, "2026-11-26")).toEqual([
      { symbol: "AAPL", lastDate: "2026-11-20", behind: 3, stale: false },
      { symbol: "NVDA", lastDate: "2026-11-16", behind: 7, stale: true },
    ]);
    expect(freshnessRows([ticker("AAPL", "2026-11-20")], "2026-11-27")[0]).toMatchObject({ behind: 4, stale: true });
  });

  it("un ticker sans données : retard inconnu, périmé (comme l'export)", () => {
    expect(freshnessRows([ticker("ZZZ", null)], "2026-11-25")).toEqual([
      { symbol: "ZZZ", lastDate: null, behind: null, stale: true },
    ]);
  });
});

const PAPER: HealthPaper = {
  exit_code: 1,
  signal_date: "2026-11-23",
  signals_written: true,
  created: 1,
  advanced: 3,
  unchanged: 0,
  pending_inception: 1,
  failed: ["sma_cross"],
};

const RUN: HealthRun = {
  session_date: "2026-11-23",
  ingest: { exit_code: 0, ok: 2, unchanged: 0, failed: 1, history_rewritten: ["AAPL"] },
  validate: { exit_code: 1, violations: 2, warnings: 130 },
  paper: PAPER,
};

describe("stepStatus (R22)", () => {
  it("section absente → absent (affichée « — »)", () => {
    expect(stepStatus({ ...RUN, paper: null }, "paper")).toEqual({ kind: "absent" });
    expect(stepStatus({ ...RUN, ingest: null }, "ingest")).toEqual({ kind: "absent" });
  });

  it("ingest : code 0 → ok, compteurs et historiques réécrits", () => {
    expect(stepStatus(RUN, "ingest")).toEqual({
      kind: "ok",
      exitCode: 0,
      summary: "2 à jour, 0 inchangé, 1 en échec ; historique réécrit : AAPL",
    });
  });

  it("validate : code 1 → échec, violations et avertissements", () => {
    expect(stepStatus(RUN, "validate")).toEqual({
      kind: "failed",
      exitCode: 1,
      summary: "2 violations, 130 avertissements",
    });
  });

  it("paper : compteurs par statut, stratégies en échec et date des signaux", () => {
    expect(stepStatus(RUN, "paper")).toEqual({
      kind: "failed",
      exitCode: 1,
      summary: "1 créé, 3 avancés, 0 inchangé, 1 en attente ; en échec : sma_cross ; signaux du 23/11/2026",
    });
  });

  it("paper sans signal écrit", () => {
    const paper = { ...PAPER, signal_date: null, signals_written: false, failed: [] };
    expect(stepStatus({ ...RUN, paper }, "paper")).toMatchObject({ summary: "1 créé, 3 avancés, 0 inchangé, 1 en attente ; aucun signal écrit" });
  });
});

describe("warningsNote (R22)", () => {
  it("annonce les avertissements non affichés", () => {
    expect(warningsNote(0)).toBeNull();
    expect(warningsNote(1)).toBe("1 avertissement non affiché");
    expect(warningsNote(30)).toBe("30 avertissements non affichés");
    expect(warningsNote(1234)).toBe("1 234 avertissements non affichés");
  });
});
