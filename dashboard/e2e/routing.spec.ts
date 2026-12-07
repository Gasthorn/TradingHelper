/** Routage par hash, liens profonds et page introuvable (spec F09 — R1). */
import { expect, gotoRoute, test, useFixture } from "./support";

test.beforeEach(async ({ page }) => {
  await useFixture(page, "m1");
});

test("un lien profond rechargé affiche la page demandée", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");
  await expect(page.getByRole("heading", { level: 1, name: "AAPL" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "AAPL" })).toBeVisible();
});

test("la navigation par hash change de page sans rechargement", async ({ page }) => {
  await gotoRoute(page, "#/inconnu");
  await page.evaluate(() => {
    (window as unknown as { marker: number }).marker = 1;
  });

  await page.getByRole("link", { name: "Retour à l'accueil" }).click();
  await expect(page).toHaveURL(/#\/$/);
  await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { marker?: number }).marker)).toBe(1);
});

for (const hash of ["#/inconnu", "#/portfolio/inconnu", "#/portfolio/", "#/models/x", "#/ticker/"]) {
  test(`${hash} affiche « Page introuvable » avec un lien vers l'Overview`, async ({ page }) => {
    await gotoRoute(page, hash);

    await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Retour à l'accueil" })).toHaveAttribute("href", "#/");
  });
}

const M3_PAGES = [
  { hash: "#/portfolios", title: "Portefeuilles", nav: "Portefeuilles" },
  { hash: "#/portfolio/buy_hold", title: "Portefeuille buy_hold", nav: null },
  { hash: "#/models", title: "Modèles", nav: "Modèles" },
  { hash: "#/health", title: "Santé", nav: "Santé" },
] as const;

for (const { hash, title } of M3_PAGES) {
  test(`fixture m3 : le lien profond ${hash} rechargé affiche sa page (R1)`, async ({ page }) => {
    await useFixture(page, "m3");
    await gotoRoute(page, hash);
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toHaveCount(0);
  });
}

test("fixture m3 : un portefeuille absent du manifest affiche « Page introuvable » (R20)", async ({ page }) => {
  await useFixture(page, "m3");
  for (const hash of ["#/portfolio/inconnu", "#/portfolio/BUY_HOLD"]) {
    await gotoRoute(page, hash);
    await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toBeVisible();
  }
});

test("la navigation de l'en-tête mène aux quatre pages et marque la page courante", async ({ page }) => {
  await useFixture(page, "m3");
  await gotoRoute(page, "#/");
  const nav = page.getByRole("navigation", { name: "Navigation principale" });
  await expect(nav.getByRole("link")).toHaveText(["Vue d'ensemble", "Portefeuilles", "Modèles", "Santé"]);
  await expect(nav.getByRole("link", { name: "Vue d'ensemble" })).toHaveAttribute("aria-current", "page");

  for (const { hash, title, nav: label } of M3_PAGES) {
    if (label === null) continue;
    await nav.getByRole("link", { name: label }).click();
    await expect(page).toHaveURL(new RegExp(`${hash}$`));
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await expect(nav.getByRole("link", { name: label })).toHaveAttribute("aria-current", "page");
    await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
  }
});

test("la fiche d'un ticker et un portefeuille ne marquent aucun lien comme courant", async ({ page }) => {
  await useFixture(page, "m3");
  const nav = page.getByRole("navigation", { name: "Navigation principale" });
  await gotoRoute(page, "#/ticker/AAPL");
  await expect(nav.locator('[aria-current="page"]')).toHaveCount(0);
  await gotoRoute(page, "#/portfolio/buy_hold");
  await expect(nav.getByRole("link", { name: "Portefeuilles" })).toHaveAttribute("aria-current", "page");
});

test("la navigation s'utilise au clavier", async ({ page }) => {
  await useFixture(page, "m3");
  await gotoRoute(page, "#/");
  const link = page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: "Santé" });
  await link.focus();
  await expect(link).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1, name: "Santé" })).toBeVisible();
});

test("l'en-tête porte le titre du site et un lien vers l'accueil", async ({ page }) => {
  await gotoRoute(page, "#/ticker/AAPL");

  const header = page.getByRole("banner");
  await expect(header.getByRole("link", { name: "TradingHelper" })).toHaveAttribute("href", "#/");
  await expect(page).toHaveTitle("TradingHelper");
});
