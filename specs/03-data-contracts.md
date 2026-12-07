# Contrats de données

Source de vérité : modèles pydantic dans `src/tradinghelper/schemas.py`.
`th schemas` génère les JSON Schemas dans `schemas/` ; le dashboard en génère ses types TS
(`json-schema-to-typescript`). Toute modification de contrat incrémente `schema_version`, sauf l'ajout d'une section
ou d'un champ optionnel qui laisse valides les fichiers existants (ex. section `validate` du rapport de run, F02 R8).

## 1. Univers — `config/universe.yaml`
```yaml
currency: USD
benchmark: SPY
tickers:
  - { symbol: AAPL, name: Apple Inc., sector: Technology, start: 2010-01-01 }
  - { symbol: MSFT, name: Microsoft,  sector: Technology, start: 2010-01-01 }
  # ...
```

## 2. Prix bruts — `data/raw/prices/{SYMBOL}.json`
Une barre par ligne (P5). Format colonne-tableau compact.
```json
{
  "schema_version": 1,
  "symbol": "AAPL",
  "currency": "USD",
  "source": "yfinance",
  "columns": ["date", "open", "high", "low", "close", "adj_close", "volume"],
  "last_updated": "2026-11-23T22:41:05Z",
  "bars": [
    ["2026-11-20", 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000],
    ["2026-11-23", 231.0, 233.12, 229.6, 232.4, 231.1734, 48765000]
  ]
}
```
Règles : dates de séance NYSE strictement croissantes et uniques ; prix `> 0` arrondis à 4 décimales ;
`low <= min(open, close)` et `high >= max(open, close)` ; `volume` entier `>= 0`.

Sémantique des colonnes (F01 R5, yfinance `auto_adjust=False`) : `open`, `high`, `low`, `close` sont ajustés des
**splits uniquement** ; `adj_close` est ajusté des splits **et** des dividendes. Les features calculent le facteur
`adj_close / close`. Si yfinance réécrit l'historique ajusté, `th ingest` recalcule le fichier entier et le journalise
dans le rapport de run (`history_rewritten: true`, F01 R4).

`last_updated` (UTC ISO-8601) ne change que lorsque `bars` change.

**Sérialisation canonique** (idempotence et diffs, P5) : UTF-8, fins de ligne LF, saut de ligne final ; clés de premier
niveau dans l'ordre ci-dessus, indentation de 2 espaces ; **une barre par ligne**, sur une seule ligne, éléments séparés
par `", "` ; flottants écrits sous leur représentation la plus courte après arrondi à 4 décimales (`228.1`, pas `228.10`),
volume en entier. Deux sérialisations d'un même contenu sont identiques octet pour octet.

