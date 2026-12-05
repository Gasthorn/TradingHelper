# F03 — Feature engineering & labels

- **Statut** : 🚧 In progress
- **Milestone** : M2
- **Dépend de** : F01 (format des prix), F02 (données validées), F04 (type `MarketData`) ; F08 (M1) crée
  `features/indicators.py` avec SMA, Bollinger et RSI, que F03 reprend et étend
- **Contrats** : `03-data-contracts.md` §2 (prix bruts) ; noms de features consommés par §4 (`explanation`) et §5 (`features`)
- **Principes clés** : P1 (pas de look-ahead), P4 (déterminisme), P5 (features non commitées), P6 (temps de calcul)

## Objectif
Construire, à partir des prix bruts, une matrice de features et des labels **sans look-ahead** (P1),
réutilisable par les stratégies ML (F06), l'heuristique SMA (F05) et le paper trading (F07).

## User stories
- En tant que modèle poolé (F06), je veux des features comparables d'un ticker à l'autre afin d'apprendre un seul modèle pour tout l'univers.
- En tant que paper trading (F07), je veux les features de la dernière séance clôturée afin de produire le signal du jour.
- En tant que walk-forward (F04/F06), je veux des labels qui ne lisent rien au-delà de `until` afin que l'entraînement ne voie jamais la période de test.

## Définitions
- **Séance d'un symbole** : une ligne de son fichier de prix. Toutes les fenêtres et décalages (`n`, `t-1`, `t+h`) se
  comptent en **lignes du symbole** (séances où il a une barre), pas en jours calendaires ni en séances NYSE.
  Un trou de données (avertissement `missing_session`, F02) est donc enjambé sans être comblé.
