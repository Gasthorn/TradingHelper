# Tâches — F09 Dashboard GitHub Pages (M1, M3)

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> **Portée M1** (décision 4 du plan) : R13 et R18 ne sont couvertes que pour leur état vide M1 ; R19–R22 sont découpées
> dans la section **Tâches M3** (T27–T43, plan M3 du 2026-12-07) en fin de fichier.
> Aucun test ne fait d'appel réseau : `pytest` tourne sous `--disable-socket`, Playwright sert les données par
> interception (`**/data/**`) depuis `dashboard/tests/fixtures/`. Seule T26 utilise des données réelles, en manuel.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest` sortent en 0.
> « Qualité dashboard verte » = `npm run lint && npm run typecheck && npm test && npm run build && npm run check:dist`
> sortent en 0 (dans `dashboard/` ; `npm test` existe à partir de T1).
> « E2e vert » = `npm run test:e2e` sort en 0 (à partir de T10).

## Logique pure (`dashboard/src/lib/`, Vitest)

- [x] **T1** Vitest et URL des données — R23, R2, R10
  - Tests : `src/lib/urls.test.ts` : `dataUrl` (`${base}data/${path}?v=${sha256}`), base `/` et `/TradingHelper/`,
    chemin imbriqué `tickers/AAPL.json`, `MANIFEST_PATH`.
  - Fichiers : `dashboard/package.json` (devDependency `vitest`, script `test`), `package-lock.json`,
    `dashboard/vite.config.ts` (section `test` : environnement `node`, `src/**/*.test.ts` ; deux projets Vitest dont le
    fichier de setup fixe `process.env.TZ` à `America/Los_Angeles` puis `Pacific/Auckland`), `dashboard/tsconfig.json`
    (types `vitest`), `dashboard/src/lib/urls.ts`.
  - Fini quand : `npm test` exécute les tests sous les deux fuseaux et sort en 0 ; qualité dashboard verte.
  - Fait (2026-11-25) : `vitest` 5.1.2 ; fuseau passé par `test.env.TZ` de chaque projet (pas de fichier de setup),
    vérifié par `urls.test.ts` ; `tsconfig.json` inchangé (imports explicites depuis `vitest`, pas de globales).
    12 tests (6 × 2 fuseaux).

- [x] **T2** [P] Formats `fr-FR` — R11, R8
  - Tests : `src/lib/format.test.ts` : `232,40 $`, `0,1234 $` (prix < 1), `1 234,56 $` (séparateur de milliers
    normalisé en espace insécable, vérifié explicitement), `+0,63 %`, `−1,20 %`, `67 %`, `23/11/2026`, `null` → `—`
    pour chaque fonction ; flèche ▲/▼ et signe d'une variation (`changeParts`).
  - Fichiers : `dashboard/src/lib/format.ts`, `dashboard/src/lib/format.test.ts`.
  - Fini quand : tests verts sous les deux fuseaux ; qualité dashboard verte.
  - Fait (2026-11-25) : séparateurs fixés dans le code, pas par `Intl` (sortie variable selon ICU, « $US » pour le
    dollar) : milliers U+202F, avant `$`/`%` U+00A0, moins U+2212 ; aucun signe pour une valeur arrondie à zéro ;
    valeur non finie → « — ». 44 tests (22 × 2 fuseaux).

- [x] **T3** Dates civiles et fraîcheur — R6, R11
  - Tests : `src/lib/dates.test.ts` : `dayNumber`/`fromDayNumber` aller-retour (y compris 29 février) ;
    `todayInNewYork` (instant 2026-11-24T03:00Z → `2026-11-23`) ; `lastAssumedSession` (lundi → vendredi précédent,
    samedi → vendredi) ; `sessionsBehind` (même semaine, à cheval sur un week-end, férié compté comme séance,
    `d >= S'` → 0) ; `freshness` (`null` → `none`, retard 3 → `fresh`, 4 → `stale`) ; une date de séance n'est jamais
    décalée sous les deux fuseaux de test.
  - Fichiers : `dashboard/src/lib/dates.ts` (sans `periodStart`, en T4), `dashboard/src/lib/dates.test.ts`.
  - Fini quand : tests verts sous les deux fuseaux ; `dates.ts` n'appelle jamais `new Date("YYYY-MM-DD")`
    (test `dates.test.ts::no_string_date_parsing` sur le source) ; qualité dashboard verte.
  - Fait (2026-11-25) : retard calculé par formule (jours ouvrés avant un numéro de jour), sans boucle ; contrôle
    du source par import `?raw`, commentaires retirés avant analyse ; `dayNumber` refuse une date mal formée ou
    inexistante (`RangeError`). 54 tests (27 × 2 fuseaux).

- [x] **T4** Périodes et séries — R16, R15
  - Tests : `dates.test.ts::periodStart` (1M depuis le 2026-11-23 → 2026-10-23 ; depuis le 31 mars → 28/29 février ;
    1A, 5A ; Max → `null`) ; `src/lib/series.test.ts` : `periodWindow` (fenêtre exacte, historique plus court que la
    période → série complète, Max), `linePoints` (exclut les `null`, respecte la fenêtre), `isAllNull`.
  - Fichiers : `dashboard/src/lib/dates.ts` (`Period`, `periodStart`), `dashboard/src/lib/series.ts`,
    `dashboard/src/lib/series.test.ts`.
  - Fini quand : tests verts ; qualité dashboard verte.
  - Fait (2026-11-25) : `periodStart` en arithmétique de mois (jour borné à la fin du mois), `PERIODS` exporté
    pour le sélecteur ; `periodWindow` par recherche dichotomique (ordre lexical des dates) ; série vide → fenêtre
    `{ from: 0, to: -1 }`. 34 tests ajoutés (17 × 2 fuseaux).

- [x] **T5** [P] Routes — R1, R14
  - Tests : `src/lib/routes.test.ts` : `#/`, `''`, `#` → overview ; `#/ticker/AAPL` ; `#/ticker/brk.b` → `BRK.B` ;
    `#/ticker/BRK%2DB` → `BRK-B` ; encodage invalide (`%E0%A4%A`) → `not_found` ; `#/ticker/` vide, `#/inconnu`,
    `#/portfolios`, `#/portfolio/x`, `#/models`, `#/health` → `not_found` (non livrées en M1) ; barre finale tolérée.
  - Fichiers : `dashboard/src/lib/routes.ts`, `dashboard/src/lib/routes.test.ts`.
  - Fini quand : tests verts ; qualité dashboard verte.
  - Fait (2026-11-25) : `parseHash` ne lève jamais (encodage invalide → `not_found`) ; noms de route sensibles à la
    casse, symbole mis en majuscules ; ajout de `tickerHash` (lien Overview → fiche, aller-retour testé).
    40 tests (20 × 2 fuseaux).

- [x] **T6** [P] Marqueurs et enrichissement P8 — R17
  - Tests : `src/lib/markers.test.ts` : `strategyOptions` (uniques, triées, vide → `[]`) ; `visibleMarkers` filtre par
    stratégie, exclut les dates absentes de la série sans erreur, ajoute `modelId`/`sharpeOos` depuis
    `manifest.strategies`, `known: false` et valeurs `null` pour une stratégie inconnue ; ordre conservé (date puis
    stratégie).
  - Fichiers : `dashboard/src/lib/markers.ts`, `dashboard/src/lib/markers.test.ts`.
  - Fini quand : tests verts ; qualité dashboard verte.
  - Fait (2026-11-25) : stratégie `null` = toutes ; entrées non modifiées (test). 18 tests (9 × 2 fuseaux).

- [x] **T7** [P] Préférence de thème — R7
  - Tests : `src/lib/theme.test.ts` : `parsePreference` (`light`, `dark`, `system`, `null`, valeur inconnue → `system`) ;
    `resolveTheme` (4 combinaisons + `system`) ; `THEME_KEY` stable.
  - Fichiers : `dashboard/src/lib/theme.ts`, `dashboard/src/lib/theme.test.ts`.
  - Fini quand : tests verts ; qualité dashboard verte.
  - Fait (2026-11-25) : ajout de `THEME_PREFERENCES` et `nextPreference` (ordre de la bascule système → clair →
    sombre). 32 tests (16 × 2 fuseaux).

- [x] **T8** Chargeur de données — R2, R3
  - Tests : `src/data/loader.test.ts` (fetch injecté) : manifest demandé avec `cache: "no-cache"` ; fichier demandé à
    l'URL `?v=` du manifest ; deuxième `loadFile` du même chemin sans nouvel appel ; `DataError` `missing` (HTTP 404,
    chemin absent de `manifest.files`), `invalid_json`, `schema_version` (valeur 2) avec `path` renseigné.
  - Fichiers : `dashboard/src/data/loader.ts`, `dashboard/src/data/loader.test.ts`, `dashboard/vite.config.ts`
    (inclure `src/data/**/*.test.ts`).
  - Fini quand : tests verts ; qualité dashboard verte.
  - Fait (2026-11-25) : fabrique `createDataLoader(base, fetchFn)` (cache isolé par test) + instance `dataLoader`
    de l'application, au lieu de fonctions libres ; échec réseau classé `missing` ; une erreur n'est pas mise en
    cache (réessai possible). `vite.config.ts` inchangé (`src/**/*.test.ts` couvre déjà `src/data/`).
    34 tests (17 × 2 fuseaux).

## Fixtures d'export

