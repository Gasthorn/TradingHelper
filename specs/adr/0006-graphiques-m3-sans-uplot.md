# 0006 — Graphiques M3 avec lightweight-charts et SVG, sans uPlot

- **Date** : 2026-12-07
- **Statut** : Acceptée
- **Features concernées** : F09 (pages Portfolios, Portfolio, Models ; amendement de R2 et des dépendances, décision
  Q11), `02-architecture.md` (stack « Graphiques »)

## Contexte
`02-architecture.md` prévoyait `lightweight-charts` pour les chandeliers et `uPlot` pour les courbes. La spec F09
listait donc `uplot` comme dépendance M3 (courbes d'equity, drawdown, calibration) et R2 limitait le chargement de
`lightweight-charts` à la page Ticker.

À l'écriture du plan M3, les graphiques à produire sont :

- **equity et drawdown** (Portfolios, Portfolio) : séries datées par séance, plusieurs lignes, baselines en tirets,
  marqueurs `model_switch` ;
- **calibration** (Models) : au plus 10 points sur un axe de probabilité, plus la diagonale de référence ;
- **boîtes à moustaches** (Models) : 5 percentiles par métrique et un point par stratégie.

`lightweight-charts` est déjà une dépendance (M1), thémée, chargée à la demande, et ses graphiques sont vérifiés en
e2e par des attributs `data-*` (canvas non inspectable). Les sparklines de l'Overview sont déjà en SVG inline (Q7).

## Options envisagées
1. **`uPlot` pour toutes les courbes M3** (prévu à l'origine).
   - Avantages : conforme à l'architecture initiale ; axes non temporels natifs (calibration).
   - Inconvénients : une dépendance de plus (≈ 20 Ko gzip) ; un second moteur de graphique à thémer, à charger à la
     demande et à instrumenter en `data-*` ; boîtes à moustaches non natives (à dessiner à la main de toute façon).
2. **`lightweight-charts` pour tout.**
   - Avantages : une seule bibliothèque.
   - Inconvénients : l'axe horizontal est temporel ; la calibration et les boîtes ne s'y prêtent pas sans détourner
     l'axe des temps.
3. **`lightweight-charts` pour les séries datées, SVG inline pour les petits graphiques non temporels** (retenue).
   - Avantages : aucune dépendance ajoutée ; un seul moteur canvas, déjà thémé et testé ; calibration et boîtes en SVG
     accessibles (`<title>`, `aria-label`) et vérifiables directement dans le DOM ; page Models sans canvas.
   - Inconvénients : code de géométrie SVG à écrire (mis dans `src/lib/models.ts`, pur et testé par Vitest) ; `R2` et
     `02-architecture.md` à amender.

## Décision
Option 3.

- `src/charts/lineChart.ts` enveloppe `lightweight-charts` pour l'equity (base 100 ou montants), le drawdown (second
  panneau) et les marqueurs `model_switch`. Il est importé dynamiquement par Portfolios et Portfolio et expose son état
  en `data-*`.
- Les boîtes à moustaches et la calibration sont des composants SVG (`BoxPlot.tsx`, `CalibrationChart.tsx`) dont la
  géométrie vient de `src/lib/models.ts`.
- R2 (F09) devient : `lightweight-charts` est chargé par import dynamique depuis les pages à graphique uniquement
  (Ticker en M1 ; Ticker, Portfolios et Portfolio en M3), jamais dans le bundle initial.
- `uplot` est retiré des dépendances de F09 et de la stack de `02-architecture.md`.

## Conséquences
- **Pas de nouvelle dépendance** pour M3 (P4).
- **Bundle initial inchangé** : la bibliothèque reste dans un chunk partagé, chargé seulement par les pages à graphique ;
  `e2e/loading.spec.ts` vérifie que l'Overview, Models et Health ne le demandent pas.
- **Tout nouveau graphique daté** passe par `lineChart.ts` ou `priceChart.ts` ; un graphique non temporel et petit se
  fait en SVG inline. Un besoin qui ne rentre dans aucun des deux (nuage de points dense, axe logarithmique non daté…)
  demandera un nouvel ADR plutôt qu'un ajout silencieux de bibliothèque.
