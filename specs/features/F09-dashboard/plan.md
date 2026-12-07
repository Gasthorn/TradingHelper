# Plan — F09 Dashboard GitHub Pages

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.
> **Portée** : les sections jusqu'à « Questions pour l'humain » détaillent les exigences `[M1]` (R1–R12, R14–R17,
> R23–R26). Les exigences `[M3]` (R13, R18–R22) sont détaillées dans la section **Plan M3** en fin de fichier
> (2026-12-07), une fois les pré-requis de contrat réglés par F08 M3.

## Résumé de l'approche
F09 remplace la page « Hello » de F00 par une application Preact monopage qui lit **uniquement** les fichiers de
`th export` (F08). Pas de bibliothèque de routage ni d'état : un routeur par hash d'une trentaine de lignes, des hooks
Preact et un chargeur de données avec cache mémoire suffisent pour six routes.

Le code suit le même découpage pur / effets de bord que le pipeline Python :

1. **`src/lib/`** (**pur**, sans DOM ni `fetch`) : formats `fr-FR`, dates civiles et fraîcheur, analyse des routes,
   URL des données, filtrage par période, sélection des marqueurs, résolution du thème, base 100. C'est la cible des
   tests Vitest (R23).
2. **`src/data/loader.ts`** (effets de bord) : `fetch` du manifest (`no-cache`), puis de chaque fichier à
   `<BASE_URL>data/<path>?v=<sha256>`, une seule fois par visite ; erreurs typées (`missing`, `invalid_json`,
   `schema_version`) pour R3.
3. **`src/pages/`**, **`src/components/`** : rendu Preact. Chaque page gère ses trois états (chargement, erreur, vide).
4. **`src/charts/`** : seul endroit qui importe `lightweight-charts` (M1), puis `uplot` (M3). La page Ticker les charge
   par `import()` dynamique : ils sortent du bundle initial (R2, R26).

**Bandeau P8 en HTML statique.** Il reste dans `index.html`, hors de l'application : il est donc présent sur toutes les
routes, pages d'erreur comprises, et même si le JavaScript échoue (R5).

**Thème sans flash.** Un court script inline dans `<head>` lit `localStorage` et pose `data-theme` sur `<html>` avant le
premier rendu. Les couleurs sont des variables CSS ; les graphiques lisent ces variables et se reconfigurent à chaque
changement de thème (R7).

