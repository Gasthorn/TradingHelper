# F04 — Moteur de backtest & métriques

- **Statut** : ✔️ Done
- **Milestone** : M2
- **Dépend de** : F01 (format des prix §2), F02 (règles de qualité bloquantes, `data/quality.py`)
- **Contrats** : `03-data-contracts.md` §2 (lecture), §3 (portefeuille : F04 complète le contrat et crée le modèle
  pydantic) ; `config/backtest.yaml` (F04 complète les clés posées par F00)
- **Principes clés** : P1 (pas de look-ahead), P2 (un seul moteur), P4 (déterminisme), P6 (temps de calcul), P9 (couverture)

## Objectif
Un moteur unique, événementiel séance par séance, qui simule une stratégie sur une période et produit un état de
portefeuille conforme au contrat §3, ainsi que des métriques de performance. Le même code sert au backtest historique,
au walk-forward (F06) et au paper trading quotidien en mode incrémental (F07).

## User stories
- En tant que baseline ou modèle (F05, F06), je veux être simulé avec des frais réalistes et une exécution à l'ouverture
  suivante afin que ma performance soit comparable et honnête (P1, P3).
- En tant que paper trading (F07), je veux reprendre un portefeuille persisté et l'avancer de quelques séances en
  obtenant exactement le même résultat qu'un backtest en une fois (P2).
- En tant qu'entraînement (F06), je veux un walk-forward qui ne montre jamais à `fit` des données au-delà de la fenêtre
  d'entraînement et qui renvoie une seule courbe out-of-sample.
- En tant qu'export (F08), je veux des métriques calculées par une seule fonction, y compris sur une courbe courte.

## Définitions
- **Séance** : séance NYSE (`data/calendar.py`). Le moteur itère sur les séances NYSE ; un jour férié n'est jamais
  simulé.
- **Symboles négociables** : symboles de l'univers (`config/universe.yaml`) ∪ benchmark.
- **Prix de simulation** : `open` et `close` tels que stockés (§2, ajustés des **splits uniquement**). `adj_close` ne
  sert qu'à dériver les dividendes (R12) et les rendements du benchmark (R18).
- **Clôture de référence** `c_s(t)` : `close` du symbole `s` à `t` s'il a une barre, sinon dernier `close` de date `< t` ;
  indéfinie si aucune barre `<= t`.
- **Equity** `E_t = cash_t + Σ_s qty_s × c_s(t)` après les opérations de la séance `t`.
- **Poids courant** `w_s(t) = qty_s × c_s(t) / E_t`.
- **Facteur d'ajustement** `f_t = adj_close_t / close_t` (par symbole, sur ses lignes).
- **Montants** : cash, frais, dividendes arrondis au centime (`round(x, 2)`) à chaque mutation ; prix d'exécution
  arrondis à 4 décimales.

## Exigences

### Données de marché
- **R1** Le système DOIT fournir un type immuable `MarketData` (`tradinghelper/data/market.py`, module pur) exposant,
  par symbole, les barres §2 (dates `datetime.date`, `open`, `high`, `low`, `close`, `adj_close`, `volume`), le symbole
  du benchmark, les symboles de l'univers et `last_date` (plus grande date présente). `MarketData.view(until, since=None)`
  DOIT renvoyer une vue en lecture seule limitée aux barres de date `<= until` (et `>= since` si fourni), créée sans
  copier les tableaux (coût indépendant de la longueur de l'historique).
- **R2** `storage.load_market_data(root, universe, *, calendar, last_session, extra_symbols=()) -> MarketData`
  (`last_session` = `S`, pour la règle `after_last_session`) DOIT charger les fichiers de prix de
  l'univers, du benchmark et des `extra_symbols` (symboles détenus mais retirés de l'univers, F07) et leur appliquer les
  règles **bloquantes** de F02 (`data/quality.py`). SI un fichier viole une règle bloquante, ALORS le chargement DOIT
  lever `MarketDataError` listant chaque fichier et règle, sans renvoyer de données partielles. Un fichier absent pour
  un symbole de l'univers ou un `extra_symbol` DOIT être listé dans `MarketData.missing` sans erreur ; un benchmark
  absent DOIT lever `MarketDataError`.

