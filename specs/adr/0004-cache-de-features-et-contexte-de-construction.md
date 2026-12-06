# 0004 — Cache de features et contexte de construction des stratégies

- **Date** : 2026-12-05
- **Statut** : Acceptée
- **Features concernées** : F06 (`ml_classifier`, `th train`), F07 (signaux et paper trading des modèles ML), F04
  (harnais anti-look-ahead, sans modification du moteur)

## Contexte
Une stratégie ML a besoin, à chaque séance `t`, de la ligne de features `(t, s)` de chaque candidat (F03 R2). Elle en
a aussi besoin à l'entraînement, pour toutes les lignes de sa fenêtre.

- **Coût.** `features.builder.build(data, until)` recalcule tout l'historique : environ 0,5 s pour 20 tickers sur
  17 ans. L'appeler à chaque `decide` sur environ 2 900 séances out-of-sample coûterait près de **24 min par
  famille**. C'est incompatible avec le budget du moteur (F04 R21), avec celui de `ml_classifier` (F06 R17 : run de
  2 520 séances en moins de 5 s) et avec l'entraînement hebdomadaire en moins de 60 min (P6).
- **Exactitude.** EMA, RSI de Wilder et ATR sont des récurrences qui dépendent de **tout** l'historique du symbole.
  Calculer les features sur une fenêtre de queue de la vue donnerait des valeurs différentes de celles de la matrice
  d'entraînement.
- **Warm-up.** `walk_forward.run` (F04 R20) passe à `fit` une vue bornée par `since = train_start`. Un `build` sur
  cette vue perdrait 251 séances (environ un an sur cinq) et ferait repartir les récurrences de `train_start`.
- **P1.** `DecisionContext` n'expose qu'une vue tronquée à `ctx.date`, et le moteur n'offre aucun autre accès aux
  données. Le registre des stratégies (`strategies.build(entry)`, F05 R1) ne transmet que l'entrée de config.
- **Garantie existante.** F03 garantit et teste (test de propriété avec `truncated`) que les lignes `<= t` de
  `build(data, until=T)` ne dépendent pas de `T >= t` ni des barres postérieures à `t`.

## Options envisagées
1. **`build` à chaque séance, sur la vue de `ctx`.**
   - Avantages : aucune donnée au-delà de `t` n'est jamais accessible à la stratégie.
   - Inconvénients : environ 24 min par famille et par walk-forward, budgets F04 R21 et F06 R17 impossibles.
