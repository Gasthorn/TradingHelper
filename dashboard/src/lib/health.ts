/**
 * Page Health (spec F09 — R22) : fraîcheur par ticker recalculée dans le navigateur (comme
 * l'en-tête, R6, Q2), statut de chaque étape des derniers runs, avertissements tronqués.
 * Module pur.
 */
import type { HealthRun, HealthTicker, ValidateWarning } from "../types/export_health";
import { type CivilDate, sessionsBehind, STALE_AFTER } from "./dates";
import { EMPTY, formatCount, formatDate, formatPercent } from "./format";

/** Fraîcheur d'un ticker à la date du jour `today` (New York). */
export interface FreshnessRow {
  symbol: string;
  lastDate: CivilDate | null;
  behind: number | null; // séances de retard ; null sans données
  stale: boolean;
}

/** Retard de chaque ticker (ordre reçu) ; sans données : retard inconnu, périmé (comme l'export). */
export function freshnessRows(tickers: readonly HealthTicker[], today: CivilDate): FreshnessRow[] {
  return tickers.map((t) => {
    if (t.last_date === null) return { symbol: t.symbol, lastDate: null, behind: null, stale: true };
    const behind = sessionsBehind(t.last_date, today);
    return { symbol: t.symbol, lastDate: t.last_date, behind, stale: behind > STALE_AFTER };
  });
}

export type Step = "ingest" | "validate" | "paper";

export type StepStatus = { kind: "absent" } | { kind: "ok" | "failed"; exitCode: 0 | 1; summary: string };

/** `n mot(s)` accordé ; `plural` remplace le pluriel régulier. */
function count(n: number, word: string, plural = `${word}s`): string {
  return `${formatCount(n)} ${n > 1 ? plural : word}`;
}

function summaryOf(run: HealthRun, step: Step): { exitCode: 0 | 1; summary: string } | null {
  switch (step) {
    case "ingest": {
      const s = run.ingest;
      if (s === null) return null;
      const parts = [`${formatCount(s.ok)} à jour, ${count(s.unchanged, "inchangé")}, ${formatCount(s.failed)} en échec`];
      if (s.history_rewritten.length > 0) parts.push(`historique réécrit : ${s.history_rewritten.join(", ")}`);
      return { exitCode: s.exit_code, summary: parts.join(" ; ") };
    }
    case "validate": {
      const s = run.validate;
      if (s === null) return null;
      return {
        exitCode: s.exit_code,
        summary: `${count(s.violations, "violation")}, ${count(s.warnings, "avertissement")}`,
      };
    }
    case "paper": {
      const s = run.paper;
      if (s === null) return null;
      const parts = [
        `${count(s.created, "créé")}, ${count(s.advanced, "avancé")}, ${count(s.unchanged, "inchangé")}, ` +
          `${formatCount(s.pending_inception)} en attente`,
      ];
      if (s.failed.length > 0) parts.push(`en échec : ${s.failed.join(", ")}`);
      parts.push(
        s.signals_written && s.signal_date !== null ? `signaux du ${formatDate(s.signal_date)}` : "aucun signal écrit",
      );
      return { exitCode: s.exit_code, summary: parts.join(" ; ") };
    }
  }
}

/** Statut d'une étape d'un run : absente (« — »), réussie (code 0) ou en échec (code 1). */
export function stepStatus(run: HealthRun, step: Step): StepStatus {
  const s = summaryOf(run, step);
  if (s === null) return { kind: "absent" };
  return { kind: s.exitCode === 0 ? "ok" : "failed", ...s };
}

/** « N avertissements non affichés » si la liste exportée est tronquée, `null` sinon. */
export function warningsNote(truncated: number): string | null {
  if (truncated <= 0) return null;
  return `${count(truncated, "avertissement")} non ${truncated > 1 ? "affichés" : "affiché"}`;
}

/** Libellé de chaque règle de qualité non bloquante (F02 R3). */
export const RULE_LABELS: Readonly<Record<ValidateWarning["rule"], string>> = {
  missing_session: "Séance manquante",
  large_move: "Variation forte",
  zero_volume: "Volume nul",
  stale: "Cours inchangé",
  missing_file: "Fichier absent",
};

export interface WarningRow {
  symbol: string;
  rule: string;
  period: string; // une séance, une plage « début → fin », ou « — »
  detail: string; // variation signée, nombre de séances, ou « — »
}

/** Cellules d'un avertissement qualité (R22) ; valeur absente → « — ». */
export function warningRow(w: ValidateWarning): WarningRow {
  const period =
    w.start === null ? EMPTY : w.end === null || w.end === w.start ? formatDate(w.start) : `${formatDate(w.start)} → ${formatDate(w.end)}`;
  const value = w.value ?? null;
  const detail =
    value === null
      ? EMPTY
      : w.rule === "large_move"
        ? formatPercent(value, { signed: true })
        : w.rule === "missing_session" || w.rule === "stale"
          ? count(value, "séance")
          : EMPTY;
  return { symbol: w.symbol, rule: RULE_LABELS[w.rule], period, detail };
}