**Fixtures générées, commitées, contrôlées.** Un module Python de test produit les jeux `empty`, `m1` et `m1-signals`
avec `export()` de F08 (horloge et `git_sha` figés, prix synthétiques seedés). Un test `pytest` vérifie qu'ils sont à
jour et conformes à `schemas/` (R24). Côté e2e, Playwright **intercepte** les requêtes `**/data/**` et sert la fixture
voulue : une seule build sert tous les scénarios, y compris les erreurs 404 / JSON invalide de R3.

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | Faible | Aucun calcul d'indicateur ni de signal côté client : séries et marqueurs affichés tels qu'exportés (R16, Hors périmètre). Le filtrage par période ne fait que masquer des barres. |
| P2 | Aucun | Pas de logique de décision dans le front. |
| P3 | M3 | Baselines toujours affichées et distinguées dans le leaderboard, Portfolios et Models (R13, R19, R21), tests e2e dédiés sur la fixture `m3`. En M1, sections présentes en état vide. |
| P4 | Moyen | `package-lock.json` verrouille les nouvelles dépendances. Fixtures produites de façon déterministe (générateur seedé, horloge et `git_sha` figés) et contrôlées par un test de synchronisation. E2e avec horloge figée (`page.clock`). |
| P5 | Moyen | Le front ne consomme que des fichiers conformes aux `schemas/` (types générés, F08 R5) ; les fixtures sont validées par `jsonschema` (R24). `dashboard/public/data/` reste non commité ; les fixtures vivent dans `dashboard/tests/fixtures/`. |
| P6 | Moyen | Job CI `dashboard` : installation de Chromium seul (`playwright install --with-deps chromium`), e2e sur build statique, estimation < 4 min de plus ; `timeout-minutes` porté de 10 à 15 (plafond de `test_repo_hygiene`). Lighthouse hors CI. Aucun secret. |
| P7 | Moyen | Un fichier absent, du JSON invalide ou un `schema_version` inattendu donnent un message nommant le fichier, sans écran blanc (R3). Une stratégie ou une date de marqueur inconnue n'interrompt jamais le rendu (R17). |
| P8 | **Fort** | Bandeau statique dans `index.html` (R5), vérifié sur chaque route en e2e et par `check:dist`. Chaque marqueur et chaque signal affiche confiance, `model_id` et `sharpe_oos` (R13, R17, R18) via `lib/markers.ts`, testé unitairement. |
| P9 | **Fort** | TypeScript strict (config existante : `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`), ESLint `strictTypeChecked`, types générés depuis `schemas/`. Tests unitaires (Vitest) et e2e (Playwright) en CI. |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `dashboard/index.html` | modifier | Titre « TradingHelper » (question 1), bandeau P8 statique conservé, script inline de thème dans `<head>`, `<div id="app">` (l'en-tête passe dans l'app). |
| `dashboard/src/main.tsx` | modifier | Monte `<App />`. |
| `dashboard/src/App.tsx` | modifier | Coque : en-tête, navigation, aiguillage des routes, chargement du manifest. |
| `dashboard/src/style.css` | modifier | Variables de thème (clair / sombre via `data-theme`), mise en page mobile d'abord, tableaux défilants, focus visible, cibles 44 px. |
| `dashboard/src/lib/format.ts` | créer | Formats `fr-FR` : prix, montants, pourcentages, confiance, dates, `null` → « — » (R11). |
| `dashboard/src/lib/dates.ts` | créer | Dates civiles (`CivilDate` = chaîne `YYYY-MM-DD`), date du jour à New York, `S'`, retard, état périmé, borne de période (R6, R16, Définitions). |
| `dashboard/src/lib/routes.ts` | créer | `parseHash` → union `Route` ; décodage et normalisation du symbole (R1, R14). |
| `dashboard/src/lib/urls.ts` | créer | `dataUrl(base, entry)` avec `?v=` (R2, R10). |
| `dashboard/src/lib/series.ts` | créer | Découpage des séries par période, conversion `null` → point absent, détection d'une série entièrement nulle (R15, R16). |
| `dashboard/src/lib/markers.ts` | créer | Options du sélecteur de stratégie, filtrage, alignement sur les dates de la série, enrichissement P8 depuis `manifest.strategies` (R17). |
| `dashboard/src/lib/theme.ts` | créer | Préférence `light | dark | system`, lecture/écriture `localStorage` tolérante, résolution avec `prefers-color-scheme` (R7). |
| `dashboard/src/lib/base100.ts` | créer (M3) | Base 100 d'une courbe (R19). |
| `dashboard/src/lib/*.test.ts` | créer | Tests Vitest de chaque module de `lib/` (R23). |
| `dashboard/src/data/loader.ts` | créer | `loadManifest`, `loadFile<T>` : `fetch`, cache mémoire, `DataError` typée (R2, R3). |
| `dashboard/src/data/useData.ts` | créer | Hook Preact `useFile(path)` → `{ status: "loading" | "ok" | "error", … }`. |
| `dashboard/src/hooks/useRoute.ts`, `useTheme.ts` | créer | Écoute de `hashchange`, préférence de thème et `matchMedia`. |
| `dashboard/src/components/Header.tsx` | créer | Titre, navigation, `data_as_of`, badge « Données périmées (N séances) », bascule de thème (R6, R7). |
| `dashboard/src/components/ErrorPanel.tsx`, `EmptyState.tsx` | créer | Message d'erreur nommant le fichier (R3), état vide (R4). |
| `dashboard/src/components/Change.tsx` | créer | Variation signée avec ▲/▼ (R8, R12). |
| `dashboard/src/components/Sparkline.tsx` | créer | SVG inline, sans bibliothèque, avec `aria-label` (dernière valeur) (R12, Q7). |
| `dashboard/src/components/ScrollTable.tsx` | créer | Conteneur de tableau à défilement horizontal propre (R9). |
| `dashboard/src/pages/Overview.tsx` | créer | Tableau des symboles (R12) ; sections M3 en état vide (R4, R13). |
| `dashboard/src/pages/Ticker.tsx` | créer | Résolution du symbole, sélecteurs (période, overlays, stratégie), import dynamique du graphique, détail du marqueur ; fiche signal vide en M1 (R14–R18). |
| `dashboard/src/pages/NotFound.tsx` | créer | « Page introuvable » + lien vers l'Overview (R1). |
| `dashboard/src/charts/priceChart.ts` | créer | Enveloppe `lightweight-charts` : chandeliers creux/pleins, volume, overlays, panneau RSI (lignes 30/70), marqueurs ▲/▼ libellés, thème (R8, R15, R17). |
| `dashboard/src/pages/{Portfolios,Portfolio,Models,Health}.tsx`, `src/charts/lineChart.ts` | créer (M3) | Pages M3 (R19–R22), `uplot`. |
| `dashboard/vite.config.ts` | modifier | Section `test` de Vitest (environnement `node`, `src/**/*.test.ts`). |
| `dashboard/tsconfig.json` | modifier | Inclure `e2e/` et `playwright.config.ts` ; types `vitest`. |
| `dashboard/eslint.config.js` | modifier | Ignorer `test-results/`, `playwright-report/`, `dist-*/`. |
| `dashboard/package.json`, `package-lock.json` | modifier | Dépendances (voir ci-dessous) ; scripts `test`, `test:e2e`, `lighthouse`. |
| `dashboard/playwright.config.ts` | créer | Chromium ; deux serveurs `vite preview` : base `/` (port 4173) et base `/TradingHelper/` (port 4174, build dans `dist-base/`) ; projet « mobile » 375 × 812. |
| `dashboard/e2e/support.ts` | créer | `useFixture(page, name)` (interception `**/data/**`), `failFile(page, path, kind)`, horloge figée, collecte des erreurs console. |
| `dashboard/e2e/*.spec.ts` | créer | `routing`, `loading`, `errors`, `empty`, `disclaimer`, `freshness`, `theme`, `a11y`, `mobile`, `base`, `overview`, `ticker` (R1–R10, R12, R14–R17, R25). |
| `dashboard/scripts/lighthouse.mjs` | créer | Build avec la fixture `m1` copiée dans `dist-lh/data/`, `vite preview`, 3 mesures Lighthouse mobile avec le Chromium de Playwright, médiane, octets transférés ; code 1 sous les seuils (R26). |
| `dashboard/scripts/check-dist.mjs` | modifier | Titre attendu « TradingHelper » (question 1). |
| `dashboard/tests/fixtures/{empty,m1,m1-signals}/` | générer | Jeux d'export commités (R24). |
| `tests/dashboard_fixtures.py` | créer | Construction des fixtures : config d'univers dédiée, prix synthétiques seedés, rapports et signaux de `tests/fixtures/export/`, appel de `export()` (F08) avec horloge et `git_sha` figés. `python -m tests.dashboard_fixtures` réécrit le dossier. |
| `tests/test_dashboard_fixtures.py` | créer | Fixtures à jour (régénération en dossier temporaire == commité) et conformes à `schemas/*.schema.json` (R24). |
| `.github/workflows/ci.yml` | modifier | Job `dashboard` : `npm test`, installation de Chromium, `npm run test:e2e` ; `timeout-minutes: 15` (R25). |
| `tests/test_repo_hygiene.py` | modifier | Le job `dashboard` exécute `npm test` et `npm run test:e2e` (R25). |
| `.gitignore` | modifier | `dashboard/test-results/`, `dashboard/playwright-report/`, `dashboard/dist-*/`. |
| `specs/02-architecture.md` | modifier | Arborescence du dashboard : `lib/` (pur), `data/`, `pages/`, `components/`, `charts/`, `e2e/`, `tests/fixtures/`. |
| `specs/features/F00-bootstrap/spec.md` | modifier | R12 : titre « TradingHelper » (question 1). |
| `CLAUDE.md` | modifier | Commandes `npm test`, `npm run test:e2e`, `npm run lighthouse`, régénération des fixtures ; `dashboard/src/lib/` parmi les modules purs. |
| `README.md` | modifier | Section Dashboard : pages, développement local, tests. |

