# F06 — Modèles d'IA : entraînement, évaluation, registre

- **Statut** : ✔️ Done
- **Milestone** : M3
- **Dépend de** : F03 (features, labels, `FEATURE_SET_VERSION`), F04 (moteur, walk-forward, métriques, harnais
  anti-look-ahead), F05 (registre de stratégies, `train_years`, `baselines.json`, `random_percentile`)
- **Contrats** : `03-data-contracts.md` §5 (model card, registre, courbe OOS : complétés par F06) ; §8 (lecture) ;
  `config/strategies.yaml` (entrée `ml_classifier`)
- **Principes clés** : P1, P3, P4, P6

## Objectif
Entraîner chaque semaine des modèles prédictifs, les évaluer honnêtement en walk-forward (mêmes frais, même période que
les baselines), et ne promouvoir que ceux qui battent le champion en place, le hasard et Buy & Hold (P3).

## User stories
- En tant qu'owner, je veux qu'un modèle ne soit utilisé en paper trading que s'il a battu les baselines sur la période
  out-of-sample, afin de ne pas m'illusionner (P3).
- En tant que paper trading (F07), je veux charger le champion d'une famille et savoir quand il change (`model_switch`).
- En tant qu'export (F08) et dashboard (F09), je veux des model cards complètes (métriques OOS financières et ML,
  calibration) et un registre lisible.
- En tant que développeur, je veux ajouter une famille de modèles sans toucher au moteur.

## Définitions
- **`S`** : dernière séance présente dans les données (`MarketData.last_date`) au moment de l'entraînement.
- **Famille** : recette d'apprentissage nommée (`lgbm_dir5` en v1) = classe implémentant le protocole `ModelFamily`
  (R14) + paramètres de l'entrée de config.
- **Recette** : famille, `params` de l'entrée de config (hors `active`), `FEATURE_SET_VERSION`, `BacktestConfig`
  (frais, `train_years`…). **`recipe_hash`** = `"sha256:"` + SHA-256 du JSON canonique (clés triées, séparateurs
  `,` `:`) de la recette. Le code (`git_sha`) n'en fait pas partie.
- **Fenêtre d'entraînement** d'un `fit(history, until)` : les séances de `[history.since, until]` (vue fournie par le
  walk-forward, F04 R20) ; pour le modèle final, `history = view(S, since = première séance >= S⁺ − train_years ans)`
  où `S⁺` est la séance NYSE suivant `S` (même règle que les segments F04 R20).
- **Lignes d'entraînement** : paires `(t, s)` de la fenêtre ayant une ligne de features (F03 R4) **et** un label défini
  (`features.labels.direction(history, until, h, threshold)`, F03 R6, donc nul sur les `h+1` dernières séances).
- **Cache de features** : `features.builder.build(market_data, until=market_data.last_date)` calculé **une fois** sur
  l'historique complet chargé, puis lu par date. Il exploite la garantie F03 : les lignes `<= t` ne dépendent pas des
  données postérieures à `t`. Les récurrences (EMA, RSI, ATR) partent donc du début des données, et non de `since`.
- **`p`** : probabilité prédite `P(dir_h = 1)` pour `(t, s)`.

## Famille v1 : `lgbm_dir5`
- Classifieur binaire LightGBM sur `FEATURE_COLUMNS` (F03), label `dir_5` (`h = 5`, `threshold = 0.0`).
- Modèle **poolé** : un seul modèle pour tous les tickers ; `symbol` n'est pas une feature en v1. Un ticker ajouté à
  l'univers est prédit dès qu'il a une ligne de features ; un ticker retiré est liquidé par le moteur (F04 R8).
- Hyperparamètres fixes en v1 (pas de tuning, R3) ; déterminisme imposé : `deterministic = true`, `force_col_wise = true`,
  `num_threads` fixé dans la config, `seed` = `params.seed`.

### Politique de décision (`ml_classifier`, R12)
À la séance `t`, pour chaque candidat `s` (univers chargé, benchmark exclu) :
- **statut** : BUY si `p > buy_threshold` (défaut 0,55), SELL si `p < sell_threshold` (défaut 0,45), HOLD sinon ; un
  candidat sans ligne de features à `t` (en retard, en warm-up) est **HOLD** ;