- **Prix ajustés** : facteur `f_t = adj_close_t / close_t` ; `a_open = open × f`, `a_high = high × f`, `a_low = low × f`,
  `a_close = adj_close`. Le volume est utilisé tel que stocké (fourni par yfinance ajusté des splits ; un split réécrit
  l'historique entier, F01 R4).
- **EMA(n)** : `α = 2 / (n + 1)` ; première valeur à l'index `n-1` = moyenne simple des `n` premières valeurs ; ensuite
  `ema_t = α·x_t + (1-α)·ema_{t-1}` ; `NaN` avant.

## Exigences

### Indicateurs (`features.indicators`, numpy uniquement)
- **R1** `features.indicators` DOIT fournir, sous forme de fonctions pures sur des tableaux numpy 1-D (mêmes conventions
  que F08 R7 : sortie de même longueur, `NaN` pendant le warm-up, valeur à `t` ne dépendant que des index `<= t`) :
  `ema(x, n)`, `macd(x, fast=12, slow=26, signal=9) -> (ligne, signal, histogramme)` (ligne = `ema(fast) - ema(slow)`,
  signal = `ema` de la ligne sur ses valeurs définies), `atr_wilder(high, low, close, n=14)` (vrai range
  `TR_t = max(h_t - l_t, |h_t - c_{t-1}|, |l_t - c_{t-1}|)` défini à partir de `t = 1` ; première valeur à `t = n` =
  moyenne simple de `TR_1..TR_n`, puis lissage de Wilder), `rolling_max(x, n)`, `rolling_std(x, n, ddof)`.
  `sma`, `bollinger` et `rsi_wilder` existent déjà (F08 R7) : F03 les réutilise sans les dupliquer ni changer leur résultat.

### Matrice de features (`features.builder`)
- **R2** La matrice DOIT contenir exactement les colonnes suivantes, dans cet ordre, calculées sur les prix ajustés du
  symbole (`c` = `a_close`). Toutes sont **sans unité de prix** (comparables entre tickers, insensibles au facteur
  d'ajustement global) :

  | Colonne | Définition | Premier index défini |
  |---|---|---|
  | `ret_1`, `ret_5`, `ret_20` | `c_t / c_{t-n} - 1` | `n` |
  | `logret_1`, `logret_5`, `logret_20` | `ln(c_t / c_{t-n})` | `n` |
  | `close_sma_10`, `_20`, `_50`, `_200` | `c_t / sma(c, n)_t - 1` | `n-1` |
  | `close_ema_10`, `_20`, `_50`, `_200` | `c_t / ema(c, n)_t - 1` | `n-1` |
  | `rsi_14` | `rsi_wilder(c, 14)` | 14 |
  | `macd`, `macd_signal`, `macd_hist` | sorties de `macd(c, 12, 26, 9)` divisées par `c_t` | 25, 33, 33 |
  | `bb_pctb_20` | `(c_t - bas) / (haut - bas)` de `bollinger(c, 20, 2)` ; `0.5` si bandes confondues (`haut - bas <= 1e-9 × milieu`) | 19 |
  | `bb_width_20` | `(haut - bas) / milieu` ; `0` si bandes confondues | 19 |
  | `atr_14` | `atr_wilder(a_high, a_low, c, 14)_t / c_t` | 14 |
  | `vol_20` | écart-type (`ddof=1`) de `logret_1` sur 20 valeurs (`t-19..t`), × `√252` | 20 |
  | `volume_rel_20` | `volume_t / moyenne(volume_{t-19..t})` (fenêtre incluant `t`) ; `NaN` si la moyenne est nulle | 19 |
  | `drawdown_252` | `c_t / max(c_{t-251..t}) - 1` | 251 |
  | `spy_ret_1`, `spy_ret_5`, `spy_ret_20`, `spy_vol_20` | mêmes définitions sur le benchmark, à la même date | (benchmark) |

  Le module expose `FEATURE_COLUMNS` (cette liste) et `FEATURE_SET_VERSION = 1`, incrémentée à tout changement de la
  liste ou d'une définition.
- **R3** Toute feature à la date `t` DOIT être calculable uniquement avec les barres `<= t` (P1). Aucune feature n'est
  normalisée avec des statistiques calculées hors de sa fenêtre passée (pas de z-score global ni de rang sur toutes les
  dates) ; les scalers éventuels relèvent de l'entraînement (F06) et sont ajustés sur la fenêtre d'entraînement.
- **R4** `features.builder.build(market_data, until) -> DataFrame` DOIT :
  - n'utiliser que les barres de date `<= until` (`until` inclusif, pas forcément une séance) ;
  - renvoyer un `DataFrame` indexé `(date, symbol)` (`date` de type `datetime.date`), trié par date puis symbole, sans
    doublon, colonnes = `FEATURE_COLUMNS` en `float64` ;
  - produire une ligne par barre de chaque symbole de l'univers ; le benchmark n'apparaît **pas** en ligne, seulement via
    les colonnes `spy_*`, jointes par date ;
  - conserver une ligne `(t, s)` si et seulement si toutes ses features sont finies (suppression du warm-up, des dates
    où le benchmark n'a pas de barre et des valeurs indéfinies), sans jamais combler une valeur par la précédente ;
  - inclure la ligne `until` de chaque symbole qui a une barre finie à cette date (un symbole en retard, `stale`, n'a
    simplement pas de ligne à `until`) ;
  - renvoyer un `DataFrame` vide, avec les mêmes colonnes et dtypes, si aucune ligne n'est conservée (historique trop
    court, `until` antérieur aux données, nouveau ticker) ;
  - lever une erreur explicite si le benchmark est absent de `market_data`.
- **R5** `build` DOIT être déterministe : deux appels sur les mêmes entrées renvoient des `DataFrame` égaux
  (`DataFrame.equals`), valeurs, ordre des lignes et des colonnes compris (P4).

### Labels (`features.labels`)
- **R6** `features.labels.direction(market_data, until, h=5, threshold=0.0) -> Series` DOIT renvoyer, pour chaque barre
  `t` de date `<= until` des symboles de l'univers (benchmark exclu), indexée `(date, symbol)` comme R4 et nommée `dir_{h}` :
  `1.0` si `a_open[t+1+h] / a_open[t+1] - 1 > threshold`, `0.0` sinon, où `t+1` et `t+1+h` sont des lignes du symbole
  (rendement capturable par un ordre décidé en `t` et exécuté à l'ouverture de `t+1`, P1). Le label vaut `NaN` si la
  ligne `t+1+h` n'existe pas **ou** a une date `> until` : il n'est donc jamais présent pour les `h+1` dernières séances
  du symbole avant `until`, même si `market_data` va au-delà.
  `h` et `threshold` sont des paramètres de la famille de modèles (`config/strategies.yaml`, F06).
- **R7** Les labels NE DOIVENT être accessibles qu'à l'entraînement (`Strategy.fit`) ; `DecisionContext` (F04) n'en
  expose aucun.

### Persistance et performance
- **R8** Les features et labels NE DOIVENT PAS être écrits sur disque : ils sont recalculés en mémoire à chaque usage
  (P5). `build` + `direction` DOIVENT s'exécuter en moins de 30 s pour 20 tickers + benchmark × 17 ans de séances sur
  un runner `ubuntu-latest` (P6).

## Critères d'acceptation
- [ ] Test de propriété (hypothesis), sur `market_data` synthétique de 1 à 3 symboles + benchmark, 260 à 600 séances
  (dates communes) : pour toute date `t` et `k ∈ [1, 50]`, `build(data, until=t)` et `build(data.truncated(d_{t+k}), until=t)` sont
  égaux, de même que `direction(data, until=t)` et `direction(data.truncated(d_{t+k}), until=t)`, où
  `d_{t+k}` est la date de la séance `t+k` et `truncated` la copie physiquement tronquée de F04. (R3, R4, R6)
- [ ] `ema`, `macd`, `atr_wilder`, `rolling_max`, `rolling_std` comparés à une fixture de référence calculée sans numpy
  (fractions exactes, méthode de F08), à 1e-9 ; warm-up conforme. (R1)
- [ ] Les tests F08 de `sma`, `bollinger`, `rsi_wilder` passent sans modification. (R1)
- [ ] Chaque colonne de R2 est vérifiée sur une fixture de référence (valeur et premier index défini), à 1e-6, prix
  ajustés compris (fixture avec un dividende : `adj_close ≠ close`). (R2)
- [ ] Série plate : `bb_pctb_20 = 0.5`, `bb_width_20 = 0`, aucune valeur infinie ; 20 volumes nuls → ligne supprimée. (R2, R4)
- [ ] Les colonnes `spy_*` égalent le calcul direct sur le benchmark à chaque date ; une date sans barre benchmark n'a
  pas de ligne ; le benchmark n'apparaît pas en ligne ; benchmark absent → erreur. (R2, R4)
- [ ] Index trié et unique, colonnes = `FEATURE_COLUMNS` en `float64`, ligne `until` présente pour un symbole à jour et
  absente pour un symbole en retard ; aucune ligne avant l'index 251 du symbole. (R4)
- [ ] Historique de 100 séances ou `until` antérieur aux données → `DataFrame` vide avec les bonnes colonnes et dtypes. (R4)
- [ ] Deux appels successifs → `DataFrame.equals`. (R5)
- [ ] Label sur exemples construits : hausse → 1, baisse → 0, rendement égal au seuil → 0, `h = 3` et `threshold = 0.01`
  respectés ; `NaN` exactement sur les `h+1` dernières séances avant `until`, jamais ailleurs. (R6)
- [ ] `DecisionContext` n'a aucun attribut donnant accès aux labels (test sur F04). (R7)
- [ ] Aucun fichier créé pendant `build`/`direction` (test sur un répertoire temporaire de travail). (R8)
- [ ] Test de performance sur données synthétiques 21 symboles × 4 300 séances : < 30 s, exécuté en CI. (R8)

## Hors périmètre
- Validation des données : `build` suppose des prix conformes à F02 ; c'est au chargement de `MarketData` (F04)
  d'écarter ou de signaler un fichier en violation.
- Réécriture de l'historique ajusté (`history_rewritten`, F01 R4) : les features passées sont alors recalculées sur
  les nouveaux prix et peuvent différer de celles vues le jour de la décision. Le paper trading conserve ses décisions
  passées (F07) ; un backtest relancé utilise les données courantes.
- Features en niveau de prix (SMA, EMA, ATR en dollars) : disponibles dans `indicators`, exclues de la matrice (non
  comparables entre tickers et dépendantes des dividendes postérieurs via l'ajustement).
- Features en coupe transversale (rang d'un ticker parmi l'univers), sentiment, macro : v2+.

## Décisions (revue du 2026-12-03)
- **Q1** Base de prix : OHLC ajustés par `adj_close / close` (contrat §2) ; volume tel que stocké.
- **Q2** Matrice limitée à des features sans unité de prix (modèle poolé F06, insensibilité à l'ajustement).
- **Q3** Label aligné sur l'exécution P1 : ouverture `t+1` → ouverture `t+1+h` (au lieu de clôture `t` → clôture `t+h`).
- **Q4** Labels dans une fonction séparée (`labels.direction`), bornés par `until` ; `build` ne renvoie que les
  features, ce qui garde la ligne `until` pour l'inférence.
- **Q5** `MarketData` est défini par F04 (implémentée avant F03, cf. roadmap) ; F03 n'exige que, par symbole, les barres
  §2 et l'identification du benchmark. `pandas` est autorisé dans `features/builder.py` et `features/labels.py` ;
  `features/indicators.py` reste en numpy (F08 R7).
- **Q6** Liste fermée `FEATURE_COLUMNS` (noms `snake_case` avec `_`, ex. `rsi_14`, comme le contrat §5) et
  `FEATURE_SET_VERSION`. F06 devra enregistrer `feature_set_version` dans `model_card.json` (modification de contrat §5
  à faire dans F06).
- **Q7** Fenêtres comptées en lignes du symbole ; pas de réindexation sur le calendrier NYSE (un trou ne neutralise pas
  200 séances de SMA200).
- **Q8** Benchmark : colonnes `spy_ret_1`, `spy_ret_5`, `spy_ret_20`, `spy_vol_20` ; jamais en ligne.
- **Q9** Fenêtres des features fixées dans le code (versionnées par `FEATURE_SET_VERSION`) ; `h` et `threshold` dans
  la config de la famille de modèles (F06).
- **Q10** Seuil de 30 s mesuré par un test en CI sur `ubuntu-latest`, données synthétiques.

## Amendements (plan du 2026-12-04)
- **A1 (R2)** Bandes de Bollinger « confondues » si `haut - bas <= 1e-9 × milieu` (au lieu de `haut == bas`) : l'écart-type
  numpy d'une fenêtre constante n'est pas exactement nul (ex. 20 × 0,1 → 1,4e-17), ce qui rendait `bb_pctb_20` arbitraire.
- **A2 (critère hypothesis)** `data[:t+k]` désigne `market_data.truncated(date de la séance t+k)` (copie physique, F04).