- [x] **T9** Fixtures `empty`, `m1`, `m1-signals` — R24
  - Tests : `tests/test_dashboard_fixtures.py::test_fixtures_up_to_date[empty|m1|m1-signals]` (régénération dans
    `tmp_path` identique octet pour octet au dossier commité ; message d'échec donnant la commande de régénération),
    `::test_fixtures_match_json_schemas` (chaque fichier validé par son `schemas/*.schema.json`, Draft 2020-12),
    `::test_m1_fixture_content` (AAPL contient le 2026-11-19, le 2026-11-20 et le 2026-11-23 ; BRK.B a `sma200`
    entièrement `null` ; NVDA a un cours < 1 $ ; SPY est le benchmark), `::test_empty_fixture_has_no_data`
    (`data_as_of: null`, aucun `tickers/`), `::test_m1_signals_markers` (BUY 20/11 et SELL 23/11 sur AAPL).
  - Fichiers : `tests/dashboard_fixtures.py` (univers dédié AAPL, BRK.B, NVDA + benchmark SPY ; prix synthétiques
    seedés via `tests/synthetic.py` ; rapports et signaux de `tests/fixtures/export/` ; `export()` de F08 avec
    `FROZEN_NOW` et `FROZEN_SHA` ; `python -m tests.dashboard_fixtures [--check]`),
    `tests/test_dashboard_fixtures.py`, `dashboard/tests/fixtures/{empty,m1,m1-signals}/` (générés).
  - Fini quand : tests verts ; régénérer deux fois ne produit aucun diff git ; qualité verte.
  - Fait (2026-11-25) : rendu par `render_files` (pur) puis `replace_dir` de F08, plutôt que `export()` (pas de
    config ni de dossier de données à préparer) ; commande `uv run python tests/dashboard_fixtures.py [--check]`
    (le dossier `tests/` n'est pas un paquet : `-m tests.dashboard_fixtures` impossible) ; seed 9, horloge
    2026-11-23T22:50Z. 17 fichiers, 243 Ko ; `--check` sort en 0 après régénération. 9 tests.

## Tests de bout en bout et coque de l'application

- [x] **T10** Infrastructure Playwright — R25, R5
  - Tests : `e2e/disclaimer.spec.ts::exact P8 text on home` (sur la page actuelle) ; `e2e/support.spec.ts` :
    `useFixture` sert `dashboard/tests/fixtures/m1/manifest.json` à `<base>data/manifest.json` ; `failFile` renvoie 404
    ou du JSON invalide ; la collecte d'erreurs console fait échouer un test qui déclenche `console.error`.
  - Fichiers : `dashboard/package.json` (devDependency `@playwright/test`, script `test:e2e` qui construit `dist/` et
    `dist-base/` puis lance Playwright), `package-lock.json`, `dashboard/playwright.config.ts` (Chromium ; serveurs
    `vite preview` sur 4173 base `/` et 4174 base `/TradingHelper/` ; projets `desktop` et `mobile` 375 × 812),
    `dashboard/e2e/support.ts`, `dashboard/e2e/disclaimer.spec.ts`, `dashboard/e2e/support.spec.ts`,
    `dashboard/tsconfig.json` (inclure `e2e/`, `playwright.config.ts`), `dashboard/eslint.config.js` (ignorer
    `test-results/`, `playwright-report/`, `dist-*/`), `.gitignore` (mêmes dossiers sous `dashboard/`).
  - Fini quand : e2e vert en local ; `git check-ignore dashboard/test-results dashboard/dist-base` les retourne ;
    qualité dashboard verte.
  - Fait (2026-11-25) : `@playwright/test` 1.65.1, Chromium seul. Écarts : configuration dans
    `e2e/playwright.config.ts` avec `e2e/tsconfig.json` (types Playwright isolés de `src/`, `typecheck` vérifie les
    deux projets) au lieu de la racine ; builds e2e par `scripts/build-e2e.mjs` (API Vite, portable sous Windows) ;
    projets `desktop`, `mobile` (375 × 812, `mobile.spec.ts`) et `base` (`/TradingHelper/`, `base.spec.ts`) ;
    `useFixture` sert les fichiers par `route.fulfill({ path })` (aucune dépendance aux types Node) ;
    `consoleErrors.allow(motif)` pour les erreurs attendues ; `gotoRoute`, `freezeClock`. Chemins ignorés ajoutés à
    `test_repo_hygiene.py::IGNORED_PATHS`. 7 tests e2e (dont 2 échecs attendus qui prouvent la détection).

- [x] **T11** Coque : titre, routeur, page introuvable, en-tête — R1, R5, R10
  - Tests : `e2e/routing.spec.ts::deep link reload` (`#/ticker/AAPL` rechargé → page Ticker, encore vide), `::unknown
    route` et `::portfolios not delivered` (« Page introuvable » + lien vers `#/`) ; `e2e/disclaimer.spec.ts` étendu :
    texte exact sur `#/`, `#/ticker/AAPL`, `#/inconnu` ; `npm run check:dist` exige le titre « TradingHelper ».
  - Fichiers : `dashboard/index.html` (titre « TradingHelper », bandeau statique conservé, en-tête retiré du HTML),
    `dashboard/src/main.tsx`, `dashboard/src/App.tsx`, `dashboard/src/hooks/useRoute.ts`,
    `dashboard/src/pages/NotFound.tsx`, `dashboard/src/components/Header.tsx` (titre, navigation),
    `dashboard/scripts/check-dist.mjs`, `specs/features/F00-bootstrap/spec.md` (R12 et son critère : « TradingHelper »,
    décision 1 du plan), `dashboard/src/style.css`.
  - Fini quand : e2e vert ; tous les liens passent par `BASE_URL` ou par un hash ; qualité dashboard verte.
  - Fait (2026-11-25) : `index.html` garde le bandeau statique et monte l'app dans `<div id="app">` (en-tête
    `<header>` + `<main>` rendus par Preact) ; pages Overview et Ticker en squelettes (titre seul), Ticker remonté à
    chaque symbole (`key`) ; `check:dist` exige `<title>` exactement « TradingHelper ». 18 tests e2e (dont 2 échecs
    attendus) ; vérifié dans le navigateur (`#/inconnu`, `#/ticker/brk.b` → `BRK.B`, aucune erreur console).

- [x] **T12** États de chargement, d'erreur et vide — R3, R4
  - Tests : `e2e/errors.spec.ts::manifest missing`, `::overview 404`, `::invalid json`, `::schema_version 2` (message
    nommant le fichier, bandeau et navigation visibles, aucune `pageerror`) ; `e2e/empty.spec.ts::empty fixture no
    data` (« Aucune donnée disponible »).
  - Fichiers : `dashboard/src/data/useData.ts`, `dashboard/src/components/ErrorPanel.tsx`,
    `dashboard/src/components/EmptyState.tsx`, `dashboard/src/components/ErrorBoundary.tsx` (limite d'erreur par page,
    plan « Risques »), `dashboard/src/App.tsx` (chargement du manifest), `dashboard/src/pages/Overview.tsx` (squelette :
    états chargement / erreur / aucune donnée).
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : `useManifest` / `useFile` (résultat obsolète ignoré) ; erreur du manifest affichée sur
    toutes les routes sauf « Page introuvable » ; `ErrorBoundary` par page (clé = route) ; ajout de
    `components/Loading.tsx`. Cas couverts : manifest absent ou d'une autre version, `overview.json` absent,
    illisible ou d'une autre version, navigation après erreur ; fixture `empty` sans autre requête que le
    manifest. 26 tests e2e (dont 2 échecs attendus).

- [x] **T13** Date des données et alerte de fraîcheur — R6
  - Tests : `e2e/freshness.spec.ts` (`page.clock` figée, fixture `m1` à `data_as_of` 2026-11-23) : `::date shown on
    every route` (`23/11/2026` sur `#/`, `#/ticker/AAPL`, `#/inconnu`), `::+3 sessions fresh` (horloge au 2026-11-27,
    New York), `::+4 sessions stale` (horloge au 2026-11-30 → « Données périmées (4 séances) »), `::empty fixture`
    (aucune alerte, « Aucune donnée disponible »).
  - Fichiers : `dashboard/src/components/Header.tsx` (date et badge via `lib/dates.ts::freshness`).
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : « Données au JJ/MM/AAAA » (`<time>`) et badge `role="status"` « Données périmées
    (N séances) » ; rien tant que le manifest n'est pas chargé ou si `data_as_of` est null. Test ajouté : date du
    jour prise à New York (03:00 UTC le samedi = vendredi soir). 7 tests e2e ; vérifié dans le navigateur sur
    l'export local (« Données au 24/11/2026 », pas d'alerte le 25/11).

- [x] **T14** Thème et contrastes — R7, R8
  - Tests : `e2e/theme.spec.ts::toggle without reload` (couleur de fond calculée change), `::persists after reload`,
    `::system follows emulated scheme` (`page.emulateMedia({ colorScheme })`), `::no flash` (`data-theme` posé avant le
    chargement du bundle) ; `e2e/a11y.spec.ts::no contrast violation light|dark` (`@axe-core/playwright`, règle
    `color-contrast`, sur `#/` et `#/inconnu`) ; `::focus visible` (contour visible au clavier sur la bascule).
  - Fichiers : `dashboard/index.html` (script inline de thème), `dashboard/src/hooks/useTheme.ts`,
    `dashboard/src/components/Header.tsx` (bascule à trois états), `dashboard/src/style.css` (variables clair/sombre,
    couleurs haussier/baissier, focus), `dashboard/package.json` (devDependency `@axe-core/playwright`),
    `package-lock.json`, `dashboard/e2e/a11y.spec.ts`, `dashboard/e2e/theme.spec.ts`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : `@axe-core/playwright` 4.14.1. Palette en variables CSS sous `:root` / `:root[data-theme="dark"]`
    (fond, texte, liens, focus, haussier, baissier) ; `:focus-visible` à 3 px ; bascule « Thème : Système / Clair /
    Sombre » (cible de 44 px). Tests ajoutés : valeur stockée invalide → système ; « système » suit le changement de
    `prefers-color-scheme` en direct. `.site-header` passe à la ligne (débordement constaté à 268 px dans le
    navigateur, contrôle 375 px en T20). 16 tests e2e ajoutés ; vérifié dans le navigateur (sombre mémorisé).

