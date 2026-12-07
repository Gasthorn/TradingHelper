/**
 * Routage par hash (spec F09 — R1, R14, R20). Module pur : `parseHash(location.hash)`.
 * Pages M1 : Overview, Ticker ; pages M3 : Portfolios, Portfolio, Models, Health.
 */

export type Route =
  | { page: "overview" }
  | { page: "ticker"; symbol: string } // décodé, en majuscules
  | { page: "portfolios" }
  | { page: "portfolio"; id: string } // décodé, casse conservée (comparé tel quel au manifest)
  | { page: "models" }
  | { page: "health" }
  | { page: "not_found" };

/** Pages de la navigation principale (en-tête). */
export type NavPage = "overview" | "portfolios" | "models" | "health";

export const NAV_ITEMS: readonly { page: NavPage; hash: string; label: string }[] = [
  { page: "overview", hash: "#/", label: "Vue d'ensemble" },
  { page: "portfolios", hash: "#/portfolios", label: "Portefeuilles" },
  { page: "models", hash: "#/models", label: "Modèles" },
  { page: "health", hash: "#/health", label: "Santé" },
];

const NOT_FOUND: Route = { page: "not_found" };

/** Segment décodé et sans espaces de bord ; `null` si vide ou mal encodé (URIError). */
function decodeSegment(raw: string): string | null {
  try {
    const value = decodeURIComponent(raw).trim();
    return value === "" ? null : value;
  } catch {
    return null;
  }
}

/** Route d'un hash (`""`, `"#/"`, `"#/ticker/AAPL"`…). Ne lève jamais d'exception. */
export function parseHash(hash: string): Route {
  const path = hash.startsWith("#") ? hash.slice(1) : hash;
  if (path !== "" && !path.startsWith("/")) return NOT_FOUND;
  const segments = path.split("/").filter((s) => s !== "");
  const [head, param] = segments;

  if (head === undefined) return { page: "overview" };
  if (segments.length === 1) {
    if (head === "portfolios" || head === "models" || head === "health") return { page: head };
    return NOT_FOUND;
  }
  if (segments.length === 2 && param !== undefined) {
    const value = decodeSegment(param);
    if (value === null) return NOT_FOUND;
    if (head === "ticker") return { page: "ticker", symbol: value.toUpperCase() };
    if (head === "portfolio") return { page: "portfolio", id: value };
  }
  return NOT_FOUND;
}

/** Lien de navigation marqué comme courant pour une route (`null` : aucun). */
export function navPageOf(route: Route): NavPage | null {
  switch (route.page) {
    case "overview":
    case "portfolios":
    case "models":
    case "health":
      return route.page;
    case "portfolio":
      return "portfolios";
    case "ticker":
    case "not_found":
      return null;
  }
}

/** Hash de la fiche d'un symbole (lien depuis l'Overview). */
export function tickerHash(symbol: string): string {
  return `#/ticker/${encodeURIComponent(symbol)}`;
}

/** Hash de la page d'un portefeuille (lien depuis le leaderboard et Portfolios). */
export function portfolioHash(id: string): string {
  return `#/portfolio/${encodeURIComponent(id)}`;
}