- **HOLD conserve son poids courant** `w_s(t)` (F04) ; **SELL** → cible 0 ;
- **BUY** : budget `B = 1 − Σ_{s HOLD} w_s(t)` ; cible `w_s = min(max_weight, B × (p_s − 0.5) / Σ_{BUY} (p_u − 0.5))`
  (défaut `max_weight = 0.15`). L'excédent dû au plafond reste en **cash** (pas de redistribution). Σ cibles ≤ 1 par
  construction ;
- `decide` renvoie **`None`** si aucun candidat n'est BUY et qu'aucun SELL ne porte sur une position détenue ;
- `reasons[s] = "signal p=0.6712"` (4 décimales) ; **confiance** du signal (F07, P8) = `max(p, 1 − p)`.

## Exigences

### Entraînement
- **R1** `th train [--family F]` DOIT, pour la famille `F` ou, sans option, pour chaque entrée active de type
  `ml_classifier` de `config/strategies.yaml` (F10) :
  1. charger les données (`storage.load_market_data`, règles bloquantes F02) et construire le cache de features ;
  2. lancer `walk_forward.run` (F04 R20) sur `[start, S]`, `start` = période de référence F05 (première séance
     `>=` première date des données + `train_years` ans), avec `train_years` lu dans `config/backtest.yaml` (F05 R4),
     `test_months = step_months = params.test_months` (défaut 3), et la `BacktestConfig` de `backtest.yaml` (frais
     inclus) ;
  3. calculer les métriques OOS (R4) ;
  4. entraîner le **modèle final** sur la fenêtre d'entraînement de `S` (Définitions), selon R3 ;
  5. écrire le dossier `models/registry/{model_id}/` (R6) et ajouter le modèle au registre en statut `candidate` (R9).
- **R2** `fit` DOIT tirer ses features du cache, limitées aux lignes d'entraînement (dates `[history.since, until]`), et
  ses labels de la vue `history` reçue ; il NE DOIT lire aucune ligne du cache de date `> until`. Le cache est partagé
  entre les segments d'un même walk-forward (calculé une seule fois par commande).