## 3. Portefeuille fictif — `data/portfolios/{strategy_id}.json`
```json
{
  "schema_version": 1,
  "strategy_id": "lgbm_dir5",
  "inception": "2026-12-01",
  "initial_capital": 10000.0,
  "seed": null,
  "as_of": "2026-12-02",
  "cash": 7798.0,
  "positions": [{ "symbol": "AAPL", "qty": 10, "avg_cost": 220.1, "last_close": 223.34 }],
  "equity_curve": [["2026-12-01", 10000.0, 10000.0], ["2026-12-02", 10031.4, 7798.0]],
  "trades": [
    { "date": "2026-12-02", "symbol": "AAPL", "side": "BUY", "qty": 10, "price": 220.1, "fees": 1.0,
      "reason": "signal p=0.67", "realized_pnl": null }
  ],
  "pending_orders": [
    { "decided_on": "2026-12-02", "symbol": "MSFT", "side": "BUY", "qty": 4, "reason": "signal p=0.61" }
  ],
  "events": [
    { "date": "2026-12-02", "type": "model_switch", "symbol": null, "value": null,
      "from_model_id": "lgbm_dir5_20261115_9f8e7d", "to_model_id": "lgbm_dir5_20261122_ab12cd" }
  ]
}
```
Sémantique (F04) : prix ajustés des splits (§2) ; `price` = prix d'exécution à l'ouverture, slippage inclus ;
`realized_pnl` renseigné pour une vente (`(price − avg_cost) × qty − fees`), `null` pour un achat ; `last_close` =
clôture de référence à `as_of` (sert à détecter un split à la reprise, F04 R14) ; `as_of` à `null` tant qu'aucune
séance n'a été simulée ; `seed` de la stratégie (`null` si déterministe, P4) ; `pending_orders` = ordres décidés à
`as_of`, exécutés à l'ouverture de la séance suivante (P1). `events[].type ∈ {dividend, split, order_cancelled,
model_switch}` : `value` = montant crédité (`dividend`) ou ratio (`split`), `null` sinon ; `from_model_id`/`to_model_id`
renseignés pour `model_switch` (F07 R6) seulement, `from_model_id` à `null` pour le premier champion utilisé ;
`model_switch` est placé avant les autres événements de sa date. `equity_curve` : lignes `[date, equity, cash]` à la clôture de
chaque séance (le cash sert à l'exposition, F04 R18). Montants (cash, frais, dividendes, `realized_pnl`) au centime.

Invariant : `cash + Σ(qty × last_close) == equity_curve[-1][1]` et `cash == equity_curve[-1][2]` (à 1e-6 près).

Écrit par `th paper` (F07) atomiquement et seulement s'il a changé. **Sérialisation canonique** (idempotence et diffs,
P5) : UTF-8, fins de ligne LF, saut de ligne final ; clés de premier niveau dans l'ordre ci-dessus, indentation de
2 espaces ; chaque élément de `positions`, `equity_curve`, `trades`, `pending_orders` et `events` sur **une seule
ligne** (clés dans l'ordre de l'exemple) ; flottants sous leur représentation la plus courte. Deux sérialisations d'un
même état sont identiques octet pour octet.

## 4. Signaux — `data/signals/{YYYY-MM-DD}.json` (+ copie `latest.json`)
```json
{
  "schema_version": 1,
  "date": "2026-11-23",
  "generated_at": "2026-11-23T22:45:00Z",
  "signals": [
    {
      "strategy_id": "lgbm_dir5",
      "symbol": "AAPL",
      "action": "BUY",
      "confidence": 0.67,
      "target_weight": 0.08,
      "horizon_days": 5,
      "model_id": "lgbm_dir5_20261122_ab12cd",
      "explanation": [{ "feature": "rsi_14", "contribution": 0.12 }]
    },
    {
      "strategy_id": "sma_cross", "symbol": "AAPL", "action": "HOLD", "confidence": null,
      "target_weight": 0.25, "horizon_days": null, "model_id": null, "explanation": null
    }
  ]
}
```
Produit par `th paper` (F07 R9–R12) à partir de la décision du moteur à la séance `date` (`D`). `action ∈ {BUY, HOLD,
SELL}` (BUY/SELL ⇔ ordre en attente décidé à `date`) ; `target_weight ∈ [0,1]` ; `confidence ∈ [0,1]` ou `null`
(baseline, symbole sans prédiction) ; `horizon_days` entier `> 0` ou `null` (baseline) ; `model_id` = modèle qui a
décidé (stratégie ML), `null` sinon (P8) ; `explanation` : top 5 contributions (F06 R13), `null` sans prédiction.
Une entrée par stratégie avancée à `date` × symbole de signal (F07 Définitions), triées par `strategy_id` puis `symbol` ;
une relance fusionne par `strategy_id`. Sérialisation canonique comme §3 (une entrée de `signals` par ligne) ; fichier
non réécrit si seul `generated_at` changerait. `latest.json` = copie octet pour octet du fichier de la date la plus
récente.

## 5. Registre de modèles — `models/registry/`
Produit par `th train` et `th promote` (F06). Modèles pydantic `ModelCard`, `OosEquityFile`, `Registry` dans
`schemas.py`. Écritures atomiques ; JSON indenté de 2 espaces, clés dans l'ordre ci-dessous, sérialisation déterministe
(F06 R16). Montants et métriques sans arrondi supplémentaire ; `null` pour une valeur indéfinie, jamais `NaN`.

### `{model_id}/model_card.json` (immuable)
```json
{
  "schema_version": 1,
  "model_id": "lgbm_dir5_20261204_ab12cd",
  "family": "lgbm_dir5",
  "created_at": "2026-12-05T03:10:00Z",
  "session": "2026-12-04",
  "git_sha": "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7",
  "data_hash": "sha256:6b1f…",
  "recipe_hash": "sha256:9c0e…",
  "feature_set_version": 1,
  "features": ["ret_1", "ret_5", "…"],
  "seed": 42,
  "params": { "h": 5, "threshold": 0.0, "buy_threshold": 0.55, "sell_threshold": 0.45, "max_weight": 0.15,
              "test_months": 3, "val_months": 6,
              "hyperparams": { "num_leaves": 31, "learning_rate": 0.05, "num_boost_round": 1000,
                               "early_stopping_rounds": 50, "num_threads": 4 } },
  "backtest_config": { "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
                       "slippage_bps": 5.0, "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5 },
  "train_period": ["2021-12-06", "2026-12-04"],
  "n_iter": 212,
  "oos_period": ["2015-01-02", "2026-12-04"],
  "segments": [
    { "train_start": "2010-01-04", "train_end": "2014-12-31", "test_start": "2015-01-02", "test_end": "2015-03-31",
      "n_iter": 187 }
  ],
  "metrics_oos": {
    "financial": { "total_return": 1.83, "cagr": 0.092, "sharpe": 0.91, "…": "…", "excess_vs_buy_hold": 0.004 },
    "ml": { "auc": 0.531, "log_loss": 0.6912, "accuracy": 0.521, "n_predictions": 58210, "positive_rate": 0.534 },
    "calibration": [ { "p_mean": 0.44, "observed": 0.47, "n": 5821 } ]
  }
}
```
Sémantique : `session` = dernière séance des données `S` ; `train_period` = fenêtre du modèle final ; `oos_period` =
`[début du premier segment de test, S]`, égale à `period` de §8 pour les mêmes données et `train_years` ;
`financial` = toutes les métriques de F04 R18 ; `calibration` = 10 déciles à effectifs égaux de `p` ; `data_hash` comme
§8 ; `recipe_hash` et `model_id` définis par F06 (Définitions, R6). Aucun statut dans la card.

### `{model_id}/oos_equity.json`
```json
{ "schema_version": 1, "model_id": "lgbm_dir5_20261204_ab12cd",
  "equity_curve": [["2015-01-02", 10000.0, 10000.0], ["2015-01-05", 9987.4, 412.33]] }
```
Courbe OOS continue du walk-forward, lignes `[date, equity, cash]` comme §3 ; sert à la comparaison sur la période
commune (F06 R5).

### `registry.json`
```json
{
  "schema_version": 1,
  "families": {
    "lgbm_dir5": {
      "champion": "lgbm_dir5_20261204_ab12cd",
      "models": [
        { "model_id": "lgbm_dir5_20261204_ab12cd", "session": "2026-12-04", "status": "champion", "deleted": false,
          "promotion": { "evaluated_on": "2026-12-04", "promoted": true, "random_percentile": 0.91,
                         "common_period": ["2015-01-02", "2026-11-27"], "sharpe_common": 0.92,
                         "champion_sharpe_common": 0.90, "refresh": true, "failed": [] } }
      ]
    }
  },
  "history": [
    { "session": "2026-12-04", "family": "lgbm_dir5", "from_model_id": "lgbm_dir5_20261127_77aa01",
      "to_model_id": "lgbm_dir5_20261204_ab12cd" }
  ]
}
```
`status ∈ {candidate, champion, retired}` — au plus un `champion` par famille, égal à `families.{f}.champion` (`null`
sans champion). `models` trié par `session` puis `model_id` ; `promotion` à `null` tant que `th promote` n'a pas évalué le
modèle ; `failed` ⊂ `{beats_champion, random_percentile, excess_vs_buy_hold}` ; `deleted: true` quand le dossier a été
supprimé par la rétention (F06 R10). `history` : changements de champion par ordre chronologique (`from_model_id` à
`null` pour le premier), lus par F07 pour l'événement `model_switch`.

## 6. Rapport de run — `data/runs/{YYYY-MM-DD}.json`
Nommé d'après la **dernière séance clôturée** `S` (et non la date UTC du run, le cron pouvant passer minuit).
Une section par étape ; chaque commande lit le fichier, met à jour **sa seule section** et le réécrit atomiquement.
Modèle pydantic `RunReport` dans `schemas.py`. Section `ingest` (F01 R15) = liste d'exécutions :
```json
{
  "schema_version": 1,
  "session_date": "2026-11-23",
  "ingest": [
    {
      "started_at": "2026-11-23T22:31:02Z",
      "finished_at": "2026-11-23T22:32:10Z",
      "duration_s": 68.4,
      "args": { "symbols": null, "full": false, "start": null },
      "exit_code": 0,
      "tickers": [
        { "symbol": "AAPL", "status": "ok", "mode": "incremental", "bars_added": 1, "bars_revised": 0,
          "history_rewritten": false, "rewrite_reason": null, "attempts": 1, "error": null },
        { "symbol": "MSFT", "status": "failed", "mode": "incremental", "bars_added": 0, "bars_revised": 0,
          "history_rewritten": false, "rewrite_reason": null, "attempts": 4, "error": "HTTP 429" }
      ],
      "warnings": [{ "symbol": "NVDA", "date": "2026-11-22", "rule": "non_session_date" }]
    }
  ]
}
```
`status ∈ {ok, unchanged, failed}` ; `mode ∈ {initial, incremental, full}` ; `rewrite_reason ∈ {revision, backfill, null}`.
Section `validate` (F02 R7–R8) = liste d'exécutions de `th validate`, ajoutée si le rapport de la séance existe déjà
ou s'il y a une violation bloquante :
```json
{
  "schema_version": 1,
  "session_date": "2026-11-23",
  "validate": [
    {
      "started_at": "2026-11-23T22:32:15Z",
      "finished_at": "2026-11-23T22:32:16Z",
      "duration_s": 0.9,
      "args": { "symbols": null, "all_history": false },
      "exit_code": 1,
      "files_checked": 21,
      "violations": [
        { "symbol": "AAPL", "date": "2026-11-20", "rule": "ohlc_inconsistent",
          "detail": "2026-11-20 : low 229.6 / high 229.0 incompatibles avec open 231.0 et close 232.4" }
      ],
      "warnings": [
        { "symbol": "MSFT", "rule": "missing_session", "start": "2026-11-17", "end": "2026-11-18", "value": 2 },
        { "symbol": "NVDA", "rule": "large_move", "start": "2026-11-23", "end": "2026-11-23", "value": 0.6 },
        { "symbol": "TSLA", "rule": "stale", "start": null, "end": null, "value": 5 }
      ]
    }
  ]
}
```
Violations (`exit_code: 1` si et seulement s'il y en a) : `unreadable`, `schema`, `symbol_mismatch`, `empty_bars`,
`dates_not_increasing`, `non_session_date`, `after_last_session`, `non_positive_price`, `negative_volume`,
`ohlc_inconsistent`, `not_rounded` ; `symbol` = nom du fichier, `date` à `null` pour une erreur de fichier ou d'en-tête.
Avertissements : `missing_session` (plage, `value` = nombre de séances), `large_move` (`value` = variation simple),
`zero_volume`, `stale` (`value` = séances de retard), `missing_file` ; `start`/`end` à `null` pour `stale` et `missing_file`.

Section `paper` (F07 R14) = liste d'exécutions de `th paper`, ajoutée seulement si un fichier a été écrit ou si
`exit_code ≠ 0` :
```json
{
  "paper": [
    {
      "started_at": "2026-12-07T22:33:01Z",
      "finished_at": "2026-12-07T22:33:40Z",
      "duration_s": 39.2,
      "exit_code": 1,
      "signal_date": "2026-12-07",
      "signals_written": true,
      "strategies": [
        { "strategy_id": "buy_hold", "status": "advanced", "sessions": 1, "as_of": "2026-12-07",
          "model_id": null, "error": null },
        { "strategy_id": "lgbm_dir5", "status": "failed", "sessions": 0, "as_of": "2026-12-04",
          "model_id": "lgbm_dir5_20261204_ab12cd", "error": "ModelLoadError: feature_set_version 1 ≠ 2" }
      ]
    }
  ]
}
```
`status ∈ {created, advanced, unchanged, pending_inception, failed}` ; `sessions` = séances simulées dans l'exécution ;
`as_of` après l'exécution (`null` si non démarré) ; `model_id` = champion utilisé (ML), `null` sinon ; `strategies`
trié par `strategy_id` (stratégies suivies seulement). Les sections des autres étapes éventuelles sont définies par
leurs features.

## 7. Export dashboard — `dashboard/public/data/` (non commité)
Produit par `th export` (F08). Modèles pydantic `ManifestFile`, `TickerFile`, `OverviewFile`, `HealthFile` (M1),
`PortfolioExportFile`, `ModelsFile` (M3) dans `schemas.py` ; types TS générés dans `dashboard/src/types/`.

| Fichier | Contenu | Taille cible | Milestone |
|---|---|---|---|
| `manifest.json` | dates, tickers, stratégies, version, hash des fichiers | < 10 Ko | M1 |
| `overview.json` | dernier cours + sparkline par ticker ; leaderboard, derniers signaux, KPIs | < 100 Ko | M1 (leaderboard, signaux, KPIs vides) / M3 |
| `tickers/{SYMBOL}.json` | OHLCV + indicateurs (SMA20/50/200, Bollinger, RSI14) + marqueurs de signaux | < 500 Ko | M1 |
| `health.json` | fraîcheur par ticker, derniers runs, avertissements qualité | < 20 Ko | M1 |
| `portfolios/{strategy_id}.json` | courbe d'equity, drawdown, positions, trades, `model_switch`, métriques live | < 200 Ko | M3 |
| `models.json` | model cards, métriques OOS, distribution des random traders, calibration | < 200 Ko | M3 |

**Format commun** : JSON minifié (séparateurs `,` et `:`), UTF-8, champ `schema_version` (1) dans chaque fichier ;
`null` pour une valeur indisponible (jamais `NaN`). Arrondis : prix et indicateurs de prix 4 décimales ; RSI 2 ;
ratios, rendements, poids, confiances, métriques 4 ; montants 2 ; volumes et quantités entiers. Les exemples ci-dessous
sont indentés pour la lecture.

### `manifest.json`
```json
{
  "schema_version": 1,
  "generated_at": "2026-11-23T22:50:12Z",
  "data_as_of": "2026-11-23",
  "git_sha": "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7",
  "currency": "USD",
  "benchmark": "SPY",
  "tickers": [
    { "symbol": "AAPL", "name": "Apple Inc.", "sector": "Information Technology", "benchmark": false,
      "first_date": "2010-01-04", "last_date": "2026-11-23" },
    { "symbol": "SPY", "name": "SPY", "sector": null, "benchmark": true,
      "first_date": "2010-01-04", "last_date": "2026-11-23" }
  ],
  "strategies": [],
  "files": [
    { "path": "health.json", "sha256": "9f2c4e1a7b3d5c60", "bytes": 4210 },
    { "path": "tickers/AAPL.json", "sha256": "1a2b3c4d5e6f7a8b", "bytes": 401233 }
  ]
}
```
`data_as_of` = plus petite dernière date des symboles exportés (univers + benchmark ayant un fichier), `null` sinon.
`git_sha` = `TH_GIT_SHA`, sinon `git rev-parse HEAD`, sinon `GITHUB_SHA`, sinon `null` (F08 R11, F10 R8). `files` : tous les fichiers produits sauf le manifest,
triés par `path` ; `sha256` = 16 premiers caractères hexadécimaux. M3 : `strategies` =
`[{ "id": "lgbm_dir5", "kind": "model", "model_id": "lgbm_dir5_20261122_ab12cd", "sharpe_oos": 1.1 }]`
(`kind ∈ {baseline, model}`, `model_id` à `null` pour une baseline). Une entrée par stratégie exportée
(`config/strategies.yaml` et portefeuille présent, F08 Définitions), triées par `id`, mêmes valeurs que le
`leaderboard`.

### `tickers/{SYMBOL}.json`
Format colonnes : chaque tableau de `series` a la même longueur ; valeurs de warm-up à `null`.
```json
{
  "schema_version": 1,
  "symbol": "AAPL",
  "series": {
    "date":     ["2026-11-20", "2026-11-23"],
    "open":     [228.1, 231.0],
    "high":     [231.45, 233.12],
    "low":      [227.8, 229.6],
    "close":    [230.95, 232.4],
    "volume":   [51234000, 48765000],
    "sma20":    [226.418, 226.9905],
    "sma50":    [221.0712, 221.3304],
    "sma200":   [205.5521, 205.7413],
    "bb_upper": [233.1022, 233.8817],
    "bb_lower": [219.7338, 220.0993],
    "rsi14":    [61.42, 63.87]
  },
  "markers": [
    { "date": "2026-11-20", "strategy_id": "lgbm_dir5", "action": "BUY", "confidence": 0.67 }
  ]
}
```
OHLC ajustés des splits (tels que stockés, §2). Indicateurs sur `close`, fenêtres passées uniquement (P1) :
SMA(20, 50, 200), Bollinger(20, 2σ, écart-type de population), RSI(14) de Wilder. `markers` : signaux BUY/SELL de
`data/signals/*.json` (HOLD exclus), triés par date puis `strategy_id` ; vide en M1. `confidence` d'un marqueur :
recopiée du signal, `null` pour une baseline (§4, F07 R17).

### `overview.json`
```json
{
  "schema_version": 1,
  "data_as_of": "2026-11-23",
  "tickers": [
    { "symbol": "AAPL", "last_close": 232.4, "change_1d": 0.0063, "spark": [221.3, 222.05, 232.4] }
  ],
  "leaderboard": [],
  "latest_signals": [],
  "kpis": { "best_strategy_30d": null }
}
```
`spark` : 60 dernières clôtures au plus ; `change_1d` à `null` s'il n'y a qu'une barre. M3 : ligne de `leaderboard` =
`{ "strategy_id", "kind", "equity", "return_30d", "sharpe_oos", "random_percentile" }` (baselines toujours présentes, P3) ;
`latest_signals` = signaux de `latest.json` (§4), qui portent leur `model_id`, enrichis du `sharpe_oos` de ce
modèle (P8). Lignes du `leaderboard` triées par `strategy_id` ; `equity` = dernière equity (`null` avant la première
séance) ; `return_30d` = `equity(as_of) / equity(t₀) − 1`, `t₀` = dernière ligne datée au plus tard `as_of − 30 jours`
(`null` si le portefeuille a moins de 30 jours) ; `sharpe_oos` et `random_percentile` : champion (model card,
`promotion`) pour un modèle, `models.json.reference` pour une baseline, `null` sinon. `sharpe_oos` d'un signal :
model card de son `model_id` (`null` si supprimée), Sharpe de référence pour une baseline.
`kpis.best_strategy_30d` : plus grand `return_30d` (égalité : plus petit `strategy_id`), `null` si aucun.

### `health.json`
```json
{
  "schema_version": 1,
  "last_session": "2026-11-23",
  "tickers": [
    { "symbol": "AAPL", "last_date": "2026-11-23", "sessions_behind": 0, "stale": false },
    { "symbol": "TSLA", "last_date": null, "sessions_behind": null, "stale": true }
  ],
  "runs": [
    {
      "session_date": "2026-11-23",
      "ingest": { "exit_code": 0, "ok": 20, "unchanged": 0, "failed": 1, "history_rewritten": ["AAPL"] },
      "validate": { "exit_code": 0, "violations": 0, "warnings": 2 },
      "paper": { "exit_code": 0, "signal_date": "2026-11-23", "signals_written": true, "created": 0,
                 "advanced": 5, "unchanged": 0, "pending_inception": 0, "failed": [] }
    }
  ],
  "quality_warnings": [
    { "symbol": "NVDA", "rule": "large_move", "start": "2026-11-23", "end": "2026-11-23", "value": 0.6 }
  ],
  "quality_warnings_truncated": 0
}
```
`last_session` = `S` au moment de l'export. `tickers` : univers + benchmark ; `stale` comme F02 (`last_date < S − 3
séances`, `true` sans fichier). `runs` : 10 rapports les plus récents, par `session_date` décroissante, résumés depuis la
dernière exécution de chaque section (`null` si absente). `quality_warnings` : avertissements (format §6) de la dernière
exécution `validate` du rapport le plus récent qui en contient une, 100 au plus. `paper` (M3) : dernière exécution
`paper` du rapport (§6), stratégies comptées par statut, `failed` = identifiants en échec triés ; `null` si absente.

### `portfolios/{strategy_id}.json` (M3)
Modèle `PortfolioExportFile`. Un fichier par stratégie exportée.
```json
{
  "schema_version": 1,
  "strategy_id": "lgbm_dir5",
  "kind": "model",
  "model_id": "lgbm_dir5_20261204_ab12cd",
  "inception": "2026-12-04",
  "initial_capital": 10000.0,
  "as_of": "2026-12-08",
  "cash": 7753.72,
  "equity": {
    "date":     ["2026-12-04", "2026-12-07", "2026-12-08"],
    "equity":   [10000.0, 10031.4, 9987.12],
    "drawdown": [0.0, 0.0, -0.0044]
  },
  "positions": [
    { "symbol": "AAPL", "qty": 10, "avg_cost": 220.1, "last_close": 223.34, "value": 2233.4, "weight": 0.2236 }
  ],
  "trades": [
    { "date": "2026-12-07", "symbol": "AAPL", "side": "BUY", "qty": 10, "price": 220.1, "fees": 1.0,
      "reason": "signal p=0.67", "realized_pnl": null }
  ],
  "trades_total": 1,
  "pending_orders": [
    { "decided_on": "2026-12-08", "symbol": "MSFT", "side": "BUY", "qty": 4, "reason": "signal p=0.61" }
  ],
  "events": [
    { "date": "2026-12-07", "type": "model_switch", "symbol": null, "value": null,
      "from_model_id": null, "to_model_id": "lgbm_dir5_20261204_ab12cd" }
  ],
  "events_total": 1,
  "metrics": { "total_return": -0.0013, "cagr": -0.1012, "volatility": 0.0567, "sharpe": -2.88, "sortino": -2.88,
               "max_drawdown": -0.0044, "max_drawdown_duration": 1, "calmar": -23.0, "hit_rate": null,
               "turnover": 28.06, "exposure": 0.2236, "beta": null, "alpha": null, "excess_vs_buy_hold": null }
}
```
`model_id` : champion courant de la famille (§5) pour un modèle, `null` sans champion ou pour une baseline. `as_of` à
`null` et colonnes vides avant la première séance. `equity` en colonnes de même longueur : `drawdown` = `equity /
max(equity jusqu'à t) − 1` (`backtest.metrics.drawdown_series`) ; le cash du §3 n'est pas exporté. `positions` : §3
plus `value = qty × last_close` et `weight = value / equity`, triées par symbole (part du cash = `cash / equity`).
`trades` : 250 plus récents, dans l'ordre du §3, `trades_total` = nombre total ; `events` : tous les `model_switch` et
les 100 autres événements les plus récents, dans l'ordre du §3, `events_total` = nombre total. `metrics` : toutes les
métriques de F04 R18, calculées par `backtest.metrics.compute` sur le portefeuille complet (`benchmark` = `adj_close`
du benchmark, `reference` = courbe du portefeuille `buy_hold` s'il existe, `rf` = `risk_free_rate`).

### `models.json` (M3)
Modèle `ModelsFile`. Toujours produit, `reference: null` et `families: []` sans source.
```json
{
  "schema_version": 1,
  "ranking_metric": "sharpe",
  "reference": {
    "period": ["2015-01-05", "2026-12-04"],
    "generated_at": "2026-12-07T02:03:01Z",
    "baselines": [
      { "strategy_id": "buy_hold", "type": "buy_hold", "seed": null, "random_percentile": 0.97,
        "metrics": { "total_return": 19.42, "cagr": 0.2895, "sharpe": 1.21, "max_drawdown": -0.3312 } },
      { "strategy_id": "random_s42", "type": "random_trader", "seed": 42, "random_percentile": 0.48,
        "metrics": { "total_return": 3.1, "cagr": 0.1342, "sharpe": 0.65, "max_drawdown": -0.3518 } }
    ],
    "random": {
      "p_trade": 0.1,
      "n_seeds": 100,
      "percentiles": {
        "total_return": { "p5": 1.92, "p25": 2.61, "p50": 3.05, "p75": 3.52, "p95": 4.31 },
        "cagr": { "p5": 0.1032, "p25": 0.1221, "p50": 0.1331, "p75": 0.1432, "p95": 0.1578 },
        "volatility": { "p5": 0.1702, "p25": 0.1788, "p50": 0.1841, "p75": 0.1893, "p95": 0.1975 },
        "sharpe": { "p5": 0.41, "p25": 0.58, "p50": 0.66, "p75": 0.74, "p95": 0.88 },
        "sortino": { "p5": 0.55, "p25": 0.78, "p50": 0.89, "p75": 0.99, "p95": 1.18 },
        "max_drawdown": { "p5": -0.4012, "p25": -0.3711, "p50": -0.3533, "p75": -0.3361, "p95": -0.3102 },
        "max_drawdown_duration": { "p5": 212.0, "p25": 288.0, "p50": 341.0, "p75": 402.0, "p95": 517.0 },
        "calmar": { "p5": 0.27, "p25": 0.33, "p50": 0.38, "p75": 0.42, "p95": 0.49 },
        "hit_rate": { "p5": 0.5512, "p25": 0.5701, "p50": 0.5803, "p75": 0.5902, "p95": 0.6055 },
        "turnover": { "p5": 2.41, "p25": 2.48, "p50": 2.52, "p75": 2.56, "p95": 2.63 },
        "exposure": { "p5": 0.9012, "p25": 0.9101, "p50": 0.9152, "p75": 0.9203, "p95": 0.9288 },
        "beta": { "p5": 0.95, "p25": 0.98, "p50": 1.0, "p75": 1.02, "p95": 1.05 },
        "alpha": { "p5": -0.0421, "p25": -0.0211, "p50": -0.0102, "p75": 0.0012, "p95": 0.0198 },
        "excess_vs_buy_hold": { "p5": -0.1862, "p25": -0.1673, "p50": -0.1563, "p75": -0.1462, "p95": -0.1316 }
      }
    }
  },
  "families": [
    {
      "family": "lgbm_dir5",
      "champion": null,
      "models": [
        {
          "status": "candidate",
          "promotion": { "evaluated_on": "2026-12-04", "promoted": false, "random_percentile": 0.99,
                         "common_period": null, "sharpe_common": null, "champion_sharpe_common": null,
                         "refresh": false, "failed": ["excess_vs_buy_hold"] },
          "card": {
            "schema_version": 1,
            "model_id": "lgbm_dir5_20261204_55c0e9",
            "family": "lgbm_dir5",
            "created_at": "2026-12-07T02:02:32Z",
            "session": "2026-12-04",
            "git_sha": "c78cc442c2517231f4be44551206ce067eef3ce1",
            "data_hash": "sha256:bc8233f4e5e1b140261401d7684c97e32e90b405669e5ca363aea15b68a9288d",
            "recipe_hash": "sha256:b985fe7b7550d99639671482a9c1cedc8470602c7918882cd6964fa7ea56a19c",
            "feature_set_version": 1,
            "features": ["ret_1", "ret_5"],
            "seed": 42,
            "params": { "h": 5, "threshold": 0.0, "buy_threshold": 0.55, "sell_threshold": 0.45, "max_weight": 0.15,
                        "test_months": 3, "val_months": 6,
                        "hyperparams": { "num_leaves": 31, "learning_rate": 0.05, "num_boost_round": 1000 } },
            "backtest_config": { "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
                                 "slippage_bps": 5.0, "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5 },
            "train_period": ["2021-12-07", "2026-12-04"],
            "n_iter": 16,
            "oos_period": ["2015-01-05", "2026-12-04"],
            "segments": [
              { "train_start": "2010-01-05", "train_end": "2015-01-02", "test_start": "2015-01-05",
                "test_end": "2015-04-02", "n_iter": 7 },
              { "train_start": "2021-09-02", "train_end": "2026-09-01", "test_start": "2026-09-02",
                "test_end": "2026-12-04", "n_iter": 12 }
            ],
            "metrics_oos": {
              "financial": { "total_return": 7.0168, "cagr": 0.1913, "sharpe": 1.1631, "max_drawdown": -0.2964,
                             "excess_vs_buy_hold": -0.0982 },
              "ml": { "auc": 0.498, "log_loss": 0.6888, "accuracy": 0.5581, "n_predictions": 59840,
                      "positive_rate": 0.5611 },
              "calibration": [ { "p_mean": 0.5031, "observed": 0.551, "n": 29920 },
                               { "p_mean": 0.6260, "observed": 0.5222, "n": 29920 } ]
            }
          }
        }
      ]
    }
  ]
}
```
`reference` : `baselines.json` (§8), `null` s'il est absent ; toutes ses baselines (P3), avec `random_percentile` =
`backtest.ranking.random_percentile` de leur `sharpe` dans `random.metrics.sharpe` ; `random` réduit aux percentiles
(boîtes à moustaches F09). `families` : familles de `registry.json` triées par nom ; `models` : modèles non supprimés
(`deleted: false`), par séance décroissante puis `model_id`, avec statut, `promotion` (§5) et model card complète.
`oos_equity.json` n'est pas exporté. Dans l'exemple, `features`, `segments`, `hyperparams` et `calibration` sont abrégés. Arrondis de la grille commune (métriques et calibration à 4 décimales,
`max_drawdown_duration` entier, montants de `backtest_config` à 2).

## 8. Backtests de référence — `data/backtests/baselines.json`
Produit par `th backtest random` (F05 R13–R16), commité par `weekly-train` (F10). Modèle pydantic `BaselinesFile` dans
`schemas.py`. Écrit atomiquement (`storage.atomic_write_json`) ; sérialisation déterministe (F05 R16).
```json
{
  "schema_version": 1,
  "generated_at": "2026-12-05T03:20:41Z",
  "git_sha": "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7",
  "data_hash": "sha256:6b1f…",
  "period": ["2015-01-02", "2026-12-04"],
  "config": { "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0, "slippage_bps": 5.0,
              "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5 },
  "baselines": [
    { "strategy_id": "buy_hold", "type": "buy_hold", "seed": null,
      "metrics": { "total_return": 2.41, "cagr": 0.1093, "sharpe": 0.82, "…": "…" } },
    { "strategy_id": "random_s42", "type": "random_trader", "seed": 42, "metrics": { "…": "…" } }
  ],
  "random": {
    "p_trade": 0.1,
    "seeds": [0, 1, 2],
    "metrics": { "sharpe": [0.71, 0.64, null], "cagr": [0.081, 0.074, 0.069], "…": [] },
    "percentiles": { "sharpe": { "p5": 0.41, "p25": 0.58, "p50": 0.66, "p75": 0.74, "p95": 0.88 }, "…": {} }
  }
}
```
Sémantique : `period` = `[start, end]` simulés (dates de séance) ; `config` = `BacktestConfig` utilisée ; `git_sha` comme
`manifest.json` (§7, F08 R11) ; `data_hash` = `"sha256:"` + SHA-256 hexadécimal de la concaténation, par symbole chargé
trié, de `"{SYMBOL}
"` (UTF-8) suivi des octets du fichier de prix. `baselines` : `buy_hold` toujours présent, puis
chaque baseline active de `config/strategies.yaml`, triés par `strategy_id` ; `metrics` = toutes les métriques de F04
R18 (`null` si indéfinie, R19). `random.metrics` : pour chaque métrique de F04 R18, une valeur par seed dans l'ordre
de `seeds` (`null` si indéfinie) ; `random.percentiles` : P5/P25/P50/P75/P95 (`numpy.percentile`, interpolation
linéaire) sur les valeurs non nulles, chaque percentile à `null` s'il n'y en a aucune. Aucune valeur `NaN` ni infinie.
