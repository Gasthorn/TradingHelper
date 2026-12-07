/** Bandeau d'avertissement P8 (spec F09 — R5). */
import { DISCLAIMER, expect, gotoRoute, test, useFixture } from "./support";

for (const [fixture, hash] of [
  ["m1", "#/"],
  ["m1", "#/ticker/AAPL"],
  ["m1", "#/inconnu"],
  ["m3", "#/portfolios"],
  ["m3", "#/portfolio/lgbm_dir5"],
  ["m3", "#/models"],
  ["m3", "#/health"],
] as const) {
  test(`le texte exact de P8 est affiché sur ${hash} (${fixture})`, async ({ page }) => {
    await useFixture(page, fixture);
    await gotoRoute(page, hash);

    await expect(page.getByRole("note")).toHaveText(DISCLAIMER);
    await expect(page.getByRole("note")).toBeVisible();
  });
}