- **R3** La validation interne DOIT être **temporelle** (aucun `KFold` mélangé, aucun tuning d'hyperparamètres en v1) :
  - ensemble de validation = lignes d'entraînement de date `>= v0 = until − val_months mois` (défaut `val_months = 6`) ;
  - ensemble d'apprentissage = lignes `(t, s)` dont la ligne `t+1+h` du symbole a une date `< v0` (**purge** : aucun
    label d'apprentissage ne lit un prix de la période de validation, soit un embargo de `h + 1` lignes) ;
  - early stopping sur la log-loss de validation (`early_stopping_rounds`, défaut 50 ; `num_boost_round` maximal,
    défaut 1 000) donne `n_iter` ; le modèle est ensuite **réentraîné sur toutes les lignes d'entraînement** avec
    `n_iter` itérations. Même procédure pour chaque segment du walk-forward et pour le modèle final.

  SI l'ensemble d'apprentissage ou de validation est vide ou ne contient qu'une classe, ALORS `fit` DOIT lever
  `TrainingError` (code 1, segment et motif nommés).

### Évaluation
- **R4** Les métriques OOS DOIVENT comprendre :
  - **financières** : `metrics.compute` (F04 R18) sur l'état final du walk-forward, `benchmark` = `adj_close` du
    benchmark, `reference` = courbe de `buy_hold` simulée par le moteur sur la même période et la même config,
    `rf` = `risk_free_rate`. `random_percentile` = `ranking.random_percentile(sharpe, baselines.random.metrics.sharpe)`
    (F05 R17) est calculé par `th promote` (R7) et enregistré dans `registry.json` (`promotion`), la card étant écrite
    avant `th backtest random` dans le weekly (F10) ;
  - **ML**, sur les prédictions OOS = prédictions du modèle de chaque segment sur les lignes `(t, s)` de ses séances de
    test dont le label (`direction(market_data, until=S)`) est défini : `auc` (`null` si une seule classe), `log_loss`,
    `accuracy` (part des `1[p > 0.5] == label`), `n_predictions`, `positive_rate` ;
  - **calibration** : 10 déciles à effectifs égaux de `p` (rangs, ex aequo départagés par `(date, symbol)`), chacun
    `{ p_mean, observed, n }` (`observed` = moyenne du label).

  Le nom `hit_rate` reste réservé à la métrique F04 (part des ventes gagnantes).

### Promotion et registre
- **R5** `th promote [--family F]` DOIT, pour chaque famille concernée, comparer **le candidat le plus récent** au
  champion. Il est **promu** SI et seulement si les trois conditions sont vraies :
  1. **bat le champion** sur la **période commune** = intersection des `oos_period` des deux model cards (en pratique
     `[début OOS, fin OOS du champion]`) : les Sharpe du candidat et du champion sont recalculés (`metrics.compute`) sur
     leurs `oos_equity.json` restreints à cette période ; candidat `>` champion strictement si les `recipe_hash`
     diffèrent, `>= champion − 1e-9` s'ils sont égaux (**rafraîchissement** : même recette sur des données plus
     récentes, P3 s'appliquant alors via 2 et 3). Sans champion, la condition est vraie ; période commune de moins de
     2 séances → condition fausse ;
  2. `random_percentile(sharpe) >= 0.75` (période complète du candidat, R7) ;
  3. `excess_vs_buy_hold > 0`.

  Un Sharpe `None` (candidat ou champion) rend la condition 1 ou 2 fausse.
- **R6** Un dossier de modèle DOIT contenir `model.txt` (LightGBM), `model_card.json` (contrat §5) et
  `oos_equity.json` (courbe OOS `[date, equity, cash]`, contrat §5), écrits dans un dossier temporaire puis renommés
  atomiquement. `model_id = {family}_{S:%Y%m%d}_{h6}` où `h6` = 6 premiers caractères hexadécimaux du SHA-256 de
  `data_hash + recipe_hash + git_sha`. SI le dossier existe déjà avec un `model.txt` identique, ALORS `th train` NE DOIT
  rien réécrire (idempotence) ; avec un contenu différent, ALORS code 1. Une `model_card.json` est **immuable** : le
  statut vit uniquement dans `registry.json`.
- **R7** Avant de calculer `random_percentile`, `th promote` DOIT vérifier que `data/backtests/baselines.json` existe et
  que sa `period`, son `data_hash` et sa `config` sont égaux à ceux de la model card du candidat (ADR 0003) ; SINON
  code 1, sans modifier le registre.
- **R8** Transitions de statut, appliquées par `th promote` dans `registry.json` (écriture atomique) :
  - candidat promu → `champion` ; ancien champion → `retired` ; un événement est ajouté à `history`
    (`{ session, family, from_model_id, to_model_id }`, consommé par F07 R6 pour `model_switch`) ;
  - candidat non promu → reste `candidate` ;
  - dans tous les cas, le résultat de l'évaluation est enregistré dans l'entrée du candidat (`promotion` : période
    commune, Sharpe des deux modèles, `random_percentile`, rafraîchissement, conditions non remplies ; contrat §5) ;
  - tout `candidate` dont la séance `S` est antérieure de plus de 28 jours calendaires à la `S` du candidat évalué →
    `retired` ;
  - au plus un `champion` par famille. Relancer `th promote` sans nouveau candidat NE DOIT rien changer (idempotence).
- **R9** `th train` DOIT ajouter le modèle à `registry.json` (statut `candidate`) dans la même opération que l'écriture
  du dossier ; un échec avant la fin NE DOIT laisser ni dossier partiel ni registre modifié.
- **R10** `model.txt` DOIT peser moins de 2 Mo ; SINON `th train` sort en code 1 sans rien écrire. `th promote` DOIT
  ensuite supprimer les dossiers d'une famille au-delà des 5 plus récents (par `S` puis `model_id`), le **champion
  étant toujours conservé** ; les entrées supprimées restent dans `registry.json` avec `status: retired` et
  `deleted: true`.

### Stratégie `ml_classifier`
- **R11** Le type `ml_classifier` DOIT être ajouté à `strategies.REGISTRY` (F05 R1), avec des `params` validés par un
  modèle pydantic strict (`StrategyConfigError`, code 2) : `family` (obligatoire ; l'`id` de l'entrée DOIT être égal à
  `family`, ce qui garde un `strategy_id` stable à travers les changements de champion, F07 R6), `seed` (entier `>= 0`),
  `h`, `threshold`, `buy_threshold`, `sell_threshold` (`0 < sell <= 0.5 <= buy < 1`), `max_weight` (`]0, 1]`),
  `test_months`, `val_months`, `hyperparams` (validés par la famille). `strategy.seed = params.seed` (P4).
- **R12** `ml_classifier` DOIT appliquer la politique de décision ci-dessus. Elle a deux modes :
  - **walk-forward** : instance non entraînée ; `fit` entraîne (R2, R3) ;
  - **production** (F07) : la fabrique charge le champion de la famille ; `fit` n'est pas appelé. Sans champion,
    `decide` renvoie `None`. SI la model card du champion a un `feature_set_version` ou une liste `features` différente
    de `FEATURE_SET_VERSION` / `FEATURE_COLUMNS` courants, ou si `model.txt` est illisible, ALORS la construction DOIT
    lever `ModelLoadError` (code 1).

  Dans les deux modes, `decide(ctx)` lit **uniquement** les lignes du cache de date `ctx.date`. La fabrique reçoit les
  données de marché pour construire le cache (signature et mécanisme : ADR 0004, à rédiger au plan).
- **R13** Pour chaque signal, `ml_classifier` DOIT fournir les 5 contributions de plus grande valeur absolue
  (`pred_contrib=True`, terme de biais exclu, en log-odds), triées par valeur absolue décroissante puis par nom de
  feature, au format `explanation` du contrat §4.

### Extensibilité
- **R14** Une famille DOIT être une classe implémentant le protocole `ModelFamily` (apprentissage avec validation,
  prédiction de `p`, contributions, sérialisation dans un fichier texte, validation de ses `hyperparams`), enregistrée
  dans `models.FAMILIES` (nom → classe). Ajouter une famille de classifieurs binaires (ex. `logreg_dir5`) DOIT se faire
  par une classe et une entrée de config, **sans modifier** `backtest/`, `strategies/ml_classifier.py` ni la CLI.

### Commandes, reproductibilité, performance
- **R15** Codes de sortie de `th train` et `th promote` : `0` succès (**promu ou non**, résumé sur stdout) ; `1` données
  invalides (`MarketDataError`), `TrainingError`, `ModelLoadError`, modèle > 2 Mo, collision de `model_id`, registre ou
  `baselines.json` absent, illisible ou incohérent (R7), aucun candidat ; `2` config ou argument invalide (famille
  inconnue ou inactive, `params` invalides). Ni l'une ni l'autre n'écrit dans `data/portfolios/`, `data/signals/` ni
  `data/runs/`.
- **R16** À données, config, seed, `uv.lock` et plateforme identiques, deux `th train` DOIVENT produire un `model.txt` et
  un `oos_equity.json` identiques octet pour octet, et des model cards identiques hors `created_at` et `git_sha` (P4).
  `data_hash` suit la définition du contrat §8 ; `git_sha` la règle de F08 R11 (`TH_GIT_SHA`…). Le `seed` entier passé à
  LightGBM est une exception documentée à la règle « Generator seedé reçu en paramètre » (CLAUDE.md), comme F05 Q6 ;
  aucun module de F06 n'importe `numpy.random`.
- **R17** L'entraînement hebdomadaire (`th train` de la famille v1 + `th promote`, 20 tickers + benchmark, ≈ 17 ans)
  DOIT tenir en moins de 60 min sur `ubuntu-latest` (P6 : < 2 h pour tout le weekly, F10). Budgets unitaires vérifiés
  en CI : `engine.run` de `ml_classifier` (modèle chargé, cache construit) sur 21 symboles × 2 520 séances < 5 s ;
  `fit` d'un segment (20 tickers × 5 ans) < 30 s.
- **R18** `ml_classifier` DOIT passer `tests/support/look_ahead.py::assert_no_look_ahead` (P1) dans les deux modes, avec
  une entrée dans `tests/strategies/test_baselines_look_ahead.py` (CLAUDE.md) ; le harnais construit le cache à partir
  de `market_data.truncated(t)`, ce qui détecte toute lecture de ligne `> ctx.date`.

## Critères d'acceptation
- [x] **Le pipeline sait apprendre** : via le point d'injection des labels de `models.train`, avec le label
  `y = 1[ret_5 > 0]` de la même ligne (fonction déterministe d'une feature passée), AUC OOS > 0,95. (R1, R3, R4)
- [x] **Le pipeline ne s'illusionne pas** : marche aléatoire géométrique seedée (fixture figée : 5 tickers + benchmark ×
  12 ans, seed 7), `≥ 10 000` prédictions OOS : AUC ∈ [0,45 ; 0,55] ; sur cette fixture figée, le candidat n'est pas promu
  et le résumé indique la ou les conditions de R5 non remplies. (R4, R5)
- [x] **Purge** : une famille espionne vérifie, pour chaque `fit`, que toute ligne d'apprentissage a sa ligne `t+1+h`
  avant `v0`, que la validation est postérieure à l'apprentissage, et qu'aucune ligne du cache `> until` n'est lue ;
  ensemble vide ou mono-classe → `TrainingError`, code 1. (R2, R3)
- [x] **Warm-up** : le cache construit sur l'historique complet donne pour une ligne d'entraînement de début de fenêtre
  la même valeur que `build(market_data, until=t)` (aucune perte des 251 premières séances de la fenêtre). (R2)
- [x] `fit` avec le cache de `market_data` complet et avec celui de `market_data.truncated(until)` → `model.txt`
  identiques. (R2, P1)
- [x] Métriques financières égales à `metrics.compute` sur l'état du walk-forward (référence `buy_hold` sur la même
  période) ; `auc`, `log_loss`, `accuracy` et calibration vérifiées sur un cas construit à la main ; une seule classe →
  `auc: null`. (R4)
