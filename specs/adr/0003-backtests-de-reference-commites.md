# 0003 — Commiter les backtests de référence (`data/backtests/baselines.json`)

- **Date** : 2026-12-05
- **Statut** : Acceptée
- **Features concernées** : F05 (production), F06 (promotion), F08 (export `models.json`), F09 (page Models),
  F10 (`weekly-train`)

## Contexte
P3 impose de juger chaque modèle contre Buy & Hold et contre une **distribution** de random traders, sur la période
out-of-sample. F05 R13 produit cette distribution : 100 seeds, chaque run de moins de 2 s, soit environ 3 à 4 min au
total. Elle produit aussi les métriques des baselines déterministes sur la même période.

Plusieurs consommateurs en ont besoin à des moments différents :
- **`th promote`** (F06 R5 et R7, hebdomadaire) : `random_percentile(sharpe) >= 0.75`, calculé sur la même période que le
  candidat ;
- **`th export`** (F08 R16, R18, **chaque soir de bourse**) : percentiles par métrique dans `models.json`, et métriques
  des baselines dans le leaderboard ;
- **le dashboard** (F09 R21) : boîtes à moustaches, via l'export.

P5 dit que les données dérivées (features, export dashboard) ne sont pas commitées et sont recalculées. P4 exige que
toute exécution stochastique soit reproductible et que ses seeds soient journalisées. P6 limite le daily à 30 min.

Un push par `GITHUB_TOKEN` ne déclenche pas d'autre workflow : le déploiement est appelé à la fin de `daily.yml` et
de `weekly-train.yml` (architecture, F10). Le daily doit donc trouver la distribution sans la recalculer.

## Options envisagées
1. **Recalculer à chaque export** (daily, deploy).
   - Avantages : aucune donnée dérivée dans git, conformité littérale à P5.
   - Inconvénients :
     - environ 4 min ajoutées à chaque daily et à chaque déploiement manuel ;
     - la distribution du dashboard et celle utilisée par `th promote` le samedi divergent dès que les données
       changent : la décision de promotion n'est plus traçable ;
     - pas d'historique des distributions.
2. **Artefact de workflow** produit par `weekly-train` et téléchargé par les runs suivants.
   - Avantages : rien dans git.
   - Inconvénients :
     - les artefacts expirent (90 jours au plus) et ne sont pas versionnés avec le code ni les données ;
     - le téléchargement entre workflows demande un jeton et une logique de sélection du dernier artefact valide ;
     - un déploiement manuel ou local ne peut pas reproduire l'export ;
     - surface de panne supplémentaire.
3. **Fichier commité, réécrit chaque semaine** (retenue) : `data/backtests/baselines.json` (contrat §8), produit par
   `th backtest random` dans `weekly-train`, commité avec `models/registry/`.
   - Avantages :
     - même statut qu'une model card (§5) : un **résultat d'évaluation** daté et versionné, pas une donnée recalculable
       à chaque run ;
     - la promotion et l'affichage lisent exactement le même fichier ;
     - l'historique git montre l'évolution des baselines ;
     - l'export reste rapide et sans calcul de backtest.
   - Inconvénients : environ 50 Ko réécrits en grande partie chaque semaine ; le fichier peut être en retard de
     quelques jours sur les données.

## Décision
Option 3 (spec F05, décision Q2 ; R13, R14, R16) :
- **Fichier** : `data/backtests/baselines.json`, écrit atomiquement, schéma `BaselinesFile` (§8).
- **Provenance** (P4) : le fichier contient la période simulée, la configuration de simulation, `p_trade`, la liste
  des seeds `0..N−1`, `git_sha` et `data_hash`. `data_hash` est l'empreinte SHA-256 des fichiers de prix chargés.
- **Contenu** : valeurs brutes par seed, pour un percentile exact au seuil de promotion de F06, et percentiles
  5/25/50/75/95, pour F08 et F09.
- **Reproductibilité** : à entrées, horloge et `git_sha` identiques, le fichier est identique octet pour octet. Il est
  donc régénérable à l'identique depuis le dépôt, ce qui préserve l'esprit de P5 : rien n'y est saisi à la main.
- **Écriture** : uniquement par `th backtest random`, dans `weekly-train` ou à la main. Ni le daily ni l'export ne
  l'écrivent.
- **P5 n'est pas amendé** : la règle « données dérivées non commitées » vise les sorties recalculées à chaque run
  (features, export). Ce fichier, comme les model cards, en est explicitement distingué ici.

## Conséquences
- **Retard sur les données** : entre deux `weekly-train`, l'export affiche une distribution calculée jusqu'à la
  dernière séance du samedi précédent. `period` est exporté et visible : à afficher par F09.
- **Comparaison à période égale** : `th promote` (F06) DOIT vérifier que la période OOS du candidat est égale à
  `period` avant d'appeler `random_percentile`, et échouer sinon. La période par défaut de F05 et le premier segment
  du walk-forward viennent de la même fonction (`walk_forward.first_test_session`) et de la même clé `train_years`.
- **Réécriture d'historique** (F01 R4) : la distribution change sans changement de code. Le changement de
  `data_hash` le rend visible dans le diff.
- **Diff** : environ 1 500 lignes, de l'ordre de 50 Ko, réécrites chaque semaine. Si le bruit devient gênant, un
  sérialiseur compact (une liste de valeurs par ligne) pourra être introduit sans changer le contrat.
- **F10** : le commit de `weekly-train` inclut `data/backtests/` (R3 de F10). Le chemin est fixé par le contrat §8.
- **Revoir la décision** si le fichier dépasse environ 1 Mo (plus de seeds ou de métriques, univers bien plus large) ou
  si les distributions deviennent nombreuses (plusieurs périodes ou familles) : envisager alors une branche de données
  dédiée, comme pour les prix au-delà de 200 tickers (architecture).
