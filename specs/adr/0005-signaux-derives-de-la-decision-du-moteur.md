# 0005 — Signaux dérivés de la décision du moteur

- **Date** : 2026-12-06
- **Statut** : Acceptée
- **Features concernées** : F07 (signaux et paper trading), F04 (observateur de `engine.run`, amendement A7), F06
  (protocole `SignalAnnotator` de `ml_classifier`, amendement A1), F10 (étape unique `th paper` du daily)

## Contexte
Chaque soir, F07 doit à la fois faire avancer le portefeuille fictif de chaque stratégie et publier ses signaux
BUY / HOLD / SELL pour la séance `D`, avec confiance, explication et modèle (P8).

- **Deux décisions pour une séance.** La première version de la spec prévoyait `th signal` (appel de `decide` à `D`)
  puis `th paper` (reprise du moteur jusqu'à `D`, qui rappelle `decide` à l'étape 4 de F04 R6). Une même séance était
  donc décidée deux fois, ce que P2 interdit (« aucune logique de décision en double »). Rien ne garantissait qu'un
  signal BUY corresponde à un ordre BUY, et le cache de features d'une stratégie ML était construit deux fois.
- **Mauvais contexte.** `DecisionContext` (positions, poids, equity) n'existe que dans le moteur. Avec l'ordre prévu
  par F10 (`th signal` puis `th paper`), le signal aurait vu le portefeuille à `S−1`, sans les exécutions de
  l'ouverture de `S`. Reconstruire ce contexte hors du moteur reviendrait à écrire de la logique en double.
- **Information manquante.** `TargetWeights` ne porte que `weights` et `reasons` (`"signal p=0.6712"`). Le `p` des
  candidats HOLD et SELL et l'explication (F06 R13) n'y figurent pas. `decide` renvoie `None` quand rien ne change,
  alors qu'un signal par ticker reste dû.
- **Contrainte.** F04 et F06 sont terminés : toute modification doit être facultative et ne rien changer aux résultats
  des backtests et des walk-forward existants.

## Options envisagées
1. **Deux commandes, `th signal` puis `th paper`.**
   - Avantages : séparation simple, conforme à la première spec et à F10.
   - Inconvénients : deux appels à `decide` pour la même séance (P2), contexte de `S−1`, cache construit deux fois.
2. **Étendre `TargetWeights`** (confiance et explication par symbole).
   - Avantages : une seule structure transporte la décision et son explication.
   - Inconvénients : modifie le protocole F04 R5 et `ml_classifier` ; ne couvre pas le cas `decide → None`, sauf à
     changer la sémantique de `None` et donc les backtests de F06.
3. **Rejouer `decide` hors du moteur**, sur un contexte reconstruit à partir du portefeuille avancé.
   - Avantages : aucune modification du moteur.
   - Inconvénients : reconstruction du contexte (poids, equity) en double ; deuxième décision (P2).
4. **Observateur du moteur + protocole facultatif `SignalAnnotator`, une seule commande** (retenue).
   - Avantages :
     - `decide` n'est appelé que par le moteur, une fois par séance ;
     - les signaux sont la projection exacte de la décision : BUY/SELL ⇔ ordre en attente décidé à `D` ;
     - le contexte est celui du moteur à `D`, après l'ouverture ;
     - les changements sont facultatifs : sans observateur, le moteur est inchangé, et les baselines ignorent le
       protocole.
   - Inconvénients : `annotate` relit la ligne de `D` dans le cache avec le même modèle (une prédiction de plus par
     jour, sans effet sur la décision) ; une stratégie ML doit implémenter un protocole de plus.

## Décision
Option 4 (spec F07, décisions Q1 et Q2 ; R1, R9, R10).

- **Une seule commande `th paper`** fait avancer les portefeuilles et publie les signaux de `D`
  (`MarketData.last_date`). F10 n'a qu'une étape `th paper` dans le daily (Q16).
- **Observateur (F04 A7).** `engine.run(…, *, on_decision=None)` accepte un appelable
  `on_decision(ctx, result, orders)`, appelé à la fin de l'étape 4 de chaque séance simulée avec le `DecisionContext`,
  le résultat de `decide` (`TargetWeights | None`) et les ordres en attente créés à cette séance. Il ne peut modifier
  ni l'état ni la décision : `DecisionContext` copie ses mappings en lecture seule et les ordres sont des dataclasses
  figées.
- **`SignalAnnotator` (F06 A1).** Protocole facultatif de `strategies/base.py` : `model_id` (champion chargé, `None`
  sans champion), `horizon_days` et `annotate(ctx) -> Mapping[str, SignalAnnotation]` (`confidence = max(p, 1 − p)`,
  5 contributions). `ml_classifier` l'implémente par sa méthode `predictions(ctx, explain=True)`. `annotate` est
  appelé une seule fois, par F07, avec le contexte de `D`, et ne lit que les lignes du cache de `ctx.date`.
- **Projection (F07 R10).** `action` = BUY / SELL s'il existe un ordre en attente de ce côté décidé à `D`, HOLD sinon ;
  `target_weight` = poids cible (0 si absent, 0 pour une liquidation) ou poids courant si `decide` renvoie `None` ;
  champs ML (`confidence`, `explanation`, `horizon_days`, `model_id`) à `null` pour une baseline.

## Conséquences
- **Toute nouvelle stratégie ML** qui veut publier une confiance et une explication implémente `SignalAnnotator`.
  Sans lui, ses signaux ont une confiance `null`, comme une baseline.
- **L'observateur est en lecture seule.** Un test compare les états produits avec et sans observateur (F07 T6). Il ne
  doit jamais servir à injecter de la logique dans le moteur.
- **`annotate` est soumis à P1** comme `decide` : un test compare son résultat sur le cache des données complètes et
  sur celui de `market_data.truncated(t)` (F07 T8), et un autre vérifie que son `p` est celui de la `reason` de l'ordre
  (F07 T7).
- **Ordre des écritures.** Les signaux sont écrits avant les portefeuilles : après un arrêt entre les deux, une relance
  refait la séance `D` et retrouve les mêmes signaux.
- **Pas de signal pour une séance non simulée** dans l'exécution : un portefeuille déjà à jour, non démarré ou en
  échec ne republie rien, et un rattrapage de plusieurs séances ne produit que les signaux de `D`.
- **F04 et F06** gardent leurs résultats : l'observateur est facultatif et `annotate` n'est appelé ni par le moteur ni
  par le walk-forward.
