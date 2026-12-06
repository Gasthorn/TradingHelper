# F07 — Signaux quotidiens & portefeuilles fictifs

- **Statut** : 🚧 In progress (2026-12-06)
- **Milestone** : M3
- **Dépend de** : F01 (`S`, calendrier, rapport de run), F02 (règles bloquantes), F03 (cache de features), F04 (moteur,
  reprise incrémentale, `PortfolioState`), F05 (registre de stratégies, baselines), F06 (`ml_classifier` en mode
  production, `registry.json`)
- **Contrats** : `03-data-contracts.md` §3 (portefeuille : écriture, sérialisation canonique), §4 (signaux : complété),
  §5 (lecture de `registry.json`), §6 (section `paper` du rapport de run), §7 (marqueurs : confiance facultative) ;
  `config/strategies.yaml` (clé `inception`)
- **Principes clés** : P1 (exécution à l'ouverture suivante), P2 (un seul moteur, une seule décision), P4
  (déterminisme), P5 (écritures atomiques, diffs lisibles), P7 (une stratégie en échec n'empêche pas les autres), P8
  (confiance et modèle de chaque signal)

## Objectif
Chaque soir de bourse, une commande unique fait avancer le portefeuille fictif de chaque stratégie active jusqu'à la
dernière séance des données, avec le moteur F04, et publie les signaux BUY / HOLD / SELL issus de la décision que le
moteur vient de prendre à cette séance. Les portefeuilles mesurent la performance *live*, distincte du backtest.

## User stories
- En tant qu'owner, je veux voir chaque soir ce que chaque stratégie ferait demain à l'ouverture, avec sa confiance et
  le modèle qui l'a produite (P8).
- En tant qu'owner, je veux des portefeuilles fictifs qui avancent d'une séance par jour, identiques à ce qu'un backtest
  F04 donnerait depuis leur date de création (P2), et qui ne sont jamais réécrits a posteriori.
- En tant qu'export (F08) et dashboard (F09), je veux des fichiers de signaux et de portefeuilles validés par schéma,
  le changement de champion d'une famille ML visible (`model_switch`) et l'état de chaque étape dans le rapport de run.
- En tant que workflow quotidien (F10), je veux une commande idempotente dont le code de sortie dit si quelque chose a
  échoué, sans qu'un modèle cassé bloque les baselines.

## Définitions
- **`S`** : dernière séance clôturée (F01, `calendar.last_closed_session`) ; nomme le rapport de run (§6).
- **Date de signal `D`** : `MarketData.last_date` des données chargées (plus grande date présente, univers + benchmark +
  symboles détenus). En régime normal `D = S` ; si l'ingestion du jour a entièrement échoué, `D < S` et la commande ne
  fait rien de nouveau (R4, R5).
- **Stratégies suivies** : entrées `active: true` de `config/strategies.yaml`.
- **Portefeuille démarré** : fichier `data/portfolios/{id}.json` dont `as_of` n'est pas `null`.
- **Symboles détenus d'un portefeuille** : symboles de ses `positions` et de ses `pending_orders`.
- **Symboles de signal** d'une stratégie à `D` : symboles de l'univers (`MarketData.universe`) ∪ symboles détenus du
  portefeuille après la séance `D` ∪ symboles des ordres décidés à `D` (ex. benchmark pour `buy_hold_spy`, symbole
  retiré de l'univers en liquidation).
- **Dernier modèle utilisé** d'un portefeuille ML : `to_model_id` du dernier événement `model_switch` de `events`,
  `null` s'il n'y en a pas.
- **Champion courant** : `families.{family}.champion` de `models/registry/registry.json` au moment de la commande.

## Exigences

### Commande
- **R1** `th paper` DOIT, dans cet ordre :
  1. charger `config/` (univers, `backtest.yaml`, `strategies.yaml`) et construire chaque stratégie suivie
     (`strategies.build(entry, BuildContext)`, ADR 0004 : cache de features unique, racine du registre en mode
     production) ;
  2. lire les portefeuilles existants des stratégies suivies, puis charger les données avec
     `storage.load_market_data(…, extra_symbols=…)`, `extra_symbols` = symboles détenus de ces portefeuilles absents de
     l'univers et du benchmark (F04 R2) ;
  3. avancer chaque portefeuille (R3–R8) en collectant la décision du moteur à `D` (R9) ;
  4. écrire le fichier de signaux de `D` et `latest.json` (R10–R12), puis les portefeuilles modifiés (R7), puis sa
     section du rapport de run (R14).

  L'écriture des signaux précède celle des portefeuilles : après un arrêt entre les deux, une relance refait la séance
  `D` et retrouve les mêmes signaux. Aucune autre commande n'appelle `decide` pour produire des signaux (P2).
  `th paper` ne prend pas d'argument en v1.
- **R2** Codes de sortie :
  - **2** : configuration invalide (`StrategyConfigError`, `inception` invalide, R3) → rien n'est écrit ;
  - **1** : données invalides (`MarketDataError`) → rien n'est écrit hors du rapport de run ; OU au moins une stratégie
    en échec (R13) → les autres stratégies sont écrites normalement ;
  - **0** sinon, y compris quand rien n'a changé (jour férié, relance).

  Chaque échec est décrit sur stderr (stratégie et motif).

### Portefeuilles
- **R3** QUAND une stratégie suivie n'a pas de fichier portefeuille, le système DOIT le créer avec
  `PortfolioState.initial(strategy_id, inception, initial_capital, seed)` (F04 R13) :
  - `inception` = clé facultative `inception` (date) de l'entrée de `config/strategies.yaml` (champ de premier niveau de
    `StrategyEntry`, à côté de `active`, valable pour tous les types), par défaut `D` ;
  - SI `inception` n'est pas une séance NYSE ou est antérieure à `D`, ALORS code 2 (**pas de backfill rétroactif** : un
    portefeuille fictif ne simule jamais une séance antérieure à sa création) ;
  - `initial_capital` = celui de `backtest.yaml` à la création ; `seed` = `strategy.seed` (P4).

  Une fois le fichier créé, il fait foi : une modification ultérieure de `inception` ou de `initial_capital` dans la
  config est sans effet sur lui (la validation de `inception` ne s'applique qu'à la création). Avec `inception = D`, la
  séance `D` est simulée dans la même exécution (valorisation au capital initial, première décision à la clôture de `D`,
  première exécution à l'ouverture suivante). Avec `inception > D`, le fichier est créé avec `as_of: null` et rien n'est
  simulé ni publié avant `inception`.
- **R4** Pour chaque portefeuille existant, le système DOIT appeler `engine.run(strategy, market_data, None, D, config,
  state)` (F04 R13–R14, `config` = `backtest.yaml` courant) : la reprise exécute les `pending_orders` à l'ouverture de
  la séance qui suit `as_of`, applique les splits et dividendes, et simule chaque séance NYSE jusqu'à `D`. QUAND `as_of
  == D` ou que `inception > D`, le portefeuille est inchangé. SI `D < as_of` (données revenues en arrière), ALORS la
  stratégie est en échec (R13).
- **R5** Les séances déjà simulées NE DOIVENT jamais être réécrites (`equity_curve`, `trades`, `events` passés), même si
  les données ou la config changent ensuite (F03, F04 R13–R14). Après une interruption (cron manqué, stratégie
  désactivée puis réactivée), la reprise simule toutes les séances manquantes jusqu'à `D` avec les données, la config et
  le champion courants ; c'est la seule forme de rattrapage admise, et elle ne crée pas de signaux pour les séances
  manquées.
- **R6** Pour une stratégie `ml_classifier`, QUAND le champion courant diffère du dernier modèle utilisé et qu'au moins
  une séance est simulée dans l'exécution, le système DOIT ajouter un événement `model_switch` (`symbol: null`,
  `value: null`, `from_model_id` = dernier modèle utilisé, `null` pour le premier champion ; `to_model_id` = champion
  courant), daté de la **première séance simulée** dans l'exécution et placé avant les autres événements de cette date.
  Le `strategy_id` ne change pas. Plusieurs promotions successives entre deux exécutions donnent **un seul** événement
  (les champions intermédiaires n'ont décidé d'aucune séance). Le champion courant décide pour toutes les séances
  simulées dans l'exécution. Sans champion, `decide` renvoie `None` (F06 R12) et aucun événement n'est produit ; SI le
  champion courant est absent alors que le dernier modèle utilisé ne l'est pas, ALORS la stratégie est en échec (R13).
- **R7** Un portefeuille DOIT être écrit atomiquement (`storage.atomic_write_json` ou équivalent) dans la sérialisation
  canonique du contrat §3, et seulement s'il a changé (état différent ou fichier absent) : deux exécutions pour le même
  `D` laissent le fichier identique octet pour octet.
- **R8** Une stratégie inactive (`active: false`) ou retirée de la config NE DOIT pas être avancée : son fichier reste
  tel quel et elle ne publie aucun signal. Repartir de zéro suppose de supprimer le fichier (commit humain).

### Signaux
- **R9** **Une seule décision (P2).** Les signaux d'une stratégie DOIVENT être dérivés de la décision prise par le
  moteur à la séance `D` pendant R4, recueillie par l'observateur `on_decision` de `engine.run` (amendement F04 A7) :
  `DecisionContext` de `D`, résultat de `decide` (`TargetWeights | None`) et ordres en attente créés à `D`. Pour une
  stratégie qui implémente le protocole facultatif `SignalAnnotator` (amendement F06 A1 : `ml_classifier`), la
  confiance, l'explication et le `model_id` DOIVENT provenir de son `annotate(ctx)` appelé une fois avec le contexte de
  `D` ; `annotate` ne lit que les lignes du cache de `ctx.date` et ne change aucune décision. Une stratégie dont la
  séance `D` n'est pas simulée dans l'exécution (déjà à jour, non démarrée, en échec) ne produit pas de nouveau signal.
- **R10** Pour chaque symbole de signal, l'entrée DOIT valoir :
  - `action` : `BUY` (resp. `SELL`) SI un ordre en attente d'achat (resp. de vente) sur ce symbole a été décidé à `D`
    (donc après `min_rebalance` et l'arrondi à l'unité de F04 R8) ; `HOLD` sinon (y compris symbole sans barre à `D`,
    candidat ML sans ligne de features, ou `decide` à `None`) ;
  - `target_weight` : `TargetWeights.weights[symbole]` (0 si absent) quand `decide` a renvoyé des poids, cible forcée
    à 0 pour un symbole liquidé (F04 R8), sinon le poids courant `w_s(D)` de `ctx.weights` ; borné à `[0, 1]` ;
  - `confidence` : `annotate` (`ml_classifier` : `max(p, 1 − p)`, F06) quand le symbole a une prédiction, `null` sinon
    (baselines, symbole sans ligne de features) ;
  - `explanation` : les 5 contributions de F06 R13 quand le symbole a une prédiction, `null` sinon ;
  - `horizon_days` : `params.h` pour `ml_classifier`, `null` pour une baseline ;
  - `model_id` : modèle qui a décidé à `D` pour `ml_classifier` (`null` sans champion), `null` pour une baseline.
- **R11** Le fichier `data/signals/{D}.json` (contrat §4) DOIT contenir les signaux des stratégies dont la séance `D` a
  été simulée dans l'exécution, **fusionnés** avec ceux du fichier existant de `D` pour les autres stratégies (entrées
  remplacées par `strategy_id`), triés par `strategy_id` puis `symbol`, en sérialisation canonique (§4). SI le contenu
  hors `generated_at` est identique au fichier existant, ALORS le fichier NE DOIT PAS être réécrit (idempotence) ; sinon
  il est écrit atomiquement avec `generated_at` = heure UTC de l'exécution.
- **R12** `data/signals/latest.json` DOIT être une copie octet pour octet du fichier de signaux de la date la plus
  récente de `data/signals/`, réécrit seulement s'il diffère ; il ne revient jamais à une date antérieure.

### Échecs, rapport, reproductibilité
- **R13** **Isolation (P7).** SI la construction d'une stratégie lève `ModelLoadError` (F06 R12), si `engine.run` lève
  (`EngineError`, `InvalidTargetWeights`, symbole détenu absent des données…), ou dans les cas d'échec de R4 et R6,
  ALORS cette stratégie est **en échec** : son portefeuille et ses signaux existants restent inchangés, les autres
  stratégies sont traitées normalement, et la commande sort en code 1 (R2).
- **R14** `th paper` DOIT ajouter une exécution à la section `paper` du rapport de run de la séance `S` (contrat §6) SI
  au moins un fichier a été écrit OU si le code de sortie n'est pas 0 ; sinon (jour férié, relance sans changement) le
  rapport n'est pas modifié. L'exécution contient : horodatages et durée, `exit_code`, `signal_date` (`D`),
  `signals_written`, et une ligne par stratégie suivie (`status ∈ {created, advanced, unchanged, pending_inception,
  failed}`, nombre de séances simulées, `as_of`, `model_id`, `error`).
- **R15** À données, config, registre, portefeuilles, horloge et `git_sha` identiques, deux exécutions DOIVENT produire
  des fichiers identiques octet pour octet (P4). Un portefeuille avancé séance par séance par des exécutions
  quotidiennes DOIT être égal au `engine.run` d'une seule traite depuis `inception` sur les mêmes données, à config et
  champion constants (P2).
- **R16** `th paper` sur 20 tickers + benchmark × 17 ans, 6 stratégies dont une ML, une séance à simuler, DOIT durer
  moins de 2 min sur `ubuntu-latest` (P6, budget de 15 min du daily, F10 R12) ; vérifié en CI sur données synthétiques
  (21 symboles × 4 300 séances) en moins de 60 s.

### Compatibilité avec l'export M1
- **R17** La confiance facultative des signaux (§4) DOIT être propagée à l'export existant : `confidence` des marqueurs
  de `tickers/{SYMBOL}.json` devient `number | null` (§7, `schemas.py`, `th schemas`, `npm run gen:types`), l'export la
  recopie sans valeur inventée, et la fiche ticker affiche « — » pour une confiance `null` (F09, `formatConfidence`).
  Aucune autre modification de F08/F09 n'est portée par F07.

## Critères d'acceptation
- [ ] Premier run sur fixtures (aucun dossier `data/portfolios/` ni `data/signals/`) : un portefeuille par stratégie
  active, `inception = D`, `initial_capital` de `backtest.yaml`, `seed` recopié ; séance `D` simulée, ordres en attente
  décidés à `D` ; `inception` future → fichier à `as_of: null`, aucun signal pour cette stratégie ; `inception` passée ou
  hors séance → code 2, rien écrit. (R1, R2, R3)
- [ ] Un ordre décidé à `t` figure dans `pending_orders` à `as_of = t`, puis dans `trades` à `t+1` au prix
  `round(open × (1 ± s), 4)`. (R4, P1)
- [ ] **Incrémental == backtest** : pour **chaque** stratégie de la config (ML avec champion fixé), 10 exécutions
  successives sur des données tronquées progressivement (dont un jour férié, un ticker sans barre à une séance et un
  dividende) donnent un portefeuille égal à `engine.run` d'une seule traite depuis `inception`. (R4, R5, R15)
- [ ] Relancer `th paper` le même jour (horloge différente) ne réécrit aucun fichier (SHA-256 et `mtime`) ; jour férié →
  aucun fichier ni rapport modifié, code 0. (R7, R11, R12, R14)
- [ ] Rattrapage : 3 séances manquées → 3 séances simulées, aucun fichier de signaux pour les séances manquées, passé du
  portefeuille inchangé. Stratégie inactive → fichier inchangé, aucun signal ; réactivée → reprise depuis `as_of`. (R5, R8)
- [ ] `model_switch` : registre de fixture sans champion (HOLD, cash, aucun événement), puis premier champion
  (`from_model_id: null`), puis deux promotions entre deux exécutions (un seul événement, de l'ancien au dernier
  champion), daté de la première séance simulée ; `strategy_id` inchangé ; relance → aucun doublon ; champion disparu →
  stratégie en échec. (R6, R13)
- [ ] Signaux : pour chaque baseline, BUY/SELL ⇔ ordres en attente décidés à `D` ; `buy_hold_spy` a une entrée pour le
  benchmark ; un symbole retiré de l'univers mais détenu est chargé (`extra_symbols`), liquidé et publié en SELL ;
  ML : `confidence = max(p, 1 − p)` avec le même `p` que la `reason` de l'ordre, 5 contributions, `horizon_days = h`,
  `model_id` du champion ; baseline : `confidence`, `explanation`, `horizon_days`, `model_id` à `null`. (R9, R10)
- [ ] `{D}.json` et `latest.json` identiques, valident le schéma §4 (`schemas/` régénéré) et contiennent une entrée par
  stratégie avancée × symbole de signal, triées ; fusion : une stratégie en échec puis réparée ajoute ses entrées sans
  modifier celles des autres ; `latest.json` ne recule pas. (R11, R12)
- [ ] Isolation : `ModelLoadError` du champion → baselines avancées et écrites, portefeuille ML inchangé, code 1 ;
  `MarketDataError` → code 1, aucun portefeuille ni signal écrit. (R2, R13)
- [ ] Rapport de run : section `paper` conforme au schéma §6 (statuts, séances simulées, `signal_date`), absente pour un
  jour férié. (R14)
- [ ] Deux exécutions identiques (horloge et `git_sha` figés) → fichiers identiques (SHA-256) ; portefeuilles en
  sérialisation canonique §3 (une ligne par élément de liste). (R7, R15)
- [ ] Test de performance en CI (21 symboles × 4 300 séances, 6 stratégies) : < 60 s. (R16)
- [ ] Marqueur à confiance `null` : `tickers/*.json` valide son schéma, la fiche ticker affiche « — » ; `npm test` et
  `npm run test:e2e` passent. (R17)
- [ ] `pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90` en CI (P9).

## Hors périmètre
- Intégration au workflow quotidien et règle de commit : F10 (amendée le 2026-12-06 : `th paper` remplace
  `th signal` → `th paper`).
- Formats `portfolios/{strategy_id}.json` et `models.json` de l'export, leaderboard : F08 M3.
- Journalisation des changements de `params` ou de config d'une stratégie en cours de vie, réinitialisation d'un
  portefeuille par commande, plusieurs portefeuilles par stratégie (v2+).
- Signaux des séances manquées lors d'un rattrapage ; signaux des random traders de la distribution (seul `random_s42`
  est suivi, F05 R3).
- Recalcul rétroactif d'un portefeuille après une révision ou une réécriture de l'historique (F03, F04).
- Alertes sur signal fort (backlog).

## Pré-requis sur d'autres specs (appliqués le 2026-12-06, implémentés par les tâches de F07)
- **F04 A7** : observateur facultatif `on_decision` de `engine.run`.
- **F04 A8** (ajouté le 2026-12-07, constaté par T18) : à la reprise, une barre manquante à `as_of` sur un symbole
  détenu est remplacée par la dernière barre antérieure pour la vérification des splits (R13, R15).
- **F06 A1** : protocole `SignalAnnotator` (`annotate(ctx)`, `model_id`) implémenté par `ml_classifier`.
- **F10** : étape `th paper` unique dans `daily`, codes de sortie de `th paper` (R7) et commit déclenché aussi par une
  exécution `paper` (R3, R5).
- **F08** : `latest_signals` enrichis du `sharpe_oos` du `model_id` porté par chaque signal (R16) ; pré-requis §3 réglé.
- **F09** : section `paper` des runs définie (§6) pour la page Health (R22).
- **Contrats** : §3 (sérialisation canonique, premier `model_switch`), §4 (`model_id`, champs facultatifs, tri,
  fusion), §6 (section `paper`), §7 (confiance des marqueurs facultative).

## Décisions (revue du 2026-12-06, validées)
- **Q1** Une seule commande `th paper` produit portefeuilles et signaux ; les signaux sont la projection de la décision
  prise par le moteur à `D` (observateur F04 A7). Deux commandes auraient appelé `decide` deux fois pour la même séance
  (P2) et `th signal` aurait vu les poids de `S−1`.
- **Q2** Confiance et explication ML via un protocole facultatif `SignalAnnotator` (F06 A1) plutôt qu'en étendant
  `TargetWeights` : `decide` peut renvoyer `None` alors qu'un signal par ticker reste dû, et la décision n'est pas
  modifiée. `annotate` relit la même ligne du cache avec le même modèle (même `p`, vérifié par test).
- **Q3** `inception` : clé facultative de premier niveau de `StrategyEntry`, défaut `D` ; une date passée est refusée
  (pas de backfill) ; le fichier fait foi après création.
- **Q4** Contrat §4 : `confidence`, `horizon_days`, `explanation` facultatifs (`null` pour une baseline), `model_id`
  ajouté (P8 : un signal ancien reste attribué au modèle qui l'a produit). Aucun fichier de signaux n'existant encore,
  `schema_version` reste 1.
- **Q5** Dernier modèle utilisé déduit des événements `model_switch` (premier avec `from_model_id: null`), sans nouveau
  champ dans §3 ; sérialisation canonique d'un élément de liste par ligne pour des diffs quotidiens lisibles (P5).
- **Q6** `model_switch` daté de la première séance simulée avec le nouveau champion ; un seul événement par exécution.
- **Q7** Isolation par stratégie, code 1 si au moins une échoue ; F10 commite alors ce qui a été écrit puis échoue
  (comme `th ingest` en code 1).
- **Q8** Symboles de signal : univers ∪ symboles détenus ou ordonnés à `D` ; aucun signal pour une stratégie non
  démarrée ; ML sans champion → HOLD sans confiance.
- **Q9** Stratégie inactive ou retirée : figée ; réactivation = rattrapage comme après une panne (limite acceptée).
- **Q10** Section `paper` du rapport de run, écrite seulement s'il y a un changement ou un échec (comme `ingest`).
- **Q11** `D = MarketData.last_date` (données réellement présentes) et non `S` (horloge) : une ingestion entièrement en
  échec ne produit ni séance ni signal nouveaux.

## Questions ouvertes
- Aucune.