## Interfaces / signatures
```ts
// src/lib/dates.ts   (pur : la date du jour est toujours un paramètre)
export type CivilDate = string;                         // "YYYY-MM-DD", jamais convertie en instant
export function dayNumber(d: CivilDate): number;        // jours depuis 1970-01-01 via Date.UTC (aucun fuseau)
export function fromDayNumber(n: number): CivilDate;
export function todayInNewYork(now: Date): CivilDate;   // Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" })
export function lastAssumedSession(today: CivilDate): CivilDate;            // S' : dernier lun–ven < today
export function sessionsBehind(d: CivilDate, today: CivilDate): number;     // lun–ven dans ]d, S']
export const STALE_AFTER = 3;
export function freshness(dataAsOf: CivilDate | null, today: CivilDate):
  | { kind: "none" } | { kind: "fresh"; behind: number } | { kind: "stale"; behind: number };
export type Period = "1M" | "6M" | "1A" | "5A" | "Max";
export function periodStart(last: CivilDate, period: Period): CivilDate | null;  // null pour Max ; fin de mois bornée

// src/lib/format.ts   (Intl.NumberFormat("fr-FR"))
export function formatPrice(x: number | null): string;      // 2 décimales si ≥ 1, sinon 4 ; « 232,40 $ »
export function formatAmount(x: number | null): string;     // « 1 234,56 $ »
export function formatPercent(x: number | null, opts?: { signed?: boolean }): string; // « +0,63 % »
export function formatConfidence(x: number | null): string; // « 67 % »
export function formatDate(d: CivilDate | null): string;    // « 23/11/2026 »
export const EMPTY = "—";

// src/lib/routes.ts
export type Route =
  | { page: "overview" }
  | { page: "ticker"; symbol: string }      // décodé, en majuscules
  | { page: "not_found" };                  // M3 : portfolios, portfolio, models, health
export function parseHash(hash: string): Route;

// src/lib/urls.ts
export function dataUrl(base: string, entry: { path: string; sha256: string }): string; // `${base}data/${path}?v=${sha256}`
export const MANIFEST_PATH = "manifest.json";

// src/lib/series.ts
export interface BarWindow { from: number; to: number }                       // indices inclusifs
export function periodWindow(dates: readonly CivilDate[], period: Period): BarWindow;
export function linePoints(dates: readonly CivilDate[], values: readonly (number | null)[], w: BarWindow):
  { time: CivilDate; value: number }[];                                    // null exclus (R15)
export function isAllNull(values: readonly (number | null)[]): boolean;

// src/lib/markers.ts
export function strategyOptions(markers: readonly ExportMarker[]): string[];   // triés, uniques
export interface MarkerView extends ExportMarker { modelId: string | null; sharpeOos: number | null; known: boolean }
export function visibleMarkers(markers: readonly ExportMarker[], strategy: string | null,
  dates: ReadonlySet<CivilDate>, strategies: readonly ManifestStrategy[]): MarkerView[];

// src/lib/theme.ts
export type ThemePreference = "light" | "dark" | "system";
export const THEME_KEY = "th-theme";
export function parsePreference(raw: string | null): ThemePreference;     // valeur inconnue → "system"
export function resolveTheme(pref: ThemePreference, prefersDark: boolean): "light" | "dark";

// src/data/loader.ts   (effets de bord)
export type DataErrorKind = "missing" | "invalid_json" | "schema_version";
export class DataError extends Error { readonly path: string; readonly kind: DataErrorKind }
export const EXPECTED_SCHEMA_VERSION = 1 as const;   // ManifestFile["schema_version"]
export function loadManifest(fetchFn?: typeof fetch): Promise<ManifestFile>;  // cache: "no-cache"
export function loadFile<T extends { schema_version: number }>(manifest: ManifestFile, path: string): Promise<T>;
// un fichier absent de manifest.files → DataError("missing") ; résultat mémorisé par path

// src/charts/priceChart.ts   (importé dynamiquement par pages/Ticker.tsx)
export interface PriceChartOptions { overlays: { sma20: boolean; sma50: boolean; sma200: boolean; bollinger: boolean } }
export interface PriceChart {
  setData(series: TickerSeries, window: BarWindow): void;
  setOverlays(o: PriceChartOptions["overlays"]): void;
  setMarkers(markers: readonly MarkerView[]): void;
  setTheme(theme: "light" | "dark"): void;
  destroy(): void;
}
export function createPriceChart(container: HTMLElement, opts: PriceChartOptions): PriceChart;
```
```python
# tests/dashboard_fixtures.py
FIXTURE_NAMES = ("empty", "m1", "m1-signals")
FIXTURES_DIR = REPO_ROOT / "dashboard" / "tests" / "fixtures"
FROZEN_NOW = datetime(2026, 11, 23, 22, 50, tzinfo=UTC); FROZEN_SHA = "0" * 40

def build_fixture(name: str, out: Path) -> None: ...   # données dans un dossier temporaire puis export()
def main(argv: Sequence[str] | None = None) -> int: ... # python -m tests.dashboard_fixtures [--check]
```
Contenu prévu des fixtures (seed 9, séances NYSE se terminant le 2026-11-23) : AAPL (300 séances, dates des signaux
F08 incluses), BRK.B (150 séances : `sma200` entièrement nulle, symbole avec point), NVDA (cours sous 1 $ : prix à
4 décimales), SPY (benchmark). `empty` : univers sans aucun fichier de prix. `m1-signals` : `m1` + les signaux de
`tests/fixtures/export/signals/`.

**Graphique (lightweight-charts v5).** Panneau 0 : chandeliers (`upColor` transparent + `borderUpColor` → creux ;
baissiers pleins), overlays en `LineSeries`, volume en `HistogramSeries` sur une échelle de prix secondaire ;
panneau 1 : RSI avec `createPriceLine` à 30 et 70. Marqueurs par `createSeriesMarkers` : BUY `arrowUp` `belowBar`
texte « BUY », SELL `arrowDown` `aboveBar` texte « SELL ». Le temps est passé en chaînes `YYYY-MM-DD` (jours ouvrés,
pas de fuseau). Le détail d'un marqueur est affiché dans une légende sous le graphique (accessible au clavier), mise à
jour par `subscribeCrosshairMove` et par une liste des marqueurs visibles.

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `lib/routes.ts`, `pages/NotFound.tsx`, aiguillage dans `App.tsx` | `routes.test.ts::parseHash` (routes connues, inconnues, M3 non livrées) ; `e2e/routing.spec.ts::deep link reload`, `::unknown route`, `::portfolios not delivered` |
| R2 | `data/loader.ts` (`no-cache`, `?v=`, cache), import dynamique dans `pages/Ticker.tsx` | `urls.test.ts::dataUrl` ; `e2e/loading.spec.ts::overview loads only manifest and overview`, `::urls carry manifest hash`, `::manifest no-cache`, `::chart chunk only on ticker`, `::file fetched once` |
| R3 | `DataError`, `ErrorPanel.tsx` | `e2e/errors.spec.ts::overview 404`, `::invalid json`, `::schema_version 2`, `::manifest missing` (bandeau présent, aucune `pageerror`) |
| R4 | `EmptyState.tsx`, sélecteurs conditionnels | `e2e/empty.spec.ts::empty fixture no data`, `::m1 sections empty`, `::strategy selector hidden` |
| R5 | Bandeau statique de `index.html` | `e2e/disclaimer.spec.ts::exact P8 text on every route` (routes, erreur, introuvable) ; `npm run check:dist` |
| R6 | `lib/dates.ts::freshness`, `Header.tsx` | `dates.test.ts::sessionsBehind` (semaine, week-end, férié compté, avant `S'`), `::freshness` (null, +3, +4) ; `e2e/freshness.spec.ts::+3 fresh`, `::+4 stale` (`page.clock`) |
| R7 | `lib/theme.ts`, `hooks/useTheme.ts`, script inline, `PriceChart.setTheme` | `theme.test.ts::parsePreference`, `::resolveTheme` ; `e2e/theme.spec.ts::toggle without reload`, `::persists after reload`, `::system follows emulated scheme`, `::chart background follows theme` |
| R8 | Palette CSS, chandeliers creux, `Change.tsx`, marqueurs libellés, focus visible | `e2e/a11y.spec.ts::no contrast violation light|dark` (`@axe-core/playwright`, règle `color-contrast`), `::keyboard reaches period selector` ; `e2e/ticker.spec.ts::hollow up candles`, `::marker labels` ; `format.test.ts::signed change arrow` |
| R9 | CSS mobile d'abord, `ScrollTable.tsx` | `e2e/mobile.spec.ts::no horizontal scroll` (chaque route livrée, 375 × 812), `::touch targets 44px` |
| R10 | `import.meta.env.BASE_URL` partout (`urls.ts`, liens) | `urls.test.ts::base prefix` ; `e2e/base.spec.ts::served under /TradingHelper/` (aucune requête hors préfixe) |
| R11 | `lib/format.ts`, `lib/dates.ts` | `format.test.ts` (`232,40 $`, `0,1234 $`, `1 234,56 $`, `+0,63 %`, `67 %`, `23/11/2026`, `null` → `—`) ; `dates.test.ts::civil date stable` (exécuté sous `TZ=America/Los_Angeles` et `TZ=Pacific/Auckland`) |
| R12 | `pages/Overview.tsx`, `Sparkline.tsx` | `e2e/overview.spec.ts::one row per symbol with sparkline`, `::benchmark flagged`, `::row links to ticker` |
| R13 | (M3) sections Overview | Esquisse : `e2e/overview.spec.ts` sur fixture `m3` (baselines, filtres, P8) ; en M1 : `e2e/empty.spec.ts::m1 sections empty` |
| R14 | `routes.ts` (décodage, majuscules), résolution dans `pages/Ticker.tsx` | `routes.test.ts::decodes and uppercases` ; `e2e/ticker.spec.ts::brk.b case-insensitive`, `::unknown symbol message` |
| R15 | `charts/priceChart.ts`, `lib/series.ts` | `series.test.ts::linePoints skips null`, `::isAllNull` ; `e2e/ticker.spec.ts::sma200 disabled short history`, `::default overlays` |
| R16 | `lib/dates.ts::periodStart`, `lib/series.ts::periodWindow` | `dates.test.ts::periodStart` (31 → 30 jours, 29 février), `series.test.ts::periodWindow` (historique court, Max) ; `e2e/ticker.spec.ts::1M first bar`, `::default 6M` |
| R17 | `lib/markers.ts`, `PriceChart.setMarkers`, légende | `markers.test.ts::strategyOptions`, `::filters by strategy`, `::drops dates outside series`, `::P8 enrichment unknown strategy` ; `e2e/ticker.spec.ts::m1-signals markers on 20/11 and 23/11` |
| R18 | (M3) fiche signal, `overview.latest_signals` | Esquisse : `e2e/ticker.spec.ts` sur `m3` ; en M1 : état vide (`e2e/empty.spec.ts`) |
| R19–R22 | (M3) pages, `lib/base100.ts`, `charts/lineChart.ts` | Esquisse : `base100.test.ts`, `e2e/{portfolios,portfolio,models,health}.spec.ts` sur `m3` |
| R23 | `src/lib/*.test.ts`, Vitest | `npm test` en CI |
| R24 | `tests/dashboard_fixtures.py` | `tests/test_dashboard_fixtures.py::test_fixtures_up_to_date[empty|m1|m1-signals]`, `::test_fixtures_match_json_schemas` |
| R25 | `playwright.config.ts`, `e2e/`, `ci.yml` | `npm run test:e2e` en CI ; `test_repo_hygiene.py::test_ci_dashboard_job_runs_dashboard_tests` |
| R26 | `scripts/lighthouse.mjs`, découpage du bundle | `npm run lighthouse` à la vérification (médiane ≥ 90, < 5 Mo) |