## Overview

- [x] **T15** Page Overview — R12, R4, R13 (état vide M1), R2, R8
  - Tests : `e2e/overview.spec.ts::one row per symbol with sparkline` (4 lignes dans l'ordre du manifest, un `<svg>` par
    ligne, cours et variation formatés), `::benchmark flagged` (SPY « indice de référence »), `::row links to ticker`,
    `::change has sign and arrow` ; `e2e/empty.spec.ts::m1 sections empty` (KPIs, leaderboard et derniers signaux en
    état vide) ; `e2e/loading.spec.ts::overview loads only manifest and overview` (aucune requête `tickers/*`).
  - Fichiers : `dashboard/src/pages/Overview.tsx`, `dashboard/src/components/Sparkline.tsx`,
    `dashboard/src/components/Change.tsx`, `dashboard/src/components/ScrollTable.tsx`, `dashboard/src/style.css`.
  - Fini quand : e2e vert ; axe (T14) toujours sans violation sur `#/` avec données ; qualité dashboard verte.
  - Fait (2026-11-25) : tableau « Cours » (symbole-lien, nom, clôture, variation ▲/▼ signée, sparkline SVG avec
    `aria-label`) dans un conteneur défilant focusable ; sections « Indicateurs clés », « Classement des stratégies »
    et « Derniers signaux » vides en M1. Valeurs attendues des tests lues dans la fixture et formatées par
    `lib/format.ts` (`resolveJsonModule` dans `e2e/tsconfig.json`). 49 tests e2e ; vérifié dans le navigateur sur
    l'export réel (21 lignes, seules `manifest.json` et `overview.json` demandées).

## Ticker