### Stratégie, contexte et poids cibles
- **R3** Le protocole `Strategy` DOIT être : `id: str` ; `seed: int | None` ; `fit(history: MarketDataView, until: date)
  -> None` ; `decide(ctx: DecisionContext) -> TargetWeights | None`. Le moteur et le walk-forward DOIVENT toujours passer
  à `fit` une vue limitée à `until` (jamais l'objet `MarketData` complet).
- **R4** `DecisionContext` DOIT exposer uniquement : `date` (la séance `t`), `data` (vue `<= t`), `cash`, `positions`
  (`symbol → qty`), `weights` (poids courants `w_s(t)`) et `equity` (`E_t`). Il NE DOIT exposer ni labels (F03 R7), ni
  référence à des données non tronquées. Toute lecture via `ctx` d'une barre de date `> ctx.date` (accès par date ou
  par index hors de la vue) DOIT lever `LookAheadError`.
- **R5** `TargetWeights` DOIT être un objet immuable `weights: Mapping[str, float]`, `reasons: Mapping[str, str]`
  (facultatif). Un symbole absent de `weights` a une cible 0. SI un poids est non fini ou `< 0`, si
  `Σ weights > 1 + 1e-9`, ou si un symbole n'est pas négociable, ALORS le moteur DOIT lever `InvalidTargetWeights`.
  QUAND `decide` renvoie `None`, le moteur NE DOIT générer aucun ordre pour cette séance (positions conservées, sans
  rééquilibrage de la dérive).

### Simulation
- **R6** `engine.run(strategy, market_data, start, end, config, state=None) -> PortfolioState` DOIT simuler chaque séance
  NYSE `t` de `[start, end]` telle que `t <= market_data.last_date`, dans cet ordre :
  1. créditer les dividendes dont la date ex est `t` (R12) ;
  2. exécuter à l'ouverture de `t` les ordres en attente décidés à la séance précédente (R9) ;
  3. valoriser à la clôture de `t` (R7) et ajouter `(t, E_t, cash_t)` à `equity_curve` ;
  4. construire `DecisionContext(t)`, appeler `strategy.decide`, et transformer le résultat en ordres en attente (R8).

  Un ordre décidé en `t` est donc exécuté à l'ouverture de la séance suivante (P1). À la première séance, `E` vaut
  `initial_capital`. Les ordres décidés à la dernière séance simulée restent dans `pending_orders`. SI `start > end` ou
  si aucune séance n'est simulable, ALORS `run` DOIT lever une erreur explicite.