## Dépendances ajoutées
Versions : majeure courante à l'implémentation, fixée par `package-lock.json` (P4).

| Paquet | Type | Justification |
|---|---|---|
| `lightweight-charts` (v5) | dépendance | Prévu par `02-architecture.md` : chandeliers, histogramme, panneaux multiples (RSI), marqueurs natifs ; ≈ 45 Ko gzip, chargé seulement sur Ticker. Apache-2.0 : l'attribution TradingView (logo par défaut) est conservée. |
| `uplot` | dépendance (M3) | Prévu par `02-architecture.md` : courbes d'equity, drawdown, calibration ; ≈ 20 Ko. Ajouté avec les tâches M3, pas avant. |
| `vitest` | dev | Tests unitaires de `lib/` (R23) ; réutilise la config Vite, TypeScript sans étape de compilation. |
| `@playwright/test` | dev | E2e (R25) : interception réseau (fixtures, erreurs R3), horloge figée (`page.clock`, R6), émulation 375 px et `prefers-color-scheme` (R7, R9). |
| `@axe-core/playwright` | dev | Contrôle automatique des contrastes WCAG AA dans les deux thèmes (R8). |
| `lighthouse` | dev | Mesure R26 par `npm run lighthouse`, en local, avec le Chromium déjà installé par Playwright (pas en CI). |

Aucune dépendance Python ajoutée (`jsonschema` et `numpy` sont déjà présents). Pas de bibliothèque de routage, d'état ni
de composants : le besoin (six routes, données en lecture seule) ne le justifie pas.

## Risques & mitigations
- **Validation des données à l'exécution limitée.** Les types TS n'existent qu'à la compilation ; le loader vérifie
  seulement JSON, objet et `schema_version` (R3). Un fichier mal formé mais de bonne version pourrait casser un rendu.
  Mitigation : les fichiers sont validés par schéma à la production (F08) et les fixtures par `pytest` ; chaque page
  est entourée d'une limite d'erreur Preact qui affiche `ErrorPanel` au lieu d'un écran blanc. Pas d'`ajv` (≈ 120 Ko).
- **Approximation du calendrier** : un férié compte comme une séance (Q2), donc l'alerte peut apparaître une séance
  plus tôt (ex. après Thanksgiving). Assumé par la spec ; testé explicitement.
- **Lighthouse ≥ 90 sur mobile simulé** : Preact + données ≈ 10 Ko gzip pour l'Overview ; `lightweight-charts` hors du
  bundle initial ; pas de police web. Si le score est insuffisant, s'arrêter et mesurer avant d'optimiser au hasard.
- **Coût CI de Playwright** : installation de Chromium ≈ 1–2 min (mise en cache de `~/.cache/ms-playwright` par clé de
  version). Plafond de 15 min déjà imposé par `test_repo_hygiene`.
- **Fragilité des tests de graphique** : le canvas n'est pas inspectable. Mitigation : la logique (points, marqueurs,
  fenêtre) est dans `lib/` et testée unitairement ; l'e2e vérifie la légende et les options appliquées via un attribut
  `data-*` de test exposé par `PriceChart` (ex. nombre de marqueurs, overlays actifs), pas les pixels.
- **Fixtures périmées après une évolution de F08** : le test `test_fixtures_up_to_date` échoue alors en CI, avec la
  commande de régénération dans le message.
- **Contraste des couleurs haussier/baissier** sur fond sombre : palette choisie et vérifiée par axe-core dès la première
  tâche de thème, pas en fin de feature.
- **Fuseau du poste de développement** : les tests `dates.test.ts` sont lancés sous deux fuseaux extrêmes (variable `TZ`
  dans le script `test`), ce qui détecte toute conversion implicite en instant.

## ADR
Aucun ADR requis : Preact, `lightweight-charts` et `uplot` sont déjà fixés par `02-architecture.md` (F00 Q1) ; la
fraîcheur côté client, les fixtures commitées et la répartition des tests ont été décidées dans la spec (Q2, Q5, Q6).
Le routeur maison et l'absence de bibliothèque d'état sont des choix locaux, réversibles, documentés ici.

## Décisions (validées le 2026-11-25)
1. **Titre de la page** : « TradingHelper » ; F00 R12 et `scripts/check-dist.mjs` sont modifiés dans la même tâche que
   `index.html`.
2. **Critère R14** : `%5EGSPC` (impossible, `^` refusé par `SYMBOL_PATTERN`) remplacé dans la spec par `brk.b` → `BRK.B`
   et par le décodage `BRK%2DB` → `BRK-B` (test unitaire).
3. **Tests du graphique** : `PriceChart` expose son état (nombre de marqueurs, overlays actifs, thème) dans des
   attributs `data-*` du conteneur, lus par Playwright ; pas de captures d'écran de référence.
