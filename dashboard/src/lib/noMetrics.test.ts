/**
 * Garde-fou P2 (spec F09, plan M3) : les modules M3 de `lib/` mettent en forme les valeurs
 * exportées et ne calculent aucune métrique (ni écart-type, ni moyenne, ni puissance…).
 * Lecture des sources (commentaires retirés) par `import.meta.glob` de Vite.
 */
import { describe, expect, it } from "vitest";

const SOURCES = import.meta.glob<string>(
  ["./base100.ts", "./portfolio.ts", "./models.ts", "./health.ts", "./signals.ts", "./leaderboard.ts"],
  { query: "?raw", import: "default", eager: true },
);

const FORBIDDEN: readonly [RegExp, string][] = [
  [/Math\.(sqrt|pow|log|exp|cbrt|hypot)\b/, "fonction mathématique de calcul de métrique"],
  [/\*\*/, "puissance"],
  [/\b(mean|average|variance|stdev|std|volatility_of)\s*\(/i, "statistique"],
  [/\.reduce(Right)?\s*\(/, "agrégation"],
];

function stripComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
}

describe("modules M3 de lib/ sans calcul de métrique (P2)", () => {
  it("lit les six modules", () => {
    expect(Object.keys(SOURCES)).toHaveLength(6);
  });

  for (const [path, source] of Object.entries(SOURCES)) {
    it(`${path} ne contient aucun motif interdit`, () => {
      const code = stripComments(source);
      for (const [pattern, what] of FORBIDDEN) expect(pattern.test(code), `${path} : ${what}`).toBe(false);
    });
  }
});