2. **Calcul incrémental des features** (état des récurrences conservé d'une séance à l'autre).
   - Avantages : coût constant par séance, sans donnée future.
   - Inconvénients : seconde implémentation de chaque définition F03 (risque de divergence avec la matrice
     d'entraînement), état à sérialiser pour la reprise du paper trading (F07), stratégie à état contraire à
     l'esprit de F05 R9.
3. **Fenêtre de queue** (les N dernières barres de la vue).
   - Avantages : simple, sans état.
   - Inconvénients : inexact pour EMA, RSI et ATR. Les features d'inférence différeraient de celles d'entraînement.
4. **Amender F04 R20** pour que `fit` reçoive tout l'historique jusqu'à `until`.
   - Avantages : règle le warm-up de `fit`.
   - Inconvénients : modifie une feature terminée et son critère (« `fit` ne reçoit jamais de barre `< train_start` »),
     et ne règle pas le coût de `decide`.
5. **Cache de features construit une fois et lu par date** (retenue).
   - Avantages :
     - un seul `build` par commande (environ 5 s, budget F03 R8 de 30 s) ;
     - valeurs exactes et identiques à l'entraînement et à l'inférence ;
     - warm-up calculé depuis le début des données ;
     - lecture en O(1) par séance ;
     - aucun changement du moteur ni de F04.
   - Inconvénients : la stratégie détient des lignes postérieures à `ctx.date`. P1 n'est plus garanti par
     construction, mais par discipline et par test.

## Décision
Option 5 (spec F06, décisions Q2 et Q3 ; R2, R12, R18).

- **`models.dataset.FeatureCache`** est construit **une fois par commande** à partir de
  `features.builder.build_arrays(market_data, until=market_data.last_date)`. Il contient des tableaux numpy triés par
  date puis symbole et l'indice de début de chaque date. Il offre :
  - `rows_on(day)` : les lignes d'une séance, en O(1) ;
  - `rows_between(since, until)` : une tranche, par recherche dichotomique.
- **Règles de lecture** (P1) :
  - `decide(ctx)` ne lit que `rows_on(ctx.date)` ;
  - `fit(history, until)` ne lit que `rows_between(history.since, until)`, et ses labels sont calculés sur la vue
    `history` (F03 R6 : nuls sur les `h+1` dernières séances avant `until`).
- **Transmission du cache** :
  - par un **`BuildContext`** facultatif de `strategies.build(entry, context)` : données de marché, cache et racine
    du registre de modèles (mode production, F07). Les baselines ignorent ce contexte, et `ml_classifier` sans
    contexte lève `StrategyConfigError` ;
  - par une **fermeture** dans `th train` : la fabrique sans argument passée à `walk_forward.run` partage le même
    cache entre tous les segments.
- **Le cache n'est jamais écrit sur disque** (F03 R8, P5).

### Garanties
- **F03** : les lignes `<= t` du cache sont celles que donnerait `build(data, until=t)`. Il n'y a pas de différence
  de valeur entre « cache complet » et « calcul à la date ».
- **Harnais** : `tests/support/look_ahead.py` gagne `assert_no_look_ahead_with_data(factory_for_data, market_data,
  dates)`, dont la fabrique reçoit la donnée servant à construire le cache. À chaque date `t`, il compare la
  décision d'une stratégie construite sur `market_data` à celle d'une stratégie construite sur
  `market_data.truncated(t)`. Le cache tronqué n'a pas de ligne `> t`, donc toute lecture au-delà de `ctx.date`
  change la décision et fait échouer le test. `assert_no_look_ahead` délègue à cette variante, sans changer de
  comportement.
- **Test de `fit`** : un `fit` sur le cache de `market_data` et un `fit` sur celui de `market_data.truncated(until)`
  doivent produire des `model.txt` identiques.
- **Couverture** : tout type de `strategies.REGISTRY` passe le harnais avec données (CLAUDE.md, F06 R18). Un type
  sans entrée d'exemple fait échouer `test_every_registry_type_has_sample_entries`.

## Conséquences
- **Mémoire** : environ 85 000 lignes × 28 colonnes × 8 octets, soit environ 19 Mo pour 20 tickers sur 17 ans. C'est
  acceptable sur `ubuntu-latest`. Revoir la décision au-delà de quelques centaines de tickers (en même temps que le
  passage des prix sur une branche dédiée, voir l'architecture).
- **P1 repose sur le harnais** : une stratégie ML détient par construction des données postérieures à `ctx.date`. Le
  harnais avec données et le test de `fit` deviennent la seule barrière automatisée. Ils sont obligatoires pour tout
  nouveau type de stratégie qui utilise le cache.
- **Indépendance de l'historique** : le cache dépend de toutes les données chargées. Une réécriture d'historique
  (F01 R4) change les features passées, ce qui est déjà accepté par F03 (hors périmètre) : un backtest relancé utilise
  les données courantes.
- **F07** : `th paper` (portefeuilles et signaux) construit un `BuildContext` (données chargées jusqu'à `S`, cache, racine du
  registre) pour chaque stratégie ML ; un cache unique est partagé entre familles.
- **F04 inchangé** : `walk_forward.run` continue de passer à `fit` la vue `[train_start, until]` ; le warm-up est
  porté par le cache et non par la vue.
- **pandas confiné** : `build_arrays` et `direction_arrays` (numpy) restent dans `features/builder.py` et
  `features/labels.py`, et `models/` n'importe pas pandas (F03 Q5).