- **R7** La valorisation DOIT utiliser la clôture de référence `c_s(t)` (dernier cours connu si le symbole n'a pas de
  barre à `t`, valorisation seulement ; aucune donnée n'est comblée ailleurs). Invariant à chaque séance :
  `cash + Σ qty × c_s(t) == E_t` à 1e-6 près, `cash >= 0`, `qty >= 0` entier.
- **R8** À la décision en `t`, le moteur DOIT calculer pour chaque symbole la quantité cible
  `floor(w_cible × E_t / c_s(t))` et l'ordre `cible − qty`, puis :
  - ignorer l'ordre SI `|w_cible − w_s(t)| < min_rebalance`, sauf sortie complète (cible 0, position > 0) ou entrée
    (position 0, cible > 0) ;
  - ignorer un symbole sans clôture de référence à `t` (aucun ordre, aucun frais) ;
  - forcer la cible à 0 pour un symbole détenu non négociable (liquidation) ;
  - lever une erreur explicite pour un symbole détenu absent de `MarketData`.

  Chaque ordre en attente porte `decided_on`, `symbol`, `side`, `qty` et `reason` (`TargetWeights.reasons[symbol]`,
  sinon `"rebalance"`).
- **R9** À l'ouverture de `t`, le moteur DOIT exécuter les ventes puis les achats, au prix
  `round(open × (1 + s), 4)` à l'achat et `round(open × (1 − s), 4)` à la vente, avec `s = slippage_bps / 10 000`. Frais
  de chaque ordre : `round(commission_fixed + commission_pct × qty × prix, 2)`, débités du cash. Une vente est limitée
  à la quantité détenue. SI le coût total des achats (frais inclus) dépasse le cash disponible après les ventes, ALORS
  les quantités d'achat DOIVENT être réduites au prorata (arrondi par défaut), puis diminuées d'une unité par ordre
  alphabétique de symbole jusqu'à respecter `cash >= 0`. Un ordre ramené à 0 n'est ni exécuté ni facturé. SI le symbole
  n'a pas de barre à `t`, ALORS l'ordre DOIT être annulé et journalisé (événement `order_cancelled`), sans report.
  Chaque exécution ajoute un trade §3 (`price` = prix d'exécution, `fees`, `reason`, `realized_pnl` pour une vente).
- **R10** `avg_cost` DOIT être la moyenne pondérée des prix d'exécution des achats (hors frais), inchangée par une vente
  partielle, supprimée avec la position à la sortie complète, divisée par le ratio lors d'un split (R14). Pour une vente :
  `realized_pnl = round((prix − avg_cost) × qty − frais, 2)`.
- **R11** Le moteur NE DOIT jamais produire un cash négatif ni une quantité négative ou fractionnaire.
- **R12** QUAND, pour un symbole détenu à la clôture de la séance précédente, `1 − f_{t−1} / f_t > DIVIDEND_MIN_RATIO`
  (constante `5e-4`, `t−1` = ligne précédente du symbole), le moteur DOIT créditer à `t` (avant l'exécution) le
  dividende `round(qty × D_t, 2)` avec `D_t = close_{t−1} × (1 − f_{t−1} / f_t)`, et le journaliser (événement
  `dividend`, `value` = montant). Un montant arrondi à 0 n'est ni crédité ni journalisé. Les dividendes restent en
  cash (pas de réinvestissement automatique).

### Reprise incrémentale et persistance
- **R13** QUAND `state` est fourni, `run` DOIT reprendre à la séance qui suit `state.as_of` (ou à `state.inception`
  si `as_of` est `null`), après les ajustements de R14, en appliquant R6 (ses `pending_orders` sont exécutés à
  l'étape 2 de cette séance), sans modifier l'objet `state` reçu. `start` DOIT
  alors valoir `None` (sinon erreur). `end == state.as_of` DOIT renvoyer un état égal à `state` ; `end < state.as_of`
  DOIT lever une erreur. `PortfolioState.initial(strategy_id, inception, initial_capital, seed)` DOIT créer l'état d'un
  nouveau portefeuille (F07 R3). La config fournie s'applique aux séances simulées ; elle n'est pas stockée dans l'état.
- **R14** À la reprise, pour chaque position, le moteur DOIT comparer `last_close` (clôture enregistrée à `as_of`) au
  `close` actuel de `MarketData` à `as_of` (barre manquante à `as_of` → `close` de la dernière barre antérieure,
  amendement A8 ; aucune barre jusqu'à `as_of` → erreur explicite). Avec `r = last_close / close_actuel` :
  SI `|r − 1| <= 0,01` (révision), ALORS seule la valorisation change ; SINON (split, historique réécrit par F01 R4),
  `r` DOIT être remplacé par la fraction `p/q` la plus proche avec `q <= 100` si `|r − p/q| / r < 1e-4` (prix stockés
  à 4 décimales, amendement A6), puis la position DOIT devenir `floor(qty × r)` (calculé en entiers `(qty × p) // q`
  quand `r = p/q`), le reliquat être crédité en cash à `round(reste × close_actuel, 2)` sans frais, `avg_cost` être
  divisé par `r`, les quantités des `pending_orders` du symbole être multipliées par `r` (arrondi par défaut ; un ordre
  ramené à 0 disparaît), et un événement `split` (`value` = `r`) être journalisé à la première séance reprise.
  `equity_curve` et `trades` passés ne sont pas réécrits.
- **R15** `PortfolioState` DOIT se convertir sans perte vers et depuis le modèle pydantic `PortfolioFile` du contrat §3
  (`schemas.py`, `th schemas`), complété par F04 de : `seed`, `positions[].last_close`, `trades[].realized_pnl`,
  `pending_orders`, `events` (`type ∈ {dividend, split, order_cancelled, model_switch}` ; `model_switch` est produit par
  F07), et dont `equity_curve` porte le cash de chaque séance (`[date, equity, cash]`, nécessaire à `exposure`, R18).
  Aucun arrondi n'est appliqué à la sérialisation au-delà de ceux des Définitions : `from_file(to_file(s)) == s`.
- **R16** Le moteur NE DOIT contenir aucune stochasticité : deux `run` sur les mêmes entrées (stratégie seedée
  comprise) DOIVENT produire des `PortfolioState` égaux. `seed` est recopié de `strategy.seed` dans l'état (P4).

### Configuration
- **R17** `config/backtest.yaml` et `BacktestConfig` DOIVENT être complétés de `min_rebalance` (défaut `0.02`,
  `0 <= x < 1`) et `risk_free_rate` (taux annuel simple, défaut `0.0`) ; les clés F00 (`initial_capital`,
  `commission_fixed`, `commission_pct`, `slippage_bps`) ont la sémantique de R9.

### Métriques
- **R18** `metrics.compute(equity_curve, trades, benchmark, reference=None, rf=0.0) -> Metrics` (fonction pure,
  `equity_curve` = lignes `(date, E_t, cash_t)` de R15, `benchmark` = série `adj_close` du benchmark, `reference` = courbe d'equity de `buy_hold`, F05) DOIT calculer, avec
  `r_t = E_t / E_{t−1} − 1`, `N` = nombre de rendements, `rf_d = rf / 252` :

  | Métrique | Définition |
  |---|---|
  | `total_return` | `E_last / E_first − 1` |
  | `cagr` | `(E_last / E_first)^(252 / N) − 1` |
  | `volatility` | `std(r, ddof=1) × √252` |
  | `sharpe` | `(mean(r) − rf_d) / std(r, ddof=1) × √252` |
  | `sortino` | `(mean(r) − rf_d) / √mean(min(r − rf_d, 0)²) × √252` (moyenne sur les `N` rendements) |
  | `max_drawdown` | `min_t(E_t / max_{u<=t} E_u − 1)` (≤ 0) |
  | `max_drawdown_duration` | plus longue suite de séances sous le précédent plus haut (jusqu'au retour au plus haut ou à la fin) |
  | `calmar` | `cagr / |max_drawdown|` |
  | `hit_rate` | part des ventes avec `realized_pnl > 0` |
  | `turnover` | `Σ(qty × price) des trades / 2 / mean(E) × 252 / N` |
  | `exposure` | moyenne de `(E_t − cash_t) / E_t` sur les séances |
  | `beta` | `cov(r, b) / var(b)`, `b` = rendements simples du benchmark sur les dates communes |
  | `alpha` | `(mean(r − rf_d) − beta × mean(b − rf_d)) × 252` |
  | `excess_vs_buy_hold` | `cagr − cagr(reference)` sur les mêmes dates |
- **R19** SI une métrique est indéfinie (`N < 2`, écart-type ou variance nulle, aucune vente, `max_drawdown == 0`,
  `reference` absente), ALORS elle DOIT valoir `None` ; `Metrics` ne contient jamais `NaN` ni infini.

### Walk-forward
- **R20** `walk_forward.run(strategy_factory, market_data, start, end, config, train_years, test_months, step_months)
  -> WalkForwardResult` DOIT :
  - exiger `step_months == test_months` (sinon erreur) ;
  - découper `[start, end]` en segments de test consécutifs de `test_months` mois calendaires, le premier commençant à
    la première séance `>= max(start, première date des données + train_years ans)`, le dernier tronqué à `end` ;
  - pour chaque segment débutant en `s_k` : instancier `strategy_factory()`, appeler `fit` avec la vue
    `[s_k − train_years ans, u_k]` et `until = u_k` (dernière séance `< s_k`), puis simuler le segment avec `run` en
    reprenant l'état du segment précédent (R13) ;
  - renvoyer l'état final (une courbe d'equity out-of-sample continue) et la liste des segments
    (`train_start`, `train_end`, `test_start`, `test_end`).

### Performance et qualité
- **R21** Un `run` sur 20 tickers + benchmark × 2 520 séances avec une stratégie qui rééquilibre chaque séance DOIT
  durer moins de 2 s sur `ubuntu-latest` (P6 : 100 random traders hebdomadaires, F05 R13–R14).
- **R22** La couverture de `src/tradinghelper/backtest/` et `src/tradinghelper/strategies/` DOIT être ≥ 90 %, vérifiée
  en CI (P9, F00).

## Critères d'acceptation
- [x] `load_market_data` : fichier en violation bloquante → `MarketDataError` listant fichier et règle ; fichier absent
  → listé dans `missing` ; benchmark absent → erreur ; `view` ne copie pas les tableaux. (R1, R2)
- [x] **Anti-look-ahead** : une `SpyStrategy` qui lit via `ctx` une barre de date `> ctx.date` (par date et par index)
  lève `LookAheadError` ; une stratégie espionne de `fit` vérifie qu'aucune vue reçue ne dépasse `until`. (R3, R4)
- [x] **Harnais réutilisable** `tests/support/look_ahead.py::assert_no_look_ahead(factory, market_data)` : décisions
  identiques à chaque date `t` échantillonnée avec `market_data` complet et avec `market_data.truncated(t)` (copie
  physiquement tronquée, qui détecte aussi une fuite par le tableau sous-jacent d'une vue) ; prouvé sur une stratégie
  de test et sur une stratégie fautive qui fuit (le harnais doit échouer). F05 et F06 l'appliquent à
  chaque stratégie de `strategies.REGISTRY` (P1). (R3, R4)
- [x] `DecisionContext` n'a aucun attribut donnant accès aux labels ni à un `MarketData` non tronqué (F03 R7). (R4)
- [x] `TargetWeights` invalides (négatif, `NaN`, somme > 1, symbole inconnu) → `InvalidTargetWeights` ; `None` → aucun
  ordre, même après dérive des poids. (R5)
- [x] Exemple construit : un ordre décidé en `t` est exécuté au prix `round(open_{t+1} × (1 ± s), 4)` avec les frais de
  R9 ; décision à la dernière séance → `pending_orders` ; `start > end` → erreur. (R6, R9)
- [x] Test de propriété (hypothesis, poids aléatoires, prix et trous aléatoires) : à chaque séance
  `cash + Σ qty × c_s(t) == E_t` à 1e-6, `cash >= 0`, `qty` entiers `>= 0`. (R7, R9, R11)
- [x] Seuil `min_rebalance` : écart de 1 % ignoré ; sortie complète et entrée d'une petite position exécutées. (R8)
- [x] Achats dépassant le cash → réduction déterministe conforme à R9 ; ordre ramené à 0 non facturé ; symbole sans
  barre à l'ouverture → ordre annulé et événement `order_cancelled`. (R9)
- [x] Symbole détenu sans barre à `t` valorisé à son dernier `close` ; symbole détenu retiré de l'univers liquidé ;
  symbole détenu absent de `MarketData` → erreur. (R7, R8)
- [x] `avg_cost` et `realized_pnl` vérifiés sur une séquence achat, achat, vente partielle, vente totale. (R10)
- [x] Buy & Hold d'un ticker, sans frais ni slippage, fixture sans dividende (`adj_close == close`) :
  décision à la première séance `t0`, `qty = floor(capital / close_{t0})` achetée à `open_{t1}` (`t1` = séance
  suivante, fixture avec `open_{t1} <= close_{t0}`), puis `E_T == capital − qty × open_{t1} + qty × close_T` à 1e-9. (R6, R8, R9)
- [x] Fixture avec un dividende : cash crédité de `round(qty × D, 2)` à la date ex (valeur calculée à la main), événement
  `dividend` ; bruit d'arrondi de `adj_close` (variation de `f` < `5e-4`) → aucun dividende. (R12)
- [x] `run(…, end=T)` puis reprise avec l'état sérialisé en JSON et relu jusqu'à `T+10` == `run(…, end=T+10)` en une
  fois, `PortfolioState` égaux, pour plusieurs points de coupure dont un avec ordres en attente (P2) ; `end == as_of` →
  état inchangé ; `end < as_of` ou `start` fourni avec `state` → erreur ; `state` reçu non modifié. (R13, R15)
- [x] Reprise après un split 4:1 réécrit dans les données : `qty × 4`, `avg_cost / 4`, ordres en attente ajustés,
  événement `split`, equity inchangée à 1e-6 ; split inverse 1:3 avec reliquat crédité ; révision de 0,5 % → pas de
  split. (R14)
- [x] `PortfolioFile` valide son JSON Schema (`schemas/` régénéré) ; `from_file(to_file(s)) == s`. (R15)
- [x] Deux `run` identiques → états égaux ; `seed` de la stratégie présent dans l'état. (R16)
- [x] `BacktestConfig` accepte `min_rebalance` et `risk_free_rate` avec leurs défauts et refuse `min_rebalance = 1`. (R17)
- [x] Chaque métrique de R18 vérifiée sur une fixture de référence calculée à la main, à 1e-9 ; cas dégénérés → `None`,
  jamais `NaN`. (R18, R19)
- [x] Walk-forward sur 8 ans de données synthétiques, `train_years=5`, `test_months=3` : segments contigus sans trou ni
  chevauchement, couvrant la période de test ; `fit` ne reçoit jamais de barre `> until` ni `< train_start` (stratégie
  espionne) ; `step_months ≠ test_months` → erreur ; résultat == runs enchaînés à la main. (R20)
- [x] Test de performance en CI sur données synthétiques (21 symboles × 2 520 séances, rééquilibrage quotidien) : < 2 s. (R21)
- [x] `pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90` en CI. (R22)

## Hors périmètre
- Commande `th backtest` et stockage des résultats de backtest : F05 (R3), qui crée le registre de stratégies.
- Lecture et écriture de `data/portfolios/*.json`, événements `model_switch` (production) et signaux BUY/HOLD/SELL : F07.
- Vente à découvert, quantités fractionnaires, marge, ordres intraday, stop-loss, fiscalité, multi-devises (v2+).
- Réinvestissement automatique des dividendes (une stratégie peut racheter avec le cash).
- Recalcul rétroactif d'un portefeuille fictif après une révision des données : le passé reste tel que simulé (F03).

## Décisions (revue du 2026-12-03)
- **Q1** Base de prix : exécution et valorisation sur `open`/`close` stockés (ajustés des splits), dividendes versés en
  cash à partir du facteur `adj_close / close`. Les prix entièrement ajustés sont écartés : un nouveau dividende
  réécrirait tout le passé et rendrait incohérent un portefeuille persisté.
- **Q2** Splits en reprise incrémentale gérés par le moteur (R14), en comparant le `last_close` enregistré au `close`
  courant ; seuil de 1 % entre révision et split.
- **Q3** Contrat §3 complété par F04 (`seed`, `last_close`, `realized_pnl`, `pending_orders`, `events`). Aucun fichier
  §3 n'existant encore, `schema_version` reste 1. Pas d'arrondi à la persistance ; montants au centime à chaque mutation.
- **Q4** `MarketData` défini par F04 dans `data/market.py` (pur) ; chargement dans `storage` avec les règles bloquantes
  F02 : une violation est une erreur (pas d'exclusion silencieuse), un fichier manquant est signalé.
- **Q5** `decide` renvoie `TargetWeights | None` (`None` = ne rien faire, nécessaire au `buy_hold` de F05) ;
  `TargetWeights` porte des `reasons` facultatives (champ `reason` du §3).
- **Q6** Règles d'ordre : quantités sur `E_t` et la clôture `t` ; ventes avant achats ; réduction au prorata puis
  alphabétique ; `min_rebalance` ne bloque ni entrée ni sortie complète.
- **Q7** Métriques : base 252 séances, hit rate sur les ventes (`realized_pnl > 0`), `excess_vs_buy_hold` contre
  `buy_hold` équipondéré (vision), `risk_free_rate` dans `backtest.yaml`.
- **Q8** Walk-forward : un seul run continu, ré-entraînement en début de segment, fenêtre d'entraînement glissante,
  `step == test` imposé, unités calendaires.
- **Q9** Pas de CLI dans F04 (aucune stratégie avant F05) ; F04 livre une API.
- **Q10** Budget : < 2 s par run (100 runs hebdomadaires ≈ 3 min), mesuré en CI sur données synthétiques.
- **Q11** « Dépend de » corrigé : F01, F02 (F03 dépend de F04, et non l'inverse).

## Amendements (plan, 2026-12-03)
- **A1** `equity_curve` porte le cash de chaque séance (`[date, equity, cash]`) : sans lui, `exposure` (R18) n'est pas
  calculable (dividendes et reliquats de split ne sont pas des trades). R6, R15, R18 et contrat §3.
- **A2** Le harnais anti-look-ahead compare contre `market_data.truncated(t)`, copie physique.
- **A3** Dividende arrondi à 0 : ni crédit ni événement (R12).
- **A4** `load_market_data` reçoit `calendar` et `last_session` (R2) ; `run` et `walk_forward.run` un `calendar`
  optionnel (défaut `NyseCalendar()`).
- **A5** Seuil de couverture étendu à `strategies/` (P9, R22).

## Amendements (implémentation, 2026-12-03)
- **A6** Ratio de split rapproché d'une fraction simple (R14) : avec des prix à 4 décimales, `last_close / close_actuel`
  n'est pas exact (100,07 $ divisé par 3 → 33,3567 $, `r = 2,999997`) et `floor(qty × r)` perdait une action (7 → 20 au
  lieu de 21). `r` est remplacé par la fraction `p/q` la plus proche (`q <= 100`) si l'écart relatif est `< 1e-4` ;
  sinon `r` brut est conservé. Précisions associées : événement `split` daté de la première séance reprise, ordre en
  attente ramené à 0 supprimé.

## Amendements (revue F07, 2026-12-06 — implémentés par les tâches de F07)
- **A7** Observateur de décision : `engine.run(…, *, on_decision=None)` accepte un appelable facultatif
  `on_decision(ctx: DecisionContext, result: TargetWeights | None, orders: tuple[PendingOrder, ...]) -> None`, appelé à
  la fin de l'étape 4 de R6 pour chaque séance simulée, avec les ordres en attente créés à cette séance. Il ne peut
  modifier ni l'état ni la décision ; sans observateur, le comportement et les résultats sont inchangés (R16). Il permet
  à F07 de publier les signaux de la décision du moteur sans rappeler `decide` (P2, F07 R9).

## Amendements (implémentation F07, 2026-12-07)
- **A8** Barre manquante à `as_of` lors de la reprise (R14) : le `close` actuel comparé à `last_close` est celui de la
  dernière barre du symbole `<= as_of`, c'est-à-dire sa clôture de référence `c_s(as_of)` de R7, celle qu'un run d'une
  seule traite a enregistrée dans `last_close`. Seule l'absence de toute barre jusqu'à `as_of` reste une erreur
  explicite. Sans cet amendement, une seule barre manquante (avertissement F02, non bloquant) sur un symbole détenu à
  `D` mettait la stratégie en échec à chaque reprise suivante de `th paper` (F07 R13), et la reprise incrémentale
  divergeait d'un run d'une seule traite (F07 R15). Un split reste détecté : la réécriture de l'historique (F01 R4)
  modifie aussi la barre antérieure. Constaté par F07 T18.

## Questions ouvertes
- Aucune.