4. **Portée** : `/spec-tasks` ne découpe que les exigences `[M1]` ; le plan sera complété pour M3 une fois les formats
   `portfolios/*` et `models.json` fixés dans F08.

## Questions pour l'humain
Aucune pour M1.

---

# Plan M3 — pages Portfolios, Portfolio, Models, Health et sections M3 (R13, R18–R22)

> Rédigé le 2026-12-07 après F08 M3 (✔️ Done, PR #31) : les pré-requis de contrat de la spec sont réglés (contrat §7 :
> `portfolios/{strategy_id}.json`, `models.json`, `overview.leaderboard` / `latest_signals` / `kpis`,
> `manifest.strategies`, `health.runs[].paper`). Les types TS correspondants existent déjà (`src/types/export_*.ts`).
> Ce plan complète les esquisses M1 ; les décisions M1 restent valables.

## Résumé de l'approche M3
Même découpage qu'en M1 : logique dans `src/lib/` (pur, Vitest), rendu dans `src/pages/` et `src/components/`,
graphiques dans `src/charts/` chargés par `import()` dynamique. Aucun calcul de métrique côté client (P2, Hors
périmètre) : les seules transformations sont des mises en forme d'affichage prévues par la spec (base 100, poids du cash,
tri, filtres, géométrie des boîtes à moustaches).

