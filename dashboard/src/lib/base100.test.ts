import { describe, expect, it } from "vitest";

import { base100 } from "./base100";

describe("base100 (R19)", () => {
  it("ramène la première valeur à 100 et conserve les proportions", () => {
    expect(base100([10_000, 11_000, 9_500])).toEqual([100, 110, 95]);
  });

  it("garde une série d'un seul point", () => {
    expect(base100([12_345.67])).toEqual([100]);
  });

  it("renvoie null pour une série vide ou une première valeur nulle ou négative", () => {
    expect(base100([])).toBeNull();
    expect(base100([0, 10])).toBeNull();
    expect(base100([-5, 10])).toBeNull();
  });

  it("ne modifie pas l'entrée", () => {
    const equity = [200, 300];
    base100(equity);
    expect(equity).toEqual([200, 300]);
  });
});