- [x] Table de cas de `th promote` : champion battu / non battu ; égalité avec recette identique (rafraîchissement, promu)
  et différente (non promu) ; percentile 0,74 / 0,75 ; `excess_vs_buy_hold` 0 / > 0 ; pas de champion ; Sharpe `None` ;
  candidat de plus de 28 jours → `retired` ; ancien champion → `retired` et événement `history` ; relance → aucun
  changement. (R5, R8)
- [x] `baselines.json` absent, ou `period` / `data_hash` / `config` différents → code 1, registre inchangé. (R7)
- [x] Écriture : échec simulé en cours de `th train` → ni dossier partiel ni registre modifié ; relance identique →
  aucun fichier réécrit ; même `model_id` avec contenu différent → code 1. (R6, R9)
- [x] `model.txt` > 2 Mo (hyperparamètres de test) → code 1, rien écrit ; 7 modèles d'une famille → 5 plus récents +
  champion conservés, les autres marqués `deleted`. (R10)
- [x] `config/strategies.yaml` contient l'entrée `lgbm_dir5` ; `id ≠ family`, seuils incohérents, hyperparamètre inconnu
  → `StrategyConfigError`, code 2. (R11, R15)
- [x] Politique de décision sur un cas construit : statuts BUY/SELL/HOLD, HOLD conservé, budget `B`, plafond
  `max_weight` avec excédent en cash, `None` quand rien ne change, ticker sans features → HOLD. (R12)