1. **Routes** : `parseHash` reconnaît `#/portfolios`, `#/portfolio/:id`, `#/models`, `#/health` ; l'en-tête gagne une
   navigation (Vue d'ensemble, Portefeuilles, Modèles, Santé) avec `aria-current="page"`. Un `id` absent de
   `manifest.strategies` → « Page introuvable » (R20).
2. **Overview (R13)** : KPIs (meilleure stratégie sur 30 jours, equity de chaque stratégie), leaderboard (baselines et
   modèles distingués par un badge et l'ordre : modèles puis baselines, P3), derniers signaux filtrables par stratégie,
   action et symbole (`lib/signals.ts`). Chaque ligne du leaderboard mène à `#/portfolio/:id`. Toujours aucun
   `tickers/*` chargé (R2).
3. **Ticker (R18)** : la fiche « Signal du jour » lit `overview.latest_signals` (Q4, `overview.json` déjà en cache si
   l'Overview a été visitée) ; contributions de l'explication en barres horizontales HTML/CSS (signe + valeur, pas
   seulement la couleur, R8).
4. **Portfolios (R19)** : charge les `portfolios/*.json` de toutes les stratégies du manifest. Graphique : equity base 100
   (une ligne par stratégie, baselines en tirets, modèles en trait plein, P3) et, dans un second panneau, le drawdown
   exporté. Tableau des métriques live (`metrics` du fichier, formatées, aucune recalculée). Une stratégie sans séance
   (`as_of: null`) figure dans la légende et le tableau avec « Pas encore de séance ».
5. **Portfolio (R20)** : equity (montants) avec les `model_switch` en marqueurs annotés (« ancien → nouveau modèle »)
   et listés dans un tableau accessible ; répartition actuelle (positions `weight` + cash = `cash / equity`) en tableau et
   barre empilée ; journal des trades par date décroissante, avec « 250 derniers trades sur N » si `trades_total` dépasse
   le nombre exporté ; ordres en attente s'il y en a.
6. **Models (R21)** : leaderboard OOS (Sharpe, CAGR, MaxDD, percentile random) des baselines (`reference.baselines`) et
   des modèles non supprimés (`card.metrics_oos.financial`, `promotion.random_percentile`), avec statut ; boîtes à
   moustaches SVG (P5–P95, P25–P75, médiane) par métrique avec la position de chaque stratégie ; model cards ; courbe de
   calibration SVG avec diagonale. Périodes affichées (référence : `reference.period` ; modèle : `oos_period`), car elles
   diffèrent (risque F08).
7. **Health (R22)** : fraîcheur par ticker recalculée dans le navigateur (`sessionsBehind`, comme R6), tableau des runs
   (une ligne par séance, une cellule par étape `ingest` / `validate` / `paper` : code de sortie + compteurs, « — » si
   `null`), avertissements qualité avec « N avertissements non affichés ».
8. **Fixture `m3`** (`tests/dashboard_fixtures.py`) : jeu `m1-signals` + portefeuilles simulés par le moteur F04 sur les
   prix de la fixture (`simulate_portfolio`, F08 T38), registre (champion avec `model_switch`, candidat, modèle
   supprimé), `baselines.json`, `latest.json` avec explication, rapports de run avec section `paper` et plus de 100
   avertissements. Validée par `pytest` comme les autres jeux (R24).

### Graphiques : lightweight-charts pour les séries temporelles, SVG pour le reste (Q11, ADR 0006)
La spec et `02-architecture.md` prévoyaient `uPlot` pour les courbes. Décision : **ne pas l'ajouter** :

- les courbes d'equity et de drawdown sont des séries **datées** (jours de séance), exactement ce que
  `lightweight-charts` (déjà dépendance, déjà thémé, déjà testé par attributs `data-*`) sait tracer : plusieurs
  `LineSeries` avec `LineStyle.Dashed` pour les baselines, second panneau pour le drawdown, marqueurs natifs pour les
  `model_switch` ; dates en chaînes `YYYY-MM-DD` comme en M1, sans fuseau ;
- la calibration (≤ 10 points, axe `p` non temporel) et les boîtes à moustaches (5 percentiles) sont des dessins
  statiques minuscules : SVG inline comme les sparklines (Q7), accessibles (`<title>`, `aria-label`) et testables dans le
  DOM, là où un canvas ne l'est pas.

Gain : aucune dépendance ajoutée, un seul moteur de graphique à thémer et tester, Models et Health sans graphique canvas.
Conséquences : ADR 0006 (dérogation à `02-architecture.md`), amendement de la spec (« Dépendances introduites » : `uplot`
retiré ; R2 : `lightweight-charts` chargé par import dynamique « depuis les pages à graphique (Ticker, Portfolios,
Portfolio) », toujours absent du bundle initial). Le chunk `priceChart-*` reste propre au Ticker ; Vite place
`lightweight-charts` dans un chunk partagé, chargé seulement par ces pages.

Alternative rejetée : `uplot` (≈ 20 Ko gzip) pour equity, drawdown et calibration, chargé à la demande ; mêmes
pages, même découpage, attributs `data-*` exposés de la même façon.

## Vérification constitution (M3)
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | Faible | Aucun signal ni indicateur calculé : signaux, explications, equity et drawdown affichés tels qu'exportés. |
| P2 | Moyen | Aucune métrique recalculée : `metrics`, `metrics_oos`, percentiles, `random_percentile` et drawdown viennent des fichiers. Seules transformations d'affichage : base 100 (exigée par R19), poids du cash `cash / equity` (part de la répartition, R20), géométrie des boîtes. Revue : aucun `Math.std`/moyenne/max cumulatif dans `lib/` (test de structure `lib/noMetrics.test.ts` sur les sources M3). |
| P3 | **Fort** | Baselines présentes et distinguées : badge « baseline » et ordre dans le leaderboard de l'Overview et de Models, tirets sur Portfolios, points de couleur et forme distinctes sur les boîtes. Tests e2e sur `m3` : chaque baseline de la fixture apparaît sur `#/`, `#/portfolios`, `#/models`. |
| P4 | Moyen | Fixture `m3` déterministe (moteur F04 sur prix seedés, horloge et `git_sha` figés), vérifiée par `--check` en `pytest`. Aucune dépendance ajoutée (Q11, ADR 0006). |
| P5 | Moyen | Types générés depuis `schemas/` ; fixture `m3` validée par `jsonschema` ; `dashboard/public/data/` non commité. |
| P6 | Faible | Portfolios charge un fichier par stratégie (≤ 200 Ko chacun, F08 R19), à la demande ; Overview inchangée côté bundle (graphiques hors bundle initial), Lighthouse remesuré sur `m3` à la vérification. CI : quelques specs e2e de plus (< 1 min). |
| P7 | Moyen | Fichier de portefeuille absent ou invalide → `ErrorPanel` nommant le fichier sur la page concernée, les autres pages restent utilisables ; stratégie sans séance, famille sans champion, `reference: null`, percentile `null` → états vides ou « — », jamais d'exception. |
| P8 | **Fort** | Chaque signal (Overview, fiche Ticker) affiche confiance, `model_id` (« baseline » si `null`) et `sharpe_oos` ; bandeau statique sur les 4 nouvelles routes (`e2e/disclaimer.spec.ts` étendu). |
| P9 | **Fort** | TypeScript strict, ESLint `strictTypeChecked`, nouveaux modules `lib/` testés par Vitest, e2e sur la fixture `m3` (desktop, mobile 375 px, base `/TradingHelper/`). |

## Fichiers (M3)
| Fichier | Action | Rôle |
|---|---|---|
| `dashboard/src/lib/routes.ts` | modifier | Routes `portfolios`, `portfolio` (`id` décodé, comparé tel quel), `models`, `health` ; `portfolioHash(id)`, `NAV_ITEMS` (R1, R20). |
| `dashboard/src/lib/signals.ts` | créer | Options des filtres (stratégies, actions, symboles triés, uniques), filtrage combiné, signaux d'un symbole, libellé modèle (« baseline » si `null`) (R13, R18). |
| `dashboard/src/lib/leaderboard.ts` | créer | Ordre d'affichage (modèles puis baselines, puis `strategy_id`), lignes KPI (R13, P3). |
| `dashboard/src/lib/base100.ts` | créer | Base 100 d'une colonne d'equity (`null` si vide ou première valeur ≤ 0) (R19, R23). |
| `dashboard/src/lib/portfolio.ts` | créer | Répartition positions + cash (`cash / equity`), trades par date décroissante (ordre stable), annotations `model_switch`, mention de troncature (R20). |
| `dashboard/src/lib/models.ts` | créer | Lignes du leaderboard OOS (baselines + modèles non supprimés), métriques à boîte (percentiles complets), positions des stratégies, échelle et géométrie d'une boîte, points de calibration (R21). |
| `dashboard/src/lib/health.ts` | créer | Lignes de fraîcheur (retard calculé, `last_date: null` → « — »), statut par étape d'un run (`ok` / `échec` / absent), libellé des avertissements tronqués (R22). |
| `dashboard/src/lib/format.ts` | modifier | `formatRatio` (Sharpe, bêta : 2 décimales signées si besoin), `formatCount`, libellés de métriques (`METRIC_LABELS`) (R11). |
| `dashboard/src/lib/*.test.ts` | créer / modifier | Tests Vitest des modules ci-dessus ; `routes.test.ts` : les routes M3 ne sont plus introuvables (R23). |
| `dashboard/src/components/Header.tsx` | modifier | Navigation (4 liens, `aria-current`), tient sur 375 px (R1, R8, R9). |
| `dashboard/src/components/Badge.tsx` | créer | Badge « baseline » / « modèle » / statut (texte, pas seulement couleur, R8, P3). |
| `dashboard/src/components/SignalsTable.tsx` | créer | Tableau de signaux + filtres (sélecteurs masqués sans option, R4) (R13). |
| `dashboard/src/components/Explanation.tsx` | créer | Barres de contributions signées (R18). |
| `dashboard/src/components/BoxPlot.tsx`, `CalibrationChart.tsx` | créer | SVG inline avec `<title>` et `aria-label`, couleurs des variables CSS (R21). |
| `dashboard/src/pages/Overview.tsx` | modifier | KPIs, leaderboard, signaux (R13). |
| `dashboard/src/pages/Ticker.tsx` | modifier | Fiche « Signal du jour » depuis `overview.json` (R18). |
| `dashboard/src/pages/Portfolios.tsx`, `Portfolio.tsx`, `Models.tsx`, `Health.tsx` | créer | Pages M3 (R19–R22). |
| `dashboard/src/charts/lineChart.ts` | créer | Enveloppe `lightweight-charts` des séries d'equity / drawdown : lignes multiples, tirets pour les baselines, marqueurs `model_switch`, thème ; état en `data-*` (`data-series`, `data-first-values`, `data-styles`, `data-switches`). Importé dynamiquement. |
| `dashboard/src/App.tsx` | modifier | Aiguillage des 4 routes. |
| `dashboard/src/style.css` | modifier | Navigation, badges, barres d'explication et de répartition, SVG ; palette de séries (≥ 6 couleurs AA sur les deux fonds). |
| `dashboard/e2e/support.ts` | modifier | `FixtureName` + `"m3"`. |
| `dashboard/e2e/{portfolios,portfolio,models,health}.spec.ts` | créer | Critères M3 (R19–R22). |
| `dashboard/e2e/{overview,ticker,routing,disclaimer,mobile,a11y,loading,base}.spec.ts` | modifier | `m3` : R13, R18 ; routes M3 livrées (plus « introuvables ») ; P8, 375 px, contraste, chargement à la demande et base sur les nouvelles routes. |
| `tests/dashboard_fixtures.py` | modifier | Jeu `m3` (point 4) ; docstring. |
| `tests/test_dashboard_fixtures.py` | modifier | `test_m3_sections_empty` limité aux jeux M1 ; `test_m3_fixture_content` (baselines, champion, `model_switch`, explication, `paper`, avertissements tronqués). |
| `dashboard/tests/fixtures/m3/` | générer | Jeu commité (R24). |
| `specs/adr/0006-graphiques-m3-sans-uplot.md` | créer | Dérogation à `02-architecture.md`. |
| `specs/02-architecture.md`, `specs/features/F09-dashboard/spec.md` | modifié (2026-12-07) | `uPlot` retiré ; R2, « Dépendances introduites » et décisions Q11–Q16 amendés. |
| `README.md`, `CLAUDE.md` | modifier | Pages du dashboard ; jeu `m3`. |

## Interfaces / signatures (M3)
```ts
// src/lib/routes.ts
export type Route =
  | { page: "overview" } | { page: "ticker"; symbol: string }
  | { page: "portfolios" } | { page: "portfolio"; id: string }   // id décodé, sans changement de casse
  | { page: "models" } | { page: "health" } | { page: "not_found" };
export function portfolioHash(id: string): string;               // `#/portfolio/${encodeURIComponent(id)}`
export const NAV_ITEMS: readonly { page: "overview" | "portfolios" | "models" | "health"; hash: string; label: string }[];

// src/lib/signals.ts
export interface SignalFilters { strategy: string | null; action: "BUY" | "HOLD" | "SELL" | null; symbol: string | null }
export function signalOptions(signals: readonly ExportSignal[]): { strategies: string[]; actions: string[]; symbols: string[] };
export function filterSignals(signals: readonly ExportSignal[], f: SignalFilters): ExportSignal[];
export function signalsForSymbol(signals: readonly ExportSignal[], symbol: string): ExportSignal[];
export function modelLabel(modelId: string | null): string;      // « baseline » si null

// src/lib/leaderboard.ts
export function orderRows<T extends { strategy_id: string; kind: "baseline" | "model" }>(rows: readonly T[]): T[];

// src/lib/base100.ts
export function base100(equity: readonly number[]): number[] | null;   // equity[i] / equity[0] * 100

// src/lib/portfolio.ts
export interface AllocationRow { label: string; symbol: string | null; value: number; weight: number }  // cash : symbol null
export function allocation(p: PortfolioExportFile): AllocationRow[];   // positions (ordre du fichier) puis cash
export function tradesNewestFirst(trades: readonly PortfolioTrade[]): PortfolioTrade[];
export function modelSwitches(events: readonly PortfolioEvent[]): { date: CivilDate; from: string | null; to: string }[];
export function truncationNote(shown: number, total: number): string | null;   // « 250 derniers trades sur 7 257 »

// src/lib/models.ts
export interface OosRow { strategyId: string; kind: "baseline" | "model"; status: string | null;
  sharpe: number | null; cagr: number | null; maxDrawdown: number | null; randomPercentile: number | null;
  period: [CivilDate, CivilDate] }
export function oosRows(models: ModelsFile): OosRow[];             // baselines + modèles non supprimés (P3)
export function boxMetrics(models: ModelsFile): MetricName[];      // métriques aux 5 percentiles non nuls, ordre du contrat
export interface Box { p5: number; p25: number; p50: number; p75: number; p95: number }
export function boxScale(box: Box, points: readonly number[]): { min: number; max: number };  // inclut les points hors boîte
export function toX(value: number, scale: { min: number; max: number }, width: number): number;

// src/lib/health.ts
export interface FreshnessRow { symbol: string; lastDate: CivilDate | null; behind: number | null; stale: boolean }
export function freshnessRows(tickers: readonly HealthTicker[], today: CivilDate): FreshnessRow[];
export type StepStatus = { kind: "absent" } | { kind: "ok" | "failed"; exitCode: 0 | 1; summary: string };
export function stepStatus(run: HealthRun, step: "ingest" | "validate" | "paper"): StepStatus;

// src/charts/lineChart.ts   (importé dynamiquement par Portfolios et Portfolio)
export interface LineSeriesInput { id: string; kind: "baseline" | "model"; dates: readonly CivilDate[]; values: readonly number[] }
export interface LineChart {
  setSeries(main: readonly LineSeriesInput[], lower?: readonly LineSeriesInput[]): void;  // lower : panneau drawdown
  setSwitches(switches: readonly { date: CivilDate; label: string }[]): void;
  setTheme(theme: "light" | "dark"): void;
  destroy(): void;
}
export function createLineChart(container: HTMLElement, opts: { valueFormat: "base100" | "amount" }): LineChart;
```
```python
# tests/dashboard_fixtures.py
FIXTURE_NAMES = ("empty", "m1", "m1-signals", "m3")
# m3 : sources de m1-signals + M3_STRATEGIES (buy_hold, buy_hold_spy inactif sans séance, random_s42, sma_cross,
# lgbm_dir5) ; portefeuilles simulate_portfolio / synthetic_portfolio sur _prices() ; lgbm_dir5 avec model_switch ;
# registre : modèle supprimé, champion, candidat (synthetic_model_card, calibration 10 classes) ; baselines_data ;
# latest.json du 2026-11-23 (signal ML AAPL avec 5 contributions, signaux de baselines sans explication) ;
# rapports de run : section paper sur le plus récent, absente sur l'autre, 130 avertissements qualité (30 tronqués).
```

## Traçabilité exigences M3 → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 (M3) | `routes.ts`, `NAV_ITEMS`, `Header.tsx`, `App.tsx` | `routes.test.ts::parseHash` (4 routes M3, `portfolio/<id>` décodé, id vide → introuvable) ; `e2e/routing.spec.ts` (liens profonds M3 rechargés ; `#/portfolio/inconnu` → « Page introuvable » ; navigation) |
| R2 (M3) | Chargement à la demande, import dynamique de `lineChart` | `e2e/loading.spec.ts` (Overview `m3` sans `tickers/*` ni `portfolios/*` ; Models et Health sans chunk `lightweight-charts` ; `?v=` sur `portfolios/*`) |
| R4 (M3) | États vides (sans séance, sans champion, `reference: null`, sans avertissement) | `models.test.ts`, `health.test.ts` ; `e2e/empty.spec.ts` (`m1` : routes M3 en états vides, sans erreur) |
| R5, R9 (M3) | Bandeau statique, CSS mobile | `e2e/disclaimer.spec.ts` et `e2e/mobile.spec.ts` étendus aux 4 routes sur `m3` (`scrollWidth <= 375`, cibles 44 px) |
| R8 (M3) | Badges texte, tirets, barres signées, focus | `e2e/a11y.spec.ts` (contraste axe sur les 4 routes, deux thèmes ; filtres au clavier) |
| R11 (M3) | `formatRatio`, `METRIC_LABELS` | `format.test.ts` (Sharpe `1,17`, `−0,42`, `null` → `—`) |
| R13 | `Overview.tsx`, `SignalsTable.tsx`, `lib/signals.ts`, `lib/leaderboard.ts` | `signals.test.ts` (options, filtres combinés, `modelLabel`), `leaderboard.test.ts` ; `e2e/overview.spec.ts` (`m3` : KPIs, 4 baselines + modèle, filtres stratégie/action/symbole, confiance, modèle, `sharpe_oos`) |
| R17 (M3) | inchangé (détail du marqueur depuis `manifest.strategies`) | `e2e/ticker.spec.ts` (`m3` : `model_id` du champion et `sharpe_oos` dans le détail) |
| R18 | `Ticker.tsx`, `Explanation.tsx`, `signalsForSymbol` | `signals.test.ts::signalsForSymbol` ; `e2e/ticker.spec.ts` (`m3` : AAPL avec 5 contributions signées ; symbole à signal sans explication → « Pas d'explication disponible ») |
| R19 | `Portfolios.tsx`, `base100.ts`, `lineChart.ts` | `base100.test.ts` (première valeur 100, vide → `null`) ; `e2e/portfolios.spec.ts` (`data-series` = stratégies avec séance, `data-first-values` tous à 100, `data-styles` tirets pour les baselines, métriques du tableau égales au fichier formaté, stratégie sans séance signalée) |
| R20 | `Portfolio.tsx`, `lib/portfolio.ts`, `lineChart.ts` | `portfolio.test.ts` (répartition sommant à 1 à 1e-3 près, cash en dernier, trades décroissants et stables, `model_switch`, troncature) ; `e2e/portfolio.spec.ts` (`data-switches="1"` et ligne du tableau à la date, total des poids affiché 100 %, trades triés, `#/portfolio/inconnu` → introuvable) |
| R21 | `Models.tsx`, `lib/models.ts`, `BoxPlot.tsx`, `CalibrationChart.tsx` | `models.test.ts` (lignes OOS baselines + modèles non supprimés, métriques à boîte, échelle incluant les points, `toX`) ; `e2e/models.spec.ts` (boîtes par métrique avec un point par stratégie, cards du champion et du candidat, calibration avec diagonale et 10 points) |
| R22 | `Health.tsx`, `lib/health.ts` | `health.test.ts` (retard, `null` → « — », statut par étape, avertissements tronqués) ; `e2e/health.spec.ts` (horloge `S' + 4` → tickers périmés, `+ 3` → frais ; section absente → « — » ; « 30 avertissements non affichés ») |
| R23 (M3) | Nouveaux modules `lib/` | `npm test` (deux fuseaux) |
| R24 (M3) | Jeu `m3` | `test_dashboard_fixtures.py::test_fixtures_up_to_date[m3]`, `::test_fixtures_match_json_schemas[m3]`, `::test_m3_fixture_content` |
| R25 (M3) | Specs e2e sur `m3` | `npm run test:e2e` (desktop, mobile, base) en CI |
| R26 (M3) | Overview sans graphique ni portefeuille | `npm run lighthouse` relancé à la vérification (fixture `m1`, comme M1 ; mesure complémentaire sur `m3` notée) |

## Dépendances ajoutées (M3)
Aucune (`lightweight-charts` déjà présent, SVG inline). `uplot`, prévu par la spec d'origine, n'est pas ajouté (Q11).

## Risques & mitigations (M3)
- **Canvas non inspectable** : comme en M1, l'état tracé est exposé en `data-*` (`lineChart.ts`) et la logique est dans
  `lib/`. Boîtes et calibration en SVG : vérifiables directement dans le DOM.
- **Périodes différentes** (référence des baselines vs OOS des modèles, risque F08) : chaque ligne du leaderboard OOS
  affiche sa période ; une note explique que les métriques ne sont pas sur la même fenêtre.
- **Échelle des boîtes** : un point très éloigné écrase la boîte. `boxScale` englobe boîte et points ; testé avec des
  valeurs extrêmes.
- **Poids arrondis** : `weight` exporté à 4 décimales ; la somme affichée peut valoir 99,99 %. Le total affiché est la
  somme des valeurs affichées, testée à 1e-3 près ; pas de « correction » de l'arrondi.
- **Fichiers de portefeuilles multiples sur Portfolios** (5 × ≤ 200 Ko) : chargés en parallèle après le manifest ; un
  échec sur l'un affiche `ErrorPanel` pour ce fichier et le reste de la page (P7).
- **Navigation sur mobile** : 4 liens + titre + date + thème dans 375 px ; la navigation passe sur sa propre ligne
  défilante si besoin, vérifiée par `e2e/mobile.spec.ts`.
- **Tests M1 « introuvable »** : `routing.spec.ts` et `routes.test.ts` listaient `#/portfolios`, `#/models`, `#/health`,
  `#/portfolio/buy_hold` comme introuvables ; ils sont réécrits dans la tâche des routes (comportement attendu par R1 :
  « route `[M3]` non encore livrée »).

## ADR (M3)
**ADR 0006 — Graphiques M3 avec lightweight-charts et SVG, sans uPlot** : contexte
(`02-architecture.md` prévoit uPlot), décision, conséquences (une dépendance de moins, R2 amendé), alternative rejetée. Rédigée : `specs/adr/0006-graphiques-m3-sans-uplot.md`.

## Points validés (M3, 2026-12-07 ; décisions Q11–Q16 de la spec)
1. **Graphiques** : `lightweight-charts` pour equity et drawdown, SVG inline pour boîtes à moustaches et calibration,
   **sans `uplot`** (ADR 0006, amendement de R2 et de « Dépendances introduites »). Sinon, `uplot` comme prévu.
2. **Leaderboard OOS de Models** : baselines de `reference` + **tous les modèles non supprimés** (≤ 6 par famille, avec
   statut), et pas seulement les champions : sans champion (cas actuel du dépôt), la table ne montrerait aucun modèle.
3. **Boîtes à moustaches** : une par métrique dont les 5 percentiles sont non nuls (jusqu'à 14), dans l'ordre du
   contrat, avec la position des baselines et des modèles non supprimés ; pas seulement Sharpe, CAGR et MaxDD.
4. **Fixture `m3` du dashboard** construite sur les prix de `m1-signals` (AAPL, BRK.B, NVDA, SPY, 300 séances) avec
   des portefeuilles simulés par le moteur, et non copiée de `tests/fixtures/export/m3/` (prix différents, 38 séances,
   pas d'explication ni de section `paper`).
5. **Navigation** : liens Vue d'ensemble / Portefeuilles / Modèles / Santé dans l'en-tête de chaque page.
6. **Répartition** : poids du cash affiché `cash / equity` (seule division faite côté client hors base 100), positions
   dans l'ordre du fichier puis cash.

## Amendement M3 : libellé du modèle (Q17, 2026-12-07)
Constat du smoke test T43 : `modelLabel(null)` rendait « baseline » pour `lgbm_dir5` sans champion, et les marqueurs
Ticker affichaient « — » pour la même valeur. Correction :

```ts
// src/lib/signals.ts — remplace modelLabel(modelId)
export function modelLabel(modelId: string | null, kind: "baseline" | "model" | undefined): string;
// modelId renseigné → modelId ; sinon kind "baseline" → « baseline », "model" → « aucun champion », undefined → « — »
// src/lib/signals.ts — kind d'une stratégie du manifest (undefined si absente)
export function strategyKind(manifest: ManifestFile, strategyId: string): "baseline" | "model" | undefined;
```

| Fichier | Action | Usage |
|---|---|---|
| `dashboard/src/lib/signals.ts` (+ test) | modifier | `modelLabel(modelId, kind)`, `strategyKind` (R13, R17, R18, Q17). |
| `dashboard/src/components/SignalsTable.tsx`, `src/pages/Overview.tsx` | modifier | La table reçoit le manifest (ou une fonction `kindOf`) pour le libellé (R13). |
| `dashboard/src/pages/Ticker.tsx` | modifier | Signal du jour (R18) et détail des marqueurs (R17) : même libellé. |
| `dashboard/src/pages/Portfolio.tsx` | modifier | « Modèle » du portefeuille : même libellé (R20, Q17). |
| `tests/dashboard_fixtures.py`, `dashboard/tests/fixtures/m3/` | modifier si besoin | Une stratégie `model` sans `model_id` dans `m3` pour l'e2e (sinon surcharge de route dans le test). |

Tests : `signals.test.ts` (4 cas : id, baseline, aucun champion, inconnue) ; e2e `overview-m3.spec.ts`,
`ticker-m3.spec.ts` (carte et marqueur), `portfolio.spec.ts` : stratégie `model` sans champion → « aucun champion »,
jamais « baseline ». Constitution : P8 renforcé (le modèle affiché ne trompe plus sur la nature de la recommandation),
P2 inchangé (aucun calcul, simple choix de libellé). Aucune dépendance.

