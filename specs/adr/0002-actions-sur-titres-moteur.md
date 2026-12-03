# 0002 — Traiter dividendes et splits dans le moteur de backtest

- **Date** : 2026-12-03
- **Statut** : Acceptée
- **Features concernées** : F04, F07 (paper trading), F08 (export des portefeuilles)

## Contexte
Le moteur F04 sert à la fois au backtest historique et au paper trading incrémental (P2). Un portefeuille fictif est
persisté (`data/portfolios/*.json`, contrat §3) puis repris chaque soir, parfois après des mois.

Les prix stockés (contrat §2, F01 R5) sont :
- `open`, `high`, `low`, `close` : ajustés des **splits** uniquement ;
- `adj_close` : ajusté des splits **et** des dividendes.

yfinance ajuste ces séries rétroactivement :
- **Dividende** : chaque nouveau dividende modifie tout l'`adj_close` antérieur. Le `close` passé ne change pas.
- **Split** : un nouveau split modifie tous les prix antérieurs. F01 R4 réécrit alors le fichier
  (`history_rewritten`).

Les sources de données n'exposent aucune table d'actions sur titres : le dépôt ne stocke que des barres. Un
portefeuille persisté contient des quantités, un `avg_cost` et des prix de trade, tous exprimés dans la base de prix du
jour où ils ont été simulés.

Il faut un traitement qui donne le rendement réel, dividendes compris, et qui reste cohérent après une réécriture de
l'historique.

## Options envisagées
1. **Simuler en prix entièrement ajustés** (`a_open = open × adj_close / close`, valorisation sur `adj_close`).
   - Avantages : dividendes implicitement réinvestis ; Buy & Hold reproduit exactement le rendement `adj_close`.
   - Inconvénients :
     - chaque nouveau dividende change rétroactivement tous les prix ajustés. Un portefeuille persisté devient
       incohérent avec les données : `avg_cost` et prix des trades ne correspondent plus, l'invariant du §3 casse ;
     - le paper trading devrait être réécrit à chaque dividende, ce qui contredit F07 (« le passé reste tel que
       simulé ») ;
     - l'exécution se ferait à un prix qui n'a jamais été coté.
2. **Ingérer une table d'actions sur titres** (`yfinance` `actions` : dividendes et splits datés).
   - Avantages : montants exacts, splits identifiés sans heuristique.
   - Inconvénients :
     - nouveau contrat de données, nouvelle ingestion, nouvelle validation (F01, F02) ;
     - surface supplémentaire exposée aux pannes de la source (P7) ;
     - la table devrait elle-même être append-only et versionnée (P5) ;
     - coût important pour un gain limité en v1.
3. **Simuler sur les prix ajustés des splits, dériver dividendes et splits des données existantes** (retenue).
   - **Dividende** : déduit du facteur `f_t = adj_close_t / close_t`, `D_t = close_{t−1} × (1 − f_{t−1} / f_t)`, versé
     en cash à la date ex.
   - **Split** : détecté à la reprise en comparant la clôture enregistrée dans l'état (`last_close` à `as_of`) à la
     clôture courante à la même date.
   - Avantages :
     - aucune nouvelle donnée ;
     - les prix d'exécution sont les prix cotés (ajustés des splits) ;
     - un nouveau dividende ne touche pas le passé du portefeuille (le `close` n'est pas modifié par les dividendes) ;
     - le portefeuille reste cohérent après un split grâce à un ajustement explicite et journalisé.
   - Inconvénients : deux heuristiques à seuil (voir Conséquences) ; dividendes conservés en cash, donc rendement
     légèrement différent d'`adj_close`, qui suppose un réinvestissement.

## Décision
Option 3 (F04 R12, R14 ; décisions Q1, Q2 de la spec) :
- **Dividende** : crédit en cash à la date ex `t`, avant l'exécution des ordres, pour les positions détenues à la
  clôture précédente.
  - Seuil : uniquement si `1 − f_{t−1} / f_t > DIVIDEND_MIN_RATIO = 5e-4`.
  - Montant : `round(qty × D_t, 2)`. Un montant nul n'est ni crédité ni journalisé.
  - Journalisation : événement `dividend`.
- **Split** : à la reprise, `r = last_close / close_actuel`.
  - Si `|r − 1| <= 0,01`, il s'agit d'une révision de prix : seule la valorisation change.
  - Sinon, il s'agit d'un split : `qty` devient `floor(qty × r)`, le reliquat est crédité en cash sans frais,
    `avg_cost` est divisé par `r`, les ordres en attente sont ajustés, et un événement `split` est journalisé.
  - L'historique du portefeuille (`equity_curve`, `trades`) n'est jamais réécrit.
- Le backtest relancé utilise les données courantes. Un split déjà présent dans l'historique y est donc invisible,
  puisque les prix sont continus en base ajustée des splits.

## Conséquences
- **Bruit d'arrondi** : `adj_close` et `close` sont arrondis à 4 décimales. Pour des cours anciens très faibles
  (environ 0,1 $ après ajustement de splits), la variation de `f` due à l'arrondi peut dépasser `5e-4` et créer un
  « dividende » fictif. L'arrondi au centime du montant le rend le plus souvent nul (non crédité). À surveiller sur
  les backtests longs ; un test couvre le cas courant.
- **Petits dividendes** : un dividende de moins de 0,05 % du cours n'est pas détecté. L'effet sur la performance est
  négligeable en v1.
- **Révision contre split** : un split de ratio compris entre 0,99 et 1,01 (inexistant en pratique) serait traité
  comme une révision. Une révision de prix supérieure à 1 % serait prise pour un split : rare, mais visible grâce à
  l'événement `split` journalisé.
- **Split non vu** : la détection n'a lieu qu'à la reprise. Si le paper trading s'interrompt et que la donnée de
  `as_of` disparaît, le moteur lève une erreur explicite plutôt que de deviner.
- **Différence avec `adj_close`** : la performance d'une stratégie inclut les dividendes en cash, non réinvestis. Une
  stratégie qui veut réinvestir le fait par ses poids cibles.
- **Revoir la décision (option 2)** si les avertissements de faux dividendes deviennent fréquents, ou si l'univers
  s'étend à des marchés où les actions sur titres sont plus complexes (v2 : actions EU, multi-devises).