- [x] Mode production : champion chargé et utilisé ; pas de champion → `None` ; `feature_set_version` différent ou
  `model.txt` corrompu → `ModelLoadError`, code 1. (R12)
- [x] `explanation` : 5 contributions, biais exclu, ordre spécifié, noms dans `FEATURE_COLUMNS`. (R13)
- [x] Une famille factice de test (classe + entrée de config) passe `th train` et `th promote` sans modification de
  `backtest/`, de `ml_classifier.py` ni de la CLI. (R14)
- [x] Deux `th train` (même seed, mêmes données, horloge et `git_sha` figés) → `model.txt`, `oos_equity.json` et
  `model_card.json` identiques (SHA-256). (R16)
- [x] `ModelCard`, `Registry` et `OosEquityFile` valident leur JSON Schema (`th schemas` régénéré, `schema_version`) ;
  la card contient `git_sha`, `data_hash`, `recipe_hash`, `feature_set_version`, la calibration. (R6, contrat §5)
- [x] Tests de performance en CI : `engine.run` de `ml_classifier` < 5 s ; `fit` d'un segment < 30 s ; durée réelle du
  job `weekly-train` < 60 min relevée lors de la vérification. (R17)
- [x] `assert_no_look_ahead` passe pour `ml_classifier` en mode walk-forward et en mode production. (R18)
- [x] `pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90` en CI (P9).

