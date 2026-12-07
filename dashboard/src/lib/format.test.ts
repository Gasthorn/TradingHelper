import { describe, expect, it } from "vitest";

import {
  EMPTY,
  METRIC_LABELS,
  METRIC_NAMES,
  changeParts,
  formatAmount,
  formatCount,
  formatConfidence,
  formatDate,
  formatDecimal,
  formatMetric,
  formatPercent,
  formatPrice,
  formatSigned,
} from "./format";

/** Séparateurs attendus, explicites pour ne pas dépendre de la version d'ICU (R11). */
const THIN = "\u202f"; // espace fine insécable : séparateur de milliers
const NBSP = "\u00a0"; // espace insécable : avant $ et %
const MINUS = "\u2212"; // signe moins typographique

describe("EMPTY", () => {
  it("est un tiret cadratin", () => {
    expect(EMPTY).toBe("—");
  });
});

describe("formatPrice (R11)", () => {
  it("affiche 2 décimales au-dessus de 1 $", () => {
    expect(formatPrice(232.4)).toBe(`232,40${NBSP}$`);
  });

  it("affiche 4 décimales sous 1 $ (cours anciens ajustés des splits)", () => {
    expect(formatPrice(0.1234)).toBe(`0,1234${NBSP}$`);
  });

  it("sépare les milliers par une espace fine insécable", () => {
    expect(formatPrice(1234.5)).toBe(`1${THIN}234,50${NBSP}$`);
  });

  it("bascule à 2 décimales dès 1 $ exactement", () => {
    expect(formatPrice(1)).toBe(`1,00${NBSP}$`);
  });

  it("affiche — pour null", () => {
    expect(formatPrice(null)).toBe(EMPTY);
  });
});

describe("formatAmount (R11)", () => {
  it("affiche un montant à 2 décimales avec séparateur de milliers et devise", () => {
    expect(formatAmount(1234.56)).toBe(`1${THIN}234,56${NBSP}$`);
  });

  it("affiche un montant négatif avec le signe moins typographique", () => {
    expect(formatAmount(-10012.4)).toBe(`${MINUS}10${THIN}012,40${NBSP}$`);
  });

  it("affiche — pour null", () => {
    expect(formatAmount(null)).toBe(EMPTY);
  });
});

describe("formatPercent (R11)", () => {
  it("affiche un ratio en pourcentage à 2 décimales, sans signe par défaut", () => {
    expect(formatPercent(0.0063)).toBe(`0,63${NBSP}%`);
    expect(formatPercent(-0.14)).toBe(`${MINUS}14,00${NBSP}%`);
  });

  it("signe les variations", () => {
    expect(formatPercent(0.0063, { signed: true })).toBe(`+0,63${NBSP}%`);
    expect(formatPercent(-0.012, { signed: true })).toBe(`${MINUS}1,20${NBSP}%`);
  });

  it("n'affiche aucun signe pour une valeur arrondie à zéro", () => {
    expect(formatPercent(0, { signed: true })).toBe(`0,00${NBSP}%`);
    expect(formatPercent(-0.00001, { signed: true })).toBe(`0,00${NBSP}%`);
    expect(formatPercent(-0.00001)).toBe(`0,00${NBSP}%`);
  });

  it("affiche — pour null", () => {
    expect(formatPercent(null)).toBe(EMPTY);
    expect(formatPercent(null, { signed: true })).toBe(EMPTY);
  });
});

describe("formatConfidence (R11)", () => {
  it("affiche la confiance en pourcentage entier", () => {
    expect(formatConfidence(0.67)).toBe(`67${NBSP}%`);
    expect(formatConfidence(0.384)).toBe(`38${NBSP}%`);
    expect(formatConfidence(1)).toBe(`100${NBSP}%`);
  });

  it("affiche — pour null", () => {
    expect(formatConfidence(null)).toBe(EMPTY);
  });
});

