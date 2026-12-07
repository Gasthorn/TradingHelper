import { describe, expect, it } from "vitest";

import { NAV_ITEMS, navPageOf, parseHash, portfolioHash, tickerHash } from "./routes";

describe("tickerHash", () => {
  it.each(["AAPL", "BRK.B", "BRK-B"])("fait l'aller-retour avec parseHash pour %s", (symbol) => {
    expect(parseHash(tickerHash(symbol))).toEqual({ page: "ticker", symbol });
  });
});

describe("parseHash — Overview (R1)", () => {
  it.each(["", "#", "#/", "#//"])("%j → overview", (hash) => {
    expect(parseHash(hash)).toEqual({ page: "overview" });
  });
});

describe("parseHash — Ticker (R1, R14)", () => {
  it("lit le symbole", () => {
    expect(parseHash("#/ticker/AAPL")).toEqual({ page: "ticker", symbol: "AAPL" });
  });

  it("ignore la casse (majuscules)", () => {
    expect(parseHash("#/ticker/brk.b")).toEqual({ page: "ticker", symbol: "BRK.B" });
  });

  it("décode un symbole encodé", () => {
    expect(parseHash("#/ticker/BRK%2DB")).toEqual({ page: "ticker", symbol: "BRK-B" });
    expect(parseHash("#/ticker/brk%2db")).toEqual({ page: "ticker", symbol: "BRK-B" });
  });

  it("tolère une barre finale", () => {
    expect(parseHash("#/ticker/AAPL/")).toEqual({ page: "ticker", symbol: "AAPL" });
  });

  it("refuse un encodage invalide sans lever d'exception", () => {
    expect(parseHash("#/ticker/%E0%A4%A")).toEqual({ page: "not_found" });
  });

  it("refuse un symbole vide ou un segment de trop", () => {
    expect(parseHash("#/ticker/")).toEqual({ page: "not_found" });
    expect(parseHash("#/ticker")).toEqual({ page: "not_found" });
    expect(parseHash("#/ticker/%20")).toEqual({ page: "not_found" });
    expect(parseHash("#/ticker/AAPL/extra")).toEqual({ page: "not_found" });
  });
});

describe("parseHash — pages M3 (R1)", () => {
  it.each([
    ["#/portfolios", "portfolios"],
    ["#/portfolios/", "portfolios"],
    ["#/models", "models"],
    ["#/health", "health"],
  ] as const)("%j → %s", (hash, page) => {
    expect(parseHash(hash)).toEqual({ page });
  });

  it("lit l'identifiant d'un portefeuille sans changer sa casse (R20)", () => {
    expect(parseHash("#/portfolio/buy_hold")).toEqual({ page: "portfolio", id: "buy_hold" });
    expect(parseHash("#/portfolio/Buy_Hold")).toEqual({ page: "portfolio", id: "Buy_Hold" });
    expect(parseHash("#/portfolio/lgbm_dir5/")).toEqual({ page: "portfolio", id: "lgbm_dir5" });
  });

  it("décode un identifiant encodé", () => {
    expect(parseHash("#/portfolio/a%20b")).toEqual({ page: "portfolio", id: "a b" });
  });

  it("refuse un identifiant vide, mal encodé ou un segment de trop", () => {
    for (const hash of ["#/portfolio", "#/portfolio/", "#/portfolio/%20", "#/portfolio/%E0%A4%A", "#/portfolio/a/b"]) {
      expect(parseHash(hash)).toEqual({ page: "not_found" });
    }
  });

  it("refuse un segment de trop sur les pages sans paramètre", () => {
    for (const hash of ["#/portfolios/buy_hold", "#/models/x", "#/health/x"]) {
      expect(parseHash(hash)).toEqual({ page: "not_found" });
    }
  });
});

describe("portfolioHash", () => {
  it.each(["buy_hold", "lgbm_dir5", "a b", "x/y"])("fait l'aller-retour avec parseHash pour %j", (id) => {
    expect(parseHash(portfolioHash(id))).toEqual({ page: "portfolio", id });
  });
});

describe("NAV_ITEMS (R1)", () => {
  it("liste les quatre pages principales dans l'ordre, chaque hash menant à sa page", () => {
    expect(NAV_ITEMS.map((item) => [item.page, item.label])).toEqual([
      ["overview", "Vue d'ensemble"],
      ["portfolios", "Portefeuilles"],
      ["models", "Modèles"],
      ["health", "Santé"],
    ]);
    for (const item of NAV_ITEMS) expect(parseHash(item.hash)).toEqual({ page: item.page });
  });
});

describe("navPageOf", () => {
  it("marque Portefeuilles sur la page d'un portefeuille, rien sur un ticker ou une page introuvable", () => {
    expect(navPageOf({ page: "overview" })).toBe("overview");
    expect(navPageOf({ page: "health" })).toBe("health");
    expect(navPageOf({ page: "portfolio", id: "buy_hold" })).toBe("portfolios");
    expect(navPageOf({ page: "ticker", symbol: "AAPL" })).toBeNull();
    expect(navPageOf({ page: "not_found" })).toBeNull();
  });
});

describe("parseHash — routes inconnues (R1)", () => {
  it.each(["#/inconnu", "#/portfolio", "#/model", "#ticker/AAPL", "#/TICKER/AAPL", "#/Portfolios", "#portfolios"])(
    "%j → not_found",
    (hash) => {
      expect(parseHash(hash)).toEqual({ page: "not_found" });
    },
  );
});