## Hors périmètre
- Signaux quotidiens, portefeuilles fictifs et production des événements `model_switch` : F07 (lit `registry.json`).
- Planification hebdomadaire et commit de `models/registry/**` : F10 (weekly-train).
- Format de `models.json` et affichage : F08, F09 (lisent le contrat §5).
- Tuning d'hyperparamètres, `symbol` comme feature, régression, vente à découvert : v2+.
- Réévaluation d'un ancien champion avec le code courant (la comparaison utilise sa courbe OOS stockée, R5).

## Décisions (revue du 2026-12-05)
- **Q1** Comparaison au champion sur la période commune, à partir de sa courbe OOS stockée (`oos_equity.json`) plutôt
  qu'en rejouant sa recette (coût × 2, code ancien non reproductible). Une recette identique donne un Sharpe égal sur la
  période commune : l'égalité vaut rafraîchissement (le modèle est réentraîné sur les données récentes) ; une nouvelle
  recette doit battre strictement le champion (P3).
- **Q2** Coût des features : cache construit une fois par commande sur l'historique complet, lu par date ; légitimé par
  la garantie F03 et contrôlé par le harnais `truncated(t)` (R12, R18). ADR 0004 à rédiger au plan.
- **Q3** Warm-up : features tirées du cache (historique complet), lignes d'entraînement limitées à la vue reçue ;
  **aucun amendement de F04** (`fit` reçoit toujours la vue `[train_start, until]`).
- **Q4** `train_years` lu dans `backtest.yaml` (F05 R4) ; `th promote` vérifie période, `data_hash` et `config` de
  `baselines.json` (R7).
- **Q5** Contrat §5 complété : `schema_version`, `recipe_hash`, `feature_set_version`, `params`, `n_iter`, segments,
  métriques financières et ML séparées, calibration ; statut retiré de la card.
- **Q6** HOLD conserve le poids courant ; BUY se partage le budget restant au prorata de `p − 0.5`, plafonné, excédent
  en cash ; confiance = `max(p, 1 − p)`.
- **Q7** Modèle final entraîné sur la même fenêtre glissante que les segments (`train_years`), et non sur tout
  l'historique : le modèle déployé est celui de la recette évaluée.
- **Q8** `registry.json` (contrat §5) seule source du statut ; model card immuable ; `history` des changements de
  champion pour F07.
- **Q9** `model_id = {family}_{S}_{h6}` (hash de données, recette et code) ; relance identique sans effet.
- **Q10** Pas de tuning en v1 : early stopping temporel avec purge de `h + 1` lignes.
- **Q11** Pas de scikit-learn : AUC, log-loss, accuracy et calibration en numpy dans `models/evaluate.py` (fonctions
  pures). Seule nouvelle dépendance : `lightgbm` (à justifier dans `plan.md`).
- **Q12** CLI : `th train [--family F]` (toutes les familles actives par défaut, F10), `th promote [--family F]` ;
  « non promu » = code 0 pour ne pas faire échouer le weekly.

## Amendements (revue F07, 2026-12-06 — implémentés par les tâches de F07)
- **A1** Protocole facultatif `strategies.base.SignalAnnotator` : attribut `model_id: str | None` (modèle chargé en
  mode production, `None` sans champion ou en mode walk-forward) et `annotate(ctx) -> Mapping[str, SignalAnnotation]`
  (`confidence = max(p, 1 − p)`, `explanation` de R13, `horizon_days = h`) pour chaque candidat ayant une ligne de
  features à `ctx.date`. `ml_classifier` l'implémente à partir de `predictions(ctx, explain=True)` ; `annotate` ne lit
  que les lignes du cache de `ctx.date` et ne modifie pas la décision. Utilisé par F07 R9 à la seule séance `D`.

## Questions ouvertes
- Aucune.

## Backlog (v2+)
`logreg_dir5` (baseline linéaire), régression de rendement, modèles séquentiels (LSTM/TCN), RL (PPO via stable-baselines3),
features de sentiment news, méta-modèle d'ensemble, tuning temporel des hyperparamètres.