describe("formatDate (R11)", () => {
  it("affiche une date de séance en JJ/MM/AAAA sans conversion de fuseau", () => {
    expect(formatDate("2026-11-23")).toBe("23/11/2026");
    expect(formatDate("2010-01-04")).toBe("04/01/2010");
  });

  it("affiche — pour null", () => {
    expect(formatDate(null)).toBe(EMPTY);
  });
});

describe("valeurs non finies", () => {
  it("affiche — plutôt que NaN ou Infinity", () => {
    expect(formatPrice(Number.NaN)).toBe(EMPTY);
    expect(formatPercent(Number.POSITIVE_INFINITY)).toBe(EMPTY);
  });
});

describe("changeParts (R8 : jamais la couleur seule)", () => {
  it("donne flèche ▲, signe + et direction up pour une hausse", () => {
    expect(changeParts(0.0063)).toEqual({ direction: "up", arrow: "▲", text: `+0,63${NBSP}%` });
  });

  it("donne flèche ▼, signe − et direction down pour une baisse", () => {
    expect(changeParts(-0.012)).toEqual({ direction: "down", arrow: "▼", text: `${MINUS}1,20${NBSP}%` });
  });

  it("ne donne ni flèche ni signe pour une variation arrondie à zéro", () => {
    expect(changeParts(0.00001)).toEqual({ direction: "flat", arrow: "", text: `0,00${NBSP}%` });
  });

  it("donne — pour une variation indisponible (une seule barre)", () => {
    expect(changeParts(null)).toEqual({ direction: "none", arrow: "", text: EMPTY });
  });
});

describe("formatDecimal (ratios sans unité : Sharpe)", () => {
  it("affiche 2 décimales en fr-FR", () => {
    expect(formatDecimal(1.1)).toBe("1,10");
    expect(formatDecimal(-0.456)).toBe(`${MINUS}0,46`);
  });

  it("affiche — pour null", () => {
    expect(formatDecimal(null)).toBe(EMPTY);
  });
});

describe("formatCount (R11)", () => {
  it("écrit un entier avec séparateur de milliers (espace fine insécable)", () => {
    expect(formatCount(7257)).toBe("7 257");
    expect(formatCount(0)).toBe("0");
    expect(formatCount(null)).toBe("—");
  });
});

describe("METRIC_NAMES, METRIC_LABELS et formatMetric (R11, R19, R21)", () => {
  it("couvre les 14 métriques du contrat, dans son ordre", () => {
    expect(METRIC_NAMES).toEqual([
      "total_return",
      "cagr",
      "volatility",
      "sharpe",
      "sortino",
      "max_drawdown",
      "max_drawdown_duration",
      "calmar",
      "hit_rate",
      "turnover",
      "exposure",
      "beta",
      "alpha",
      "excess_vs_buy_hold",
    ]);
    for (const name of METRIC_NAMES) expect(METRIC_LABELS[name]).not.toBe("");
  });

  it("formate chaque métrique selon son unité", () => {
    expect(formatMetric("cagr", 0.1234)).toBe("12,34 %");
    expect(formatMetric("max_drawdown", -0.2)).toBe("−20,00 %");
    expect(formatMetric("sharpe", 1.17)).toBe("1,17");
    expect(formatMetric("sharpe", -0.42)).toBe("−0,42");
    expect(formatMetric("max_drawdown_duration", 42)).toBe("42 séances");
    expect(formatMetric("max_drawdown_duration", 1)).toBe("1 séance");
    expect(formatMetric("turnover", 3.25)).toBe("3,25");
  });

  it("affiche « — » pour une métrique nulle ou absente", () => {
    expect(formatMetric("sharpe", null)).toBe("—");
    expect(formatMetric("sharpe", undefined)).toBe("—");
  });
});

describe("formatSigned (R18, R8)", () => {
  it("écrit toujours le signe, 4 décimales par défaut", () => {
    expect(formatSigned(0.0812)).toBe("+0,0812");
    expect(formatSigned(-0.0541)).toBe("−0,0541");
    expect(formatSigned(1.5, 2)).toBe("+1,50");
    expect(formatSigned(0)).toBe("0,0000");
    expect(formatSigned(null)).toBe("—");
  });
});