- [x] **T16** Page Ticker sans graphique : symbole, sélecteurs, fiche vide — R14, R16, R4, R18 (état vide M1)
  - Tests : `e2e/ticker.spec.ts::brk.b case-insensitive` (`#/ticker/brk.b` → titre `BRK.B`), `::unknown symbol message`
    (`#/ticker/ZZZ` → « Pas de données pour ZZZ », aucune requête `tickers/ZZZ.json`), `::default period 6M`
    (sélecteur), `::strategy selector hidden` (fixture `m1`), `::signal card empty` (« Aucun signal pour l'instant »).
  - Fichiers : `dashboard/src/pages/Ticker.tsx` (résolution, chargement de `tickers/{SYMBOL}.json`, sélecteurs de
    période, d'overlays et de stratégie, emplacement du graphique, légende, fiche signal vide).
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : nom et mention « indice de référence » sous le titre ; période en `radiogroup` (radios
    natives), indicateurs en `fieldset` « Indicateurs », stratégie en `<select>` (« Toutes » + stratégies des
    marqueurs) ; `DEFAULT_PERIOD` / `DEFAULT_OVERLAYS` exportés. Tests ajoutés : seul `tickers/{SYMBOL}.json` est
    demandé, sélecteur visible sur `m1-signals`, fichier ticker absent → message. `vite.config.ts` : le serveur de
    dev ignore `dist-*/`, `test-results/`, `playwright-report/` (rechargements parasites pendant `test:e2e`
    constatés dans le navigateur). 58 tests e2e ; vérifié dans le navigateur sur SPY.

- [x] **T17** Graphique de prix (`lightweight-charts`) — R15, R16, R2, R8
  - Tests : `e2e/ticker.spec.ts::chart renders` (`data-bars` = nombre de barres de la période 6M), `::1M first bar`
    (`data-first-date` ≥ 2026-10-23), `::default overlays` (`data-overlays="sma20,sma50"`), `::toggle bollinger`,
    `::sma200 disabled short history` (BRK.B : case désactivée, mention « historique insuffisant »), `::hollow up candles`
    (`data-up-style="hollow"`), `::rsi pane with 30/70` ; `e2e/loading.spec.ts::chart chunk only on ticker` (le chunk
    `lightweight-charts` n'est demandé ni sur `#/` ni sur `#/inconnu`).
  - Fichiers : `dashboard/package.json` (dépendance `lightweight-charts`), `package-lock.json`,
    `dashboard/src/charts/priceChart.ts` (`createPriceChart`, état exposé en `data-*`, décision 3 du plan),
    `dashboard/src/pages/Ticker.tsx` (`import()` dynamique, `setData`, `setOverlays`).
  - Fini quand : e2e vert ; `npm run build` produit un chunk séparé contenant `lightweight-charts` ; l'attribution
    TradingView est conservée ; qualité dashboard verte.
  - Fait (2026-11-25) : `lightweight-charts` 5.3.0 ; chunk `priceChart-*.js` de 172 Ko (56 Ko gzip, contre ≈ 45 Ko
    estimés au plan), bundle initial à 30 Ko (12 Ko gzip). Volume sur une échelle à part dans le panneau des
    prix, RSI dans un 2e panneau (30 % de la hauteur). Attributs exposés : `data-bars`, `data-first-date`,
    `data-last-date`, `data-overlays`, `data-up-style`, `data-down-style`, `data-panes`, `data-rsi-lines`.
    Couleurs des séries en variables CSS par thème (`--sma20`…). Indicateur sans valeur → case désactivée
    « (historique insuffisant) ». Test ajouté : Max = toute la série. 66 tests e2e ; vérifié dans le navigateur
    sur AAPL réel (128 barres en 6M).

- [x] **T18** Marqueurs et détail P8 — R17, R8
  - Tests : `e2e/ticker.spec.ts::m1-signals markers` (fixture `m1-signals`, AAPL : `data-markers="2"`, légende listant
    BUY ▲ le 20/11/2026 et SELL ▼ le 23/11/2026 avec leur confiance, rien le 19/11), `::marker detail P8` (stratégie,
    confiance, modèle et `sharpe_oos` affichés, « — » pour une stratégie absente du manifest), `::strategy selector
    filters` (sélecteur visible, filtrage effectif), `::marker outside series ignored` (fixture modifiée par interception
    : marqueur à une date absente → non tracé, aucune erreur console).
  - Fichiers : `dashboard/src/charts/priceChart.ts` (`setMarkers` : `arrowUp`/`belowBar` « BUY »,
    `arrowDown`/`aboveBar` « SELL »), `dashboard/src/pages/Ticker.tsx` (sélecteur de stratégie, liste des marqueurs
    visibles accessible au clavier).
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : marqueurs par `createSeriesMarkers` (`data-markers`) ; détail P8 dans une liste « Signaux
    affichés » sous le graphique (lisible au clavier et par les lecteurs d'écran) plutôt que par le réticule ;
    marqueurs limités à la période affichée. Ajout de `formatDecimal` (Sharpe, 2 décimales) et de son test.
    Tests ajoutés : modèle et Sharpe lus dans `manifest.strategies` (manifest modifié par interception) ; fixture
    `m1` sans légende. 71 tests e2e ; vérifié dans le navigateur (données réelles sans signal : 0 marqueur).

- [x] **T19** [P] Thème du graphique — R7
  - Tests : `e2e/theme.spec.ts::chart follows theme` (sur `#/ticker/AAPL`, `data-theme` du graphique et couleur de fond
    du canvas changent à la bascule, sans rechargement ni recréation du graphique).
  - Fichiers : `dashboard/src/charts/priceChart.ts` (`setTheme`, couleurs lues dans les variables CSS),
    `dashboard/src/pages/Ticker.tsx` (abonnement au thème).
  - Fini quand : e2e vert ; axe sans violation sur `#/ticker/AAPL` dans les deux thèmes ; qualité dashboard verte.
  - Fait (2026-11-25) : au lieu d'un `setTheme` appelé par la page, le graphique observe `data-theme` sur <html>
    (`MutationObserver`) puis relit les variables CSS : aucun problème d'ordre entre les effets Preact (l'effet
    de la page passerait avant celui de `useTheme`). Couleurs réappliquées à toutes les séries, au volume, aux
    lignes 30/70 et aux marqueurs ; `data-theme` et `data-chart-id` exposés. Le test lit un pixel du canvas.
    `#/ticker/AAPL` ajouté aux contrôles axe. 74 tests e2e ; vérifié dans le navigateur (AAPL en sombre).

## Exigences transverses

- [x] **T20** Mobile 375 px et clavier — R9, R8
  - Tests : `e2e/mobile.spec.ts` (projet `mobile`) : `::no horizontal scroll` (`scrollWidth <= 375` sur `#/`,
    `#/ticker/AAPL`, `#/ticker/BRK.B`, `#/inconnu`, page d'erreur), `::touch targets 44px` (boutons, liens de
    navigation, sélecteurs) ; `e2e/a11y.spec.ts::keyboard reaches period selector` (tabulation depuis le début de page
    jusqu'au sélecteur de période, puis activation de 1M au clavier).
  - Fichiers : `dashboard/src/style.css`, ajustements ciblés dans `pages/` et `components/` si un test échoue.
  - Fini quand : e2e vert sur les projets `desktop` et `mobile` ; qualité dashboard verte.
  - Fait (2026-11-25) : aucun débordement à corriger (déjà vert grâce à T14–T17) ; cibles agrandies à 44 × 44 px :
    lien du titre, libellés de période et d'indicateurs (`min-width`), lien « Retour à l'accueil » (`.action-link`).
    Tests ajoutés : tableau des cours contenu dans la largeur, page `#/ticker/ZZZ`, cases d'indicateurs au clavier
    (Espace), période changée par les flèches. 86 tests e2e ; vérifié dans le navigateur à 375 × 812.

- [x] **T21** [P] Déploiement sous `/TradingHelper/` — R10
  - Tests : `e2e/base.spec.ts` (serveur 4174) : `::overview loads under base`, `::ticker loads under base`,
    `::no request outside base` (toutes les requêtes de même origine commencent par `/TradingHelper/`).
  - Fichiers : `dashboard/e2e/base.spec.ts` ; corrections dans `src/` si une URL ignore `BASE_URL`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : aucune correction nécessaire (base déjà respectée par T1, T8, T11). Efficacité vérifiée par
    mutation : base du chargeur forcée à "/" → 2 tests en échec, puis code restauré. Test ajouté : la page est
    servie sous `/TradingHelper/` avec le bandeau P8 ; le parcours Overview → fiche → accueil reste sous la base.
    90 tests e2e (dont 4 du projet `base`).

- [x] **T22** [P] Requêtes de données — R2
  - Tests : `e2e/loading.spec.ts::urls carry manifest hash` (chaque requête de données hors manifest porte `?v=` égal au
    `sha256` du manifest), `::manifest no-cache` (en-tête de requête `cache-control: no-cache` ou mode `no-cache`
    observé), `::file fetched once` (aller `#/ticker/AAPL` → `#/` → `#/ticker/AAPL` : une seule requête
    `tickers/AAPL.json`).
  - Fichiers : `dashboard/e2e/loading.spec.ts`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-11-25) : `cache: "no-cache"` n'apparaît pas dans les en-têtes vus par Playwright (Chromium) : le
    test enveloppe `window.fetch` et vérifie les arguments réels (manifest sans `?v=` en `no-cache`, puis
    `overview.json?v=<empreinte>`). « Une seule fois » vérifié sur un aller-retour fiche → accueil → fiche →
    accueil. Efficacité vérifiée par mutation (retrait de `no-cache` : 1 échec ; retrait de `?v=` : 2 échecs).
    Aucune modification de `src/`. 93 tests e2e.

## Intégration continue, performance, documentation

- [x] **T23** Tests du dashboard en CI — R25
  - Tests : `tests/test_repo_hygiene.py::test_ci_dashboard_job_runs_dashboard_tests` (le job `dashboard` exécute
    `npm test`, installe Chromium avec `--with-deps` et exécute `npm run test:e2e`, dans cet ordre, après le contrôle des
    types générés) ; tests existants : timeout ≤ 15, actions épinglées par SHA.
  - Fichiers : `.github/workflows/ci.yml` (étapes `npm test`, cache `~/.cache/ms-playwright` par version de
    `@playwright/test`, `npx playwright install --with-deps chromium`, `npm run test:e2e`, `timeout-minutes: 15`),
    `tests/test_repo_hygiene.py`.
  - Fini quand : qualité verte ; la CI de la PR passe les deux jobs ; durée du job `dashboard` relevée dans cette tâche.
  - Fait (2026-11-25) : `actions/cache` v6.1.0 épinglée par SHA, timeout 15 min. PR #10 : premier run en échec
    (2 tests e2e) corrigé par `585ef83` (builds e2e sans `public/` pour que le local reproduise la CI, manifest du
    test P8 construit depuis la fixture, thème en `useLayoutEffect` + `expect.poll`). Run 45716109823 au commit
    `585ef83` : `python` 28 s, `dashboard` 1 min 11 s, les deux verts.

- [x] **T24** Mesure Lighthouse — R26
  - Tests : aucun test automatisé (hors CI, décision Q6 de la spec). Commande : `npm run lighthouse`.
  - Fichiers : `dashboard/package.json` (devDependency `lighthouse`, script `lighthouse`), `package-lock.json`,
    `dashboard/scripts/lighthouse.mjs` (build `dist-lh/` avec la fixture `m1` copiée dans `data/`, `vite preview`,
    3 mesures mobile avec le Chromium de Playwright, médiane, octets transférés, code 1 sous les seuils).
  - Fini quand : `npm run lighthouse` sort en 0 avec score médian ≥ 90 et < 5 Mo transférés ; résultats (3 scores,
    LCP, octets) consignés dans cette tâche. Si le score est insuffisant : s'arrêter et mesurer avant d'optimiser.
  - Fait (2026-11-25) : `lighthouse` 13.6.0. Chromium de Playwright lancé avec un port de débogage, auquel
    Lighthouse se connecte (configuration mobile par défaut, throttling simulé) ; build `dist-lh/` sans `public/`,
    servi par `vite preview` sur le port 4175 ; garde-fou : échec si `overview.json` n'a pas été chargé.
    Résultat (fixture `m1`) : scores 100 / 100 / 100 (médiane 100), LCP 0,75 s, FCP 0,75 s, TBT 0 à 30 ms,
    CLS 0,014, 17,3 Ko transférés.

- [x] **T25** Documentation — R23, R24, R25, R26
  - Tests : `tests/test_repo_hygiene.py::test_readme_documents_dashboard` (section Dashboard : pages livrées,
    `npm run dev`, `npm test`, `npm run test:e2e`, `npm run lighthouse`, régénération des fixtures),
    `::test_docs_list_dashboard_layout` (`CLAUDE.md` liste `dashboard/src/lib/` parmi les modules purs et les commandes
    ci-dessus ; `02-architecture.md` décrit `lib/`, `data/`, `pages/`, `components/`, `charts/`, `e2e/`,
    `tests/fixtures/`).
  - Fichiers : `README.md`, `CLAUDE.md`, `specs/02-architecture.md`.
  - Fini quand : tests verts ; qualité verte.
  - Fait (2026-11-26) : README, section Dashboard (pages livrées, développement local, tests, fixtures) ; CLAUDE.md
    (commandes, `dashboard/src/lib/` pur, `src/data/loader.ts` seul `fetch`, règle des tests e2e) ;
    arborescence du dashboard dans `02-architecture.md` (`lib/data.ts`, jamais créé, retiré). 2 tests ajoutés.

- [x] **T26** Smoke test réel (manuel) — R1, R2, R6, R12, R15, R17
  - Tests : aucun test automatisé. Procédure : `uv run th export` sur les données réelles du dépôt, `npm run build`
    puis `npm run preview` ; parcourir `#/`, trois fiches ticker (dont SPY), `#/inconnu`, dans les deux thèmes et à
    375 px ; puis un build avec `TH_DASHBOARD_BASE=/TradingHelper/`.
  - Fichiers : aucun fichier de production ; résultat consigné dans cette tâche (`data_as_of`, état de fraîcheur, tailles
    transférées sur l'Overview et une fiche, erreurs console).
  - Fini quand : 21 lignes sur l'Overview, fiches lisibles avec indicateurs, aucune erreur console, aucune requête
    `tickers/*` sur l'Overview.
  - Résultat (2026-11-26, données du dépôt, `npm run build` puis `vite preview`, navigateur intégré) :
    - `th export` : 24 fichiers, 8 263 Ko, `data_as_of` 2026-11-24 ; en-tête « Données au 24/11/2026 », sans
      alerte (1 séance de retard le 26/11) ;
    - Overview : 21 lignes, sections stratégies vides, requêtes de données limitées à `manifest.json` et
      `overview.json?v=…`, 19,9 Ko transférés au total ;
    - fiches SPY (indice de référence), META, NVDA, AAPL : 128 barres en 6M (26/05 → 24/11/2026), SMA20/50,
      volume, RSI ; SPY en Max : 4 250 barres depuis le 04/01/2010, SMA200 activée ; 0 marqueur (aucun signal) ;
      `tickers/SPY.json` 151,5 Ko transférés (412,8 Ko bruts), module du graphique 57,1 Ko ;
    - `#/inconnu` : « Page introuvable » ; thème sombre appliqué au graphique sans recréation ; 375 × 812 : aucun
      défilement horizontal sur `#/` et `#/ticker/AAPL` ;
    - aucune erreur console sur l'ensemble du parcours ;
    - build `TH_DASHBOARD_BASE=/TradingHelper/` : `check:dist` OK, assets sous `/TradingHelper/` (sous Git Bash,
      `MSYS_NO_PATHCONV=1` est nécessaire, sinon le chemin est converti en chemin Windows).

- [x] **T_final** Vérification : tous les critères d'acceptation M1 de la spec (→ `/spec-verify F09`) — 19/19 prouvés, statut Done (M1) le 2026-11-26.

## Couverture exigences → tâches
| Exigence | Tâches |
|---|---|
| R1 Statique, hash, liens profonds, page introuvable | T5, T11, T26 |
| R2 Manifest `no-cache`, `?v=`, chargement à la demande, chunk du graphique | T1, T8, T15, T17, T22, T26 |
| R3 Erreurs nommant le fichier | T8, T12 |
| R4 États vides, sélecteurs masqués, aucune donnée | T12, T15, T16 |
| R5 Bandeau P8 sur toutes les routes | T10, T11 |
| R6 `data_as_of` et données périmées | T3, T13, T26 |
| R7 Thème à trois états, persistant, graphiques compris | T7, T14, T19 |
| R8 Contrastes AA, haussier/baissier non chromatique, clavier | T2, T14, T15, T17, T18, T20 |
| R9 Utilisable à 375 px | T20 |
| R10 URL relatives à `BASE_URL` | T1, T11, T21 |
| R11 Formats `fr-FR`, dates civiles | T2, T3 |
| R12 Overview : symboles, sparklines, benchmark | T15, T26 |
| R13 `[M3]` KPIs, leaderboard, signaux | T15 (état vide M1 seulement) |
| R14 Résolution du symbole | T5, T16 |
| R15 Graphique, overlays, RSI, warm-up | T4, T17, T26 |
| R16 Sélecteur de période | T4, T16, T17 |
| R17 Marqueurs, sélecteur de stratégie, détail P8 | T6, T18, T26 |
| R18 `[M3]` Fiche signal du jour | T16 (état vide M1 seulement) |
| R19 `[M3]` Portfolios | — (M3 : voir « Tâches M3 ») |
| R20 `[M3]` Portfolio | — (M3 : voir « Tâches M3 ») |
| R21 `[M3]` Models | — (M3 : voir « Tâches M3 ») |
| R22 `[M3]` Health | — (M3 : voir « Tâches M3 ») |
| R23 Tests Vitest de `lib/` | T1–T7, T25 |
| R24 Fixtures générées et validées | T9, T25 |
| R25 E2e Playwright en CI | T10, T23, T25 |
| R26 Lighthouse ≥ 90, < 5 Mo | T24, T25 |

20/20 exigences M1 couvertes (R13 et R18 pour leur état vide M1) ; R19–R22 hors de ce découpage (M3).

## Couverture critères d'acceptation M1 → tâches
| Critère (spec, M1) | Tâches |
|---|---|
| Lien profond, « Page introuvable », `#/portfolios` non livrée | T11 |
| Overview sans `tickers/*`, `?v=`, manifest `no-cache`, chunk du graphique | T15, T17, T22 |
| 404, JSON invalide, `schema_version: 2` → message, bandeau, pas d'exception | T12 |
| Fixture `empty` ; sections M3 vides ; sélecteur de stratégie masqué | T12, T15, T16 |
| Texte exact de P8 sur chaque route, erreurs comprises | T10, T11 |
| `data_as_of` affiché ; +3 → pas d'alerte, +4 → périmé ; week-end et férié | T3, T13 |
| Bascule sans rechargement, persistante, « système » suit le schéma émulé | T7, T14, T19 |
| axe sans violation de contraste ; bougies creuses ; ▲ BUY / ▼ SELL ; clavier | T14, T17, T18, T20 |
| `scrollWidth <= 375` sur chaque route | T20 |
| Build `/TradingHelper/` servi sous ce chemin | T21 |
| Formats `232,40 $`, `0,1234 $`, `+0,63 %`, `23/11/2026`, `—` ; fuseaux | T2, T3 |
| Une ligne par symbole, sparkline, benchmark, lien vers la fiche | T15 |
| `brk.b` → `BRK.B`, `BRK%2DB` → `BRK-B`, `ZZZ` → message | T5, T16 |
| SMA200 « historique insuffisant », warm-up non tracé, SMA20/50 par défaut | T4, T17 |
| 1M → première barre ≥ 2026-10-23 ; 5A sur 2 ans → série complète ; défaut 6M | T4, T16, T17 |
| Marqueurs BUY 20/11 et SELL 23/11, pas de HOLD, date hors série ignorée | T6, T18 |
| `npm test` vert ; `pytest` valide les fixtures | T1–T9 |
| `npm run test:e2e` sur `empty`, `m1`, `m1-signals` ; CI exécute les deux suites | T10, T23 |
| `npm run lighthouse` ≥ 90, < 5 Mo | T24 |

19/19 critères M1 couverts.

---

# Tâches M3 — Portfolios, Portfolio, Models, Health, sections M3 de l'Overview et du Ticker

> Généré par `/spec-tasks` le 2026-12-07 depuis la section « Plan M3 » de `plan.md` (décisions Q11–Q16 de la spec,
> ADR 0006). Mêmes conventions qu'en M1 : « qualité verte », « qualité dashboard verte », « e2e vert » ; aucune
> requête réseau dans les tests, données servies par interception depuis `dashboard/tests/fixtures/`.
> Aucune dépendance ajoutée (Q11). Le graphique canvas se vérifie par ses attributs `data-*`, les SVG dans le DOM.

## Fixture

- [x] **T27** Fixture `m3` — R24, R19, R20, R21, R22
  - Tests (d'abord) : `tests/test_dashboard_fixtures.py` : `test_fixtures_up_to_date[m3]` et
    `test_fixtures_match_json_schemas[m3]` (paramétrage existant étendu) ; `test_m3_sections_empty` limité aux jeux M1 ;
    nouveau `test_m3_fixture_content` : manifest à 5 stratégies dont 4 baselines ; `buy_hold_spy` sans séance
    (`as_of: null`) ; `lgbm_dir5` avec un événement `model_switch` et un `model_id` de champion ; `models.json` avec
    `reference` non nulle, un champion, un candidat et aucun modèle supprimé listé ; un signal ML AAPL avec 5
    contributions et des signaux de baselines sans explication ; un run avec section `paper`, un sans ;
    `quality_warnings_truncated` = 30.
  - Fichiers : `tests/dashboard_fixtures.py` (`FIXTURE_NAMES` + `"m3"`, `M3_STRATEGIES`, sources : portefeuilles par
    `simulate_portfolio` / `synthetic_portfolio` sur `_prices()`, registre et cards via `synthetic_model_card`,
    `baselines_data`, `latest.json` du 2026-11-23, rapports de run, 130 avertissements), `dashboard/tests/fixtures/m3/`
    (généré), `dashboard/e2e/support.ts` (`FixtureName` + `"m3"`).
  - Fini quand : `uv run python tests/dashboard_fixtures.py --check` sort en 0 ; qualité verte ; qualité dashboard
    verte ; e2e vert (aucun spec existant ne change de comportement).
  - Fait (2026-12-07) : 13 fichiers, 281 Ko. Le manifest trie les stratégies par id et le leaderboard inclut
    `buy_hold_spy` sans séance (equity `null`). `lgbm_dir5` simulé avec `p_trade` 0,6 : 323 trades, dont 250 exportés,
    pour exercer la mention de troncature (T37). Signaux propres au jeu (stratégies de la config) plutôt que ceux de
    `m1-signals` (`lgbm_dir5_v3` absent du manifest). `pytest` 2 484 passés ; Vitest 276 ; e2e 94.

## Logique pure (`dashboard/src/lib/`, Vitest)

- [x] **T28** Routes M3, navigation et pages provisoires — R1, R5, R10, R23
  - Tests (d'abord) : `src/lib/routes.test.ts` : `#/portfolios`, `#/models`, `#/health` reconnues ;
    `#/portfolio/buy_hold` → `{page: "portfolio", id: "buy_hold"}`, id encodé décodé, casse conservée,
    `#/portfolio/` et `#/portfolio/a/b` → introuvable ; `portfolioHash` (aller-retour) ; `NAV_ITEMS` (4 entrées,
    ordre). `e2e/routing.spec.ts` réécrit : les 4 routes M3 ne sont plus « Page introuvable » (titre `h1` de la page),
    lien de navigation avec `aria-current="page"` sur la route courante, navigation au clavier ; `#/portfolio/inconnu`
    → « Page introuvable » (manifest `m3`).
  - Fichiers : `src/lib/routes.ts`, `src/components/Header.tsx` (navigation), `src/App.tsx` (aiguillage),
    `src/pages/{Portfolios,Portfolio,Models,Health}.tsx` (titre et `EmptyState` provisoires ; `Portfolio` vérifie
    l'id dans `manifest.strategies`), `src/style.css`.
  - Fini quand : qualité dashboard verte ; e2e vert, dont `disclaimer.spec.ts` inchangé passant aussi sur les nouvelles
    routes ajoutées à sa liste.
  - Fait (2026-12-07) : `navPageOf(route)` ajouté (Portefeuilles marqué sur `#/portfolio/:id`, aucun lien sur une fiche
    ticker) ; `#/portfolios/x`, `#/models/x`, `#/health/x` introuvables ; sous 600 px la navigation passe sur sa propre
    ligne, défilante. Vitest 304 (routes 68) ; e2e 105 (routage M3 sur `m3`, bandeau P8 sur les 4 routes).

- [x] **T29** [P] Formats, signaux et leaderboard — R11, R13, R18, R23
  - Tests (d'abord) : `src/lib/format.test.ts` : `formatRatio` (`1,17`, `−0,42`, `null` → `—`), `formatCount`
    (`7 257` avec espace insécable), `METRIC_LABELS` couvre les 14 métriques du contrat ; `src/lib/signals.test.ts` :
    `signalOptions` (uniques, triées), `filterSignals` (chaque filtre seul, combinés, `null` = tous, aucun résultat),
    `signalsForSymbol`, `modelLabel(null)` = « baseline » ; `src/lib/leaderboard.test.ts` : `orderRows` (modèles puis
    baselines, puis `strategy_id`, entrée non modifiée).
  - Fichiers : `src/lib/format.ts`, `src/lib/signals.ts`, `src/lib/leaderboard.ts`.
  - Fini quand : `npm test` vert sous les deux fuseaux ; qualité dashboard verte.
  - Fait (2026-12-07) : pas de `formatRatio` : `formatDecimal` (M1) écrit déjà `1,17` et `−0,42`. Ajouts :
    `formatCount`, `METRIC_NAMES` / `MetricName`, `METRIC_LABELS` et `formatMetric(name, x)` (% pour les rendements et
    parts, « N séances » pour la durée du drawdown, 2 décimales sinon) ; `NO_FILTERS` (signals) et `kindLabel`
    (leaderboard, libellé des badges). Vitest 338.

- [x] **T30** [P] Base 100 et portefeuille — R19, R20, R23
  - Tests (d'abord) : `src/lib/base100.test.ts` : première valeur 100, proportions conservées, vide ou première
    valeur ≤ 0 → `null` ; `src/lib/portfolio.test.ts` : `allocation` (positions dans l'ordre du fichier puis cash,
    poids du cash = `cash / equity` finale, somme des poids à 1e-3 près, portefeuille sans séance → cash seul ou vide),
    `tradesNewestFirst` (décroissant, stable à date égale, entrée non modifiée), `modelSwitches` (seuls les
    `model_switch`, `from` `null` accepté), `truncationNote` (`null` si tout est affiché ; « 250 derniers trades sur
    7 257 »).
  - Fichiers : `src/lib/base100.ts`, `src/lib/portfolio.ts`.
  - Fini quand : `npm test` vert ; qualité dashboard verte.
  - Fait (2026-12-07) : `base100` calcule `equity * 100 / equity[0]` (110 exact là où `/ equity[0] * 100` donne
    110,00000000000001). `allocation` ne renvoie aucune ligne sans séance ou si la dernière equity n'est pas positive
    (la page affichera un état vide). `modelSwitches` ignore un `model_switch` sans modèle d'arrivée. Vitest 366.

- [x] **T31** [P] Modèles : leaderboard OOS et géométrie — R21, R23
  - Tests (d'abord) : `src/lib/models.test.ts` : `oosRows` (baselines de `reference` + modèles non supprimés avec
    statut, `reference: null` → modèles seuls, période de chaque ligne) ; `boxMetrics` (métriques aux 5 percentiles
    non nuls, ordre du contrat, `reference: null` → aucune) ; `boxScale` (englobe boîte et points, valeurs extrêmes,
    boîte plate) ; `toX` (bornes, milieu) ; points de calibration (`p_mean`, `observed`, `n`) bornés dans [0, 1].
  - Fichiers : `src/lib/models.ts`.
  - Fini quand : `npm test` vert ; qualité dashboard verte.
  - Fait (2026-12-07) : `OosRow.id` = `strategy_id` d'une baseline ou `model_id` d'un modèle ; ordre de `orderRows`
    (modèles puis baselines, comme l'Overview). Ajouts : `boxOf`, `boxPoints` (valeur de chaque ligne OOS pour une
    métrique), `calibrationPoints` ; `boxScale` élargit une échelle plate de 10 % (1 si nulle). À noter pour T38 : dans
    la fixture `m3`, les percentiles (`baselines_data`) valent tous 0,1 hors Sharpe : boîtes plates, à enrichir si
    l'e2e en a besoin. Vitest 384.

- [x] **T32** [P] Santé et garde-fou P2 — R22, R23
  - Tests (d'abord) : `src/lib/health.test.ts` : `freshnessRows` (retard calculé par `sessionsBehind` avec l'horloge
    passée en paramètre, `S' + 3` frais, `S' + 4` périmé, `last_date: null` → retard `null`), `stepStatus` (section
    `null` → absent, code 0 → ok, code 1 → échec, résumé des compteurs), libellé « N avertissements non affichés » ;
    `src/lib/noMetrics.test.ts` : les sources M3 de `src/lib/` (`base100`, `portfolio`, `models`, `health`,
    `signals`, `leaderboard`) ne contiennent ni écart-type, ni moyenne, ni maximum cumulé (lecture des fichiers source,
    motifs interdits listés), P2.
  - Fichiers : `src/lib/health.ts`, `src/lib/noMetrics.test.ts`.
  - Fini quand : `npm test` vert ; une mutation qui ajoute `Math.sqrt` à `portfolio.ts` fait échouer `noMetrics`
    (vérifiée puis annulée) ; qualité dashboard verte.
  - Fait (2026-12-07) : un ticker sans `last_date` est périmé, retard `null`, comme l'export. Résumés par étape :
    ingest « 2 à jour, 0 inchangé, 1 en échec ; historique réécrit : AAPL », validate « 2 violations, 130
    avertissements », paper « 1 créé, 3 avancés, 0 inchangé, 1 en attente ; en échec : … ; signaux du JJ/MM/AAAA ».
    `noMetrics` lit les six modules par `import.meta.glob` (`?raw`, sans types Node), commentaires retirés ; motifs
    interdits : `Math.sqrt|pow|log|exp|cbrt|hypot`, `**`, `mean(`/`std(`…, `.reduce(`. Mutation `Math.sqrt` dans
    `portfolio.ts` détectée puis annulée. Vitest 414.

## Overview et Ticker

- [x] **T33** Overview M3 : KPIs, leaderboard, signaux filtrables — R13, R4, R8, P3, P8
  - Tests (d'abord) : `e2e/overview.spec.ts` (fixture `m3`) : KPI « meilleure stratégie 30 j » et equity de chaque
    stratégie ; leaderboard contenant les 4 baselines avec badge « baseline » et le modèle avec badge « modèle », lien
    de chaque ligne vers `#/portfolio/<id>` ; filtres stratégie, action, symbole (seuls et combinés, au clavier) ;
    chaque signal affiche action, confiance (« — » pour une baseline), stratégie, modèle (« baseline » si `null`) et
    `sharpe_oos` ; aucune requête `tickers/*` ni `portfolios/*`. Fixtures M1 : états vides inchangés, filtres masqués.
  - Fichiers : `src/pages/Overview.tsx`, `src/components/{Badge,SignalsTable}.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : tests dans un nouveau `e2e/overview-m3.spec.ts` (`overview.spec.ts` reste sur `m1`), 7 tests.
    KPIs en `<dl>` : meilleure stratégie (lien vers son portefeuille, rendement 30 j) puis equity de chaque stratégie avec
    badge ; leaderboard avec colonne Type (badge texte, bordure pointillée pour une baseline), percentile random en %
    entier ; filtres `<select>` étiquetés (« Toutes » / « Tous »), « Aucun signal pour ces filtres. » si rien ne
    correspond. Vitest 414 ; e2e 112.

- [x] **T34** Ticker : signal du jour et explication — R18, R17, R8
  - Tests (d'abord) : `e2e/ticker.spec.ts` (fixture `m3`) : `#/ticker/AAPL` liste les signaux d'AAPL avec action,
    confiance, horizon, poids cible, stratégie, modèle, `sharpe_oos` et 5 barres de contribution (feature, valeur
    signée, signe lisible sans la couleur) ; un symbole dont le signal n'a pas d'explication → « Pas d'explication
    disponible » ; symbole sans signal → état vide ; le détail d'un marqueur affiche le `model_id` du champion et le
    `sharpe_oos` (R17).
  - Fichiers : `src/pages/Ticker.tsx`, `src/components/Explanation.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : tests dans un nouveau `e2e/ticker-m3.spec.ts` (6 tests). `overview.json` n'est chargé que si
    `manifest.strategies` est non vide : sans stratégie, aucune requête de plus (le test M1 « charge le fichier du
    symbole et lui seul » reste valable). Une carte `<article>` par stratégie ; barres de part et d'autre d'un axe
    central, largeur relative à la plus forte contribution, valeur écrite par `formatSigned` (ajouté à `format.ts`,
    4 décimales, signe toujours écrit). Rendu vérifié par capture (desktop et 375 px). Vitest 416 ; e2e 118.

## Portefeuilles

- [x] **T35** Graphique de courbes `lineChart.ts` — R19, R20, R7, R2
  - Tests (d'abord) : `e2e/portfolios.spec.ts` (squelette, fixture `m3`) : le conteneur du graphique expose
    `data-series` (ids), `data-first-values`, `data-styles` (`dashed` pour les baselines), `data-lower-series`
    (drawdown) ; changement de thème sans recréation (`data-theme` du graphique mis à jour, même nœud canvas) ;
    `e2e/loading.spec.ts` : chunk `lineChart-*` demandé sur `#/portfolios` seulement, pas sur `#/`, `#/models`,
    `#/health`.
  - Fichiers : `src/charts/lineChart.ts` (enveloppe `lightweight-charts` : lignes multiples, tirets, second panneau,
    marqueurs `setSwitches`, `setTheme`, `destroy`), `src/pages/Portfolios.tsx` (montage par `import()` dynamique).
  - Fini quand : e2e vert ; `npm run build` produit un chunk `lineChart-*` distinct du bundle initial ; qualité
    dashboard verte.
  - Fait (2026-12-07) : pas de `setTheme` : comme `priceChart.ts`, le graphique observe `data-theme` (même
    `data-chart-id` après bascule, testé). `setSeries` recrée les séries (`removeSeries`) ; `data-panes` exposé.
    Montage par `components/LineChartView.tsx` (réutilisé par T37) ; chargement des portefeuilles par `useFiles`
    (`data/useData.ts`, un état par fichier). Palette `--series-1` … `--series-6` dans les deux thèmes. Build :
    `lineChart-*.js` 2,6 Ko, `lightweight-charts` dans un chunk partagé (57,6 Ko gzip) ; bundle initial inchangé.
    Rendu vérifié par capture. Vitest 416 ; e2e 123.

- [x] **T36** Page Portfolios — R19, R3, R4, P3, P7
  - Tests (d'abord) : `e2e/portfolios.spec.ts` : une courbe par stratégie ayant une séance, toutes à 100 au premier
    point, baselines en tirets ; panneau de drawdown ; tableau des métriques live égal aux valeurs du fichier formatées
    (comparaison lue dans la fixture) ; `buy_hold_spy` signalée « Pas encore de séance » ; `failFile` sur un
    `portfolios/<id>.json` → `ErrorPanel` nommant ce fichier, le reste de la page affiché ; fixture `m1` → état vide.
  - Fichiers : `src/pages/Portfolios.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : tableau « Métriques live » (14 métriques par `formatMetric`, date `as_of` ou « Pas encore
    de séance ») et légende textuelle des courbes (couleur, « tirets » / « trait plein », stratégie sans séance).
    `ErrorPanel` accepte un `title` (« Portefeuille indisponible. ») : un fichier en erreur n'affecte que sa ligne et
    sa courbe. Rendu vérifié par capture. Vitest 416 ; e2e 129.

- [x] **T37** Page Portfolio — R20, R1, R3, R4
  - Tests (d'abord) : `e2e/portfolio.spec.ts` (fixture `m3`) : `#/portfolio/lgbm_dir5` : graphique en montants avec
    `data-switches="1"` à la date de l'événement et ligne correspondante dans le tableau des événements (« ancien →
    nouveau modèle ») ; répartition positions + cash dont le total affiché vaut 100 % (à 0,1 point près) ; journal des
    trades par date décroissante ; mention de troncature si `trades_total` dépasse les trades exportés ; ordres en
    attente listés ; `#/portfolio/buy_hold_spy` (sans séance) → état vide ; `#/portfolio/inconnu` → « Page
    introuvable » ; fichier en erreur → `ErrorPanel`.
  - Fichiers : `src/pages/Portfolio.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : en-tête en `<dl>` (type, modèle, création, données au, capital initial) ; tableau
    « Changements de modèle » sous le graphique ; répartition en barre empilée et tableau avec ligne Total (somme des
    poids affichés) ; journal avec mention de troncature ; ordres en attente testés par un fichier modifié à la volée
    (la fixture n'en a pas). Correction d'un test intermittent de `portfolios.spec.ts` : le `beforeEach` ouvrait déjà
    `#/portfolios` sur `m3`, et les tests qui changeaient ensuite les données rouvraient la même URL (navigation de
    même document, données en cache) ; la navigation est sortie du `beforeEach`. 9 tests ; e2e 138 (stable sur 4
    passages).

## Modèles

- [x] **T38** Models : leaderboard OOS et boîtes à moustaches — R21, R8, P3
  - Tests (d'abord) : `e2e/models.spec.ts` (fixture `m3`) : leaderboard OOS (Sharpe, CAGR, MaxDD, percentile random)
    avec les 4 baselines, le champion et le candidat (statut affiché), période de chaque ligne ; une boîte SVG par
    métrique de `boxMetrics`, chacune avec `<title>`, 5 repères (P5, P25, médiane, P75, P95) et un point par stratégie
    (`data-strategy`), baselines et modèles de formes distinctes ; `reference: null` (fixture `m1`) → état vide.
  - Fichiers : `src/pages/Models.tsx`, `src/components/BoxPlot.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : tableau « Classement hors échantillon » avec note sur les périodes différentes ; une
    `<figure class="boxplot">` par métrique (légende textuelle des 5 percentiles, repères `data-mark`, un `<g
    data-strategy>` par ligne OOS avec `<title>` « id : valeur ») ; modèles en disques, baselines en carrés, points
    répartis sur 3 rangées. `Models` reçoit le manifest (chargement de `models.json`). Fixture `m3` : seules les
    boîtes du Sharpe sont dispersées, les autres sont plates (valeur 0,1) ; lisibles mais peu parlantes, à revoir si
    T43 le juge utile. 4 tests ; e2e 142.

- [x] **T39** Models : model cards et calibration — R21, R8
  - Tests (d'abord) : `e2e/models.spec.ts` : une card par modèle non supprimé (champs du contrat §5 : famille,
    `model_id`, période d'entraînement et OOS, métriques financières et ML, segments et features dans des
    `<details>`) ; calibration SVG avec diagonale et un point par classe de la card (10), `aria-label` ; famille sans
    champion → mention « Pas de champion ».
  - Fichiers : `src/pages/Models.tsx`, `src/components/CalibrationChart.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : section « Model cards » groupée par famille (« Champion : id » ou « Pas de champion… ») ;
    `src/components/ModelCardView.tsx` (statut en badge texte, entraînement, hors échantillon, paramètres, OOS
    financier et ML, promotion, traçabilité ; `<details>` « Segments walk-forward (N) » en tableau et « Features
    (N) ») ; `CalibrationChart.tsx` en SVG (cadre, diagonale `data-role="diagonal"`, un `circle data-bin` par classe
    avec `<title>`, `aria-label`). `STATUS_LABELS` partagé depuis `ModelCardView`. 4 tests ; Vitest 416, e2e 146
    (deux passes).

## Santé

- [x] **T40** Page Health — R22, R6, R4
  - Tests (d'abord) : `e2e/health.spec.ts` (fixture `m3`, horloge figée) : à `S' + 3` jours ouvrés tous les tickers
    frais, à `S' + 4` périmés (mention texte) ; `last_date: null` → « — » ; tableau des runs, une ligne par séance,
    une cellule par étape (`ingest`, `validate`, `paper`) avec statut et compteurs, section absente → « — » ;
    avertissements qualité listés et « 30 avertissements non affichés » ; fixture `empty` → états vides.
  - Fichiers : `src/pages/Health.tsx`, `src/style.css`.
  - Fini quand : e2e vert ; qualité dashboard verte.
  - Fait (2026-12-07) : trois tableaux (« Fraîcheur par ticker » recalculée à la date de New York, badge texte
    « Périmé » / « À jour » ; « Derniers runs » avec « Réussi (code 0) » / « Échec (code 1) » et compteurs, « — » si
    section absente ; « Avertissements qualité » avec la note de troncature) et leurs états vides. Ajout hors liste
    des fichiers : `warningRow` et `RULE_LABELS` dans `src/lib/health.ts` (libellé de règle, période, valeur signée
    ou nombre de séances ; 3 tests Vitest), `App.tsx` passe le manifest à `Health`. 7 tests e2e ; Vitest 422, e2e
    153 (deux passes).

## Exigences transverses, documentation, vérification

- [x] **T41** Routes M3 : mobile, accessibilité, base, chargement — R9, R8, R5, R10, R2, R25
  - Tests (d'abord) : `e2e/mobile.spec.ts` : `scrollWidth <= 375` et cibles ≥ 44 px sur `#/portfolios`,
    `#/portfolio/lgbm_dir5`, `#/models`, `#/health` (fixture `m3`), navigation tenant dans 375 px ;
    `e2e/a11y.spec.ts` : axe (contraste) sur les 4 routes dans les deux thèmes ; `e2e/base.spec.ts` : les 4 routes
    sous `/TradingHelper/` ; `e2e/disclaimer.spec.ts` : bandeau exact sur les 4 routes ; `e2e/loading.spec.ts` :
    `portfolios/*` avec `?v=` égal au manifest, un seul chargement par fichier ; `e2e/empty.spec.ts` : les 4 routes
    sur `empty` sans `pageerror`.
  - Fichiers : specs e2e ci-dessus ; corrections CSS éventuelles.
  - Fini quand : e2e vert sur les trois projets (desktop, mobile, base).
  - Fait (2026-12-07) : mobile (fixture `m3`) : pas de défilement horizontal et cibles ≥ 44 px (liens de navigation,
    `button`, `select`, `input`, `summary` visibles) sur les 4 routes ; nouveau test « la navigation principale tient
    dans 375 px », qui a révélé un vrai défaut : la navigation défilait dans sa ligne et « Santé » sortait de l'écran
    (bord droit à 393 px) → correction CSS : retour à la ligne des liens sous 600 px. a11y : axe contraste sur les 4
    routes dans les deux thèmes ; base : les 4 routes sous `/TradingHelper/` sans requête hors base ; loading :
    `portfolios/*` avec `?v=` = empreinte du manifest `m3`, chaque fichier demandé une fois malgré les allers-retours ;
    empty : les 4 routes rendues sans exception ni alerte. `disclaimer.spec.ts` couvrait déjà les 4 routes (T33). e2e
    179 (desktop, mobile, base ; deux passes).

- [x] **T42** [P] Documentation — R23, R24, R25
  - Tests : aucun nouveau ; `tests/test_repo_hygiene.py` vert.
  - Fichiers : `README.md` (pages du dashboard), `CLAUDE.md` (jeu `m3`, modules `lib/` M3, `lineChart.ts`),
    `dashboard/README.md` s'il existe.
  - Fini quand : qualité verte ; les commandes documentées s'exécutent.
  - Fait (2026-12-07) : `README.md` : table des pages complétée (Overview et Ticker M3, `#/portfolios`,
    `#/portfolio/<id>`, `#/models`, `#/health`), mention « aucune métrique calculée dans le navigateur » et lien vers
    ADR 0006, jeu `m3` dans la liste des fixtures, phrase « pages à venir » retirée (commandes `th`). `CLAUDE.md` :
    modules `lib/` M3, `lightweight-charts` confiné à `src/charts/` (`priceChart.ts`, `lineChart.ts`), jeu `m3` et
    vérification des SVG par le DOM, garde P2 `noMetrics.test.ts`. Pas de `dashboard/README.md`. Vérifié :
    `test_repo_hygiene.py` et `test_dashboard_fixtures.py` (185 passed), `dashboard_fixtures.py --check` et
    `export_m3_fixture.py --check` (code 0), `ruff check` vert.

- [x] **T43** Smoke test réel et Lighthouse (manuel) — R26, R1, R2, R19, R20, R21, R22
  - Tests : aucun test automatisé. Procédure : `uv run th export` sur les données du dépôt, `npm run build` puis
    `npm run preview` ; parcourir `#/`, `#/portfolios`, chaque `#/portfolio/<id>`, `#/models`, `#/health`,
    `#/ticker/AAPL`, dans les deux thèmes et à 375 px ; `npm run lighthouse` (fixture `m1`, comme M1) et mesure
    complémentaire de l'Overview sur `m3`.
  - Fichiers : aucun fichier de production ; résultat consigné dans cette tâche (stratégies affichées, tailles
    transférées, erreurs console, scores Lighthouse).
  - Fini quand : aucune erreur console ; Lighthouse ≥ 90 et < 5 Mo ; baselines visibles sur `#/`, `#/portfolios`,
    `#/models`.
  - Fait (2026-12-07) : `uv run th export` sur les données du dépôt (30 fichiers, 8,3 Mo au total, données au
    04/12/2026), `npm run build`, `vite preview`, parcours dans le navigateur intégré.
    - Stratégies affichées : `buy_hold`, `buy_hold_spy`, `random_s42`, `sma_cross` (baselines) et `lgbm_dir5`
      (modèle, sans champion : candidat `lgbm_dir5_20261204_55c0e9` non promu, `excess_vs_buy_hold`). Portefeuilles
      créés le 04/12/2026 : une seule séance, equity 10 000 $, métriques live « — » (attendu) ; `sma_cross` a 14
      ordres en attente affichés.
    - Pages : `#/`, `#/portfolios`, les 5 `#/portfolio/<id>`, `#/models` (boîtes dispersées sur les données réelles,
      disque du modèle et carrés des baselines lisibles), `#/health` (21 tickers à jour, 7 runs, « — » pour `paper`
      avant le 04/12, aucun avertissement), `#/ticker/AAPL`. Baselines visibles sur `#/` (badge), `#/portfolios`
      (tirets, légende), `#/models` (type « baseline », carrés).
    - Thème sombre à 375 px sur les 10 routes : aucun débordement horizontal, aucune alerte ; thème clair en bureau.
    - Erreurs console : aucune sur tout le parcours.
    - Tailles décodées par route (chargement à froid) : `#/` 34 Ko, `#/portfolios` 259 Ko (manifest + 5
      portefeuilles), `#/portfolio/lgbm_dir5` 245 Ko, `#/models` 88 Ko (sans chunk `lightweight-charts`), `#/health`
      10 Ko.
    - Lighthouse (Overview, mobile, médiane de 3) : `npm run lighthouse` (fixture `m1`) 99, 26,7 Ko ; `m3` 99,
      27,4 Ko ; données réelles 100, 31,6 Ko (copie temporaire du script, supprimée). Seuils 90 / 5 Mo : OK.
    - Constat à arbitrer (spec, pas code) : R13 impose `model_id` « baseline » si `null`. Sur les données réelles,
      `lgbm_dir5` sans champion affiche donc « Modèle : baseline » dans « Derniers signaux » et « Signal du jour »,
      alors que c'est une stratégie de type modèle ; les marqueurs du graphique Ticker affichent « modèle — » pour la
      même valeur. Amendement de R13 proposé avant `/spec-verify`.

- [x] **T44** Libellé du modèle : « aucun champion » pour une stratégie modèle sans `model_id` — R13, R17, R18, R20, Q17
  - Tests (d'abord) : `src/lib/signals.test.ts` : `modelLabel` (id renseigné, `baseline`, `model` → « aucun champion »,
    stratégie inconnue → « — »), `strategyKind` ; e2e (fixture `m3`, surcharge de `manifest.json`/`overview.json` si la
    fixture n'a pas le cas) : Derniers signaux, signal du jour, détail d'un marqueur et page Portfolio d'une stratégie
    `model` sans champion affichent « aucun champion », jamais « baseline ».
  - Fichiers : `src/lib/signals.ts`, `src/components/SignalsTable.tsx`, `src/pages/{Overview,Ticker,Portfolio}.tsx`,
    specs e2e concernées.
  - Fini quand : Vitest et e2e verts ; qualité dashboard verte ; smoke test sur les données réelles : `lgbm_dir5`
    affiche « aucun champion » sur `#/`, `#/ticker/AAPL` et `#/portfolio/lgbm_dir5`.
  - Fait (2026-12-07) : `modelLabel(modelId, kind)` et `strategyKind(manifest, id)` dans `src/lib/signals.ts` ;
    `MarkerView.model` (libellé calculé dans `visibleMarkers`) ; `SignalsTable` reçoit le manifest (Overview) ; carte
    « Signal du jour » et détail des marqueurs (Ticker) ; « Modèle » de `#/portfolio/:id` (kind du fichier
    portefeuille). Tests : `signals.test.ts` (4 cas + `strategyKind`), `markers.test.ts` (champ `model`, cas Q17) ;
    `e2e/model-label.spec.ts` (variante `m3` sans champion par surcharge de routes : Derniers signaux, Signal du jour,
    marqueurs, Portfolio modèle et baseline). Vitest 430, e2e 183 (deux passes). Données réelles : « aucun champion »
    sur les 20 signaux `lgbm_dir5` de `#/`, la carte AAPL et `#/portfolio/lgbm_dir5` ; marqueurs des baselines
    « modèle baseline » (au lieu de « — ») ; aucune erreur console.

- [x] **T_final M3** Vérification : tous les critères d'acceptation M3 de la spec (→ `/spec-verify F09`)
  - Fait (2026-12-07) : 7/7 critères M3 prouvés et cochés dans `spec.md` (preuves en regard), 26/26 exigences couvertes.
    Suite complète : `ruff check`, `ruff format --check` (132 fichiers), `mypy --strict` (52 fichiers), `pytest` 2475
    passed / 9 skipped, couverture 99,04 % (seuil 90) ; dashboard : `gen:types` sans écart, lint, typecheck, Vitest
    430, build, `check:dist`, e2e 183 (desktop 156, mobile 19, base 8), `npm run lighthouse` médiane 99, 26,7 Ko.
    Statut M3 : 🔍 Verifying, en attente de validation humaine pour ✔️ Done.

## Couverture exigences M3 → tâches
| Exigence | Tâches M3 |
|---|---|
| R1 Routes M3, liens profonds, id inconnu | T28, T37, T43 |
| R2 Chargement à la demande (`portfolios/*`, chunk `lineChart`) | T35, T41, T43 |
| R3 Erreurs nommant le fichier (portefeuilles) | T36, T37 |
| R4 États vides M3 | T33, T36, T37, T38, T40, T41 |
| R5 Bandeau P8 sur les routes M3 | T28, T41 |
| R6 Fraîcheur (détail par ticker sur Health) | T40 |
| R7 Thème des graphiques M3 | T35 |
| R8 Contrastes, badges et signes non chromatiques, clavier | T33, T34, T38, T39, T41 |
| R9 375 px | T41 |
| R10 Base `/TradingHelper/` | T28, T41 |
| R11 Formats (ratios, comptes, libellés de métriques) | T29 |
| R12 Overview : tickers | — (M1, inchangée) |
| R13 KPIs, leaderboard, signaux filtrables | T29, T33, T44 |
| R14 Résolution du symbole | — (M1, inchangée) |
| R15 Graphique de prix | — (M1, inchangée) |
| R16 Période | — (M1, inchangée) |
| R17 Détail du marqueur (`model_id`, `sharpe_oos`) | T34, T44 |
| R18 Signal du jour, explication | T29, T34, T44 |
| R19 Portfolios | T27, T30, T35, T36, T43 |
| R20 Portfolio | T27, T30, T35, T37, T43, T44 |
| R21 Models | T27, T31, T38, T39, T43 |
| R22 Health | T27, T32, T40, T43 |
| R23 Tests Vitest de `lib/` | T28–T32, T42 |
| R24 Fixture `m3` générée et validée | T27, T42 |
| R25 E2e en CI | T41, T42 |
| R26 Lighthouse | T43 |

26/26 exigences couvertes : R13 et R17–R22 par des tâches M3, R12 et R14–R16 par M1 (sans changement en M3).

## Couverture critères d'acceptation M3 → tâches
| Critère (spec, M3) | Tâches |
|---|---|
| `m3` : KPIs, leaderboard avec toutes les baselines, signaux filtrables avec confiance, modèle, `sharpe_oos` (R13) | T29, T33 |
| `m3` : signal du jour avec contributions ; sans explication → message ; détail du marqueur `model_id` / `sharpe_oos` (R17, R18) | T34 |
| `#/portfolios` : une courbe par stratégie, première valeur 100, baselines distinguées, métriques identiques (R19, R23) | T30, T35, T36 |
| `#/portfolio/<id>` : `model_switch` annoté, répartition à 100 %, trades triés ; id inconnu → introuvable (R20) | T28, T30, T37 |
| `#/models` : boîtes avec position de chaque stratégie, model cards, calibration avec diagonale (R21) | T31, T38, T39 |
| `#/health` : `S' − 4` → périmé, section absente → « — », avertissements tronqués (R22) | T32, T40 |
| `npm run test:e2e` sur `m3`, toutes routes, 375 px compris (R9, R25) | T41 |

7/7 critères M3 couverts.
