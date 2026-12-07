# F08 — Export des données pour le dashboard

- **Statut** : ✔️ Done (M1, 2026-11-25) — M3 : 🔍 Verifying (2026-12-07)
- **Milestone** : M1 (partiel : exigences et critères `[M1]`) puis M3 (complet : `[M3]`)
- **Dépend de** : F01, F02 (M1) ; F04–F07 pour les sections `[M3]`
- **Contrats** : `03-data-contracts.md` §7 (production) ; §1, §2, §6 (lecture) ; §3, §4, §5 (lecture, M3)
- **Principes clés** : P1 (indicateurs sur fenêtres passées), P3 (baselines toujours exportées), P5 (export validé par schéma, non commité), P6 (temps d'export), P8 (signal = confiance + modèle + performance)

## Objectif
Transformer les données du dépôt (prix bruts, rapports de run, puis signaux, portefeuilles et registre) en fichiers JSON
compacts, pré-calculés, validés par schéma et optimisés pour le navigateur, que le dashboard statique (F09) charge à la demande.

## User stories
- En tant que visiteur, j'ouvre le dashboard et la page d'accueil se charge vite, sans télécharger l'historique de chaque ticker.
- En tant que visiteur, je vois sur la fiche d'un ticker les chandeliers, SMA, Bollinger, RSI et les signaux BUY/SELL des stratégies.
- En tant qu'owner, je vois la fraîcheur des données et l'état des derniers runs sur la page Health.
- En tant qu'owner, je lance `th export` en local après un `th ingest` et j'obtiens exactement ce que la CI publiera.

## Définitions
- **`S`** : dernière séance clôturée, définie par F01 (même fonction, `now_utc` injectable).
- **Symboles exportés** : les `tickers` de l'univers et le `benchmark` qui disposent d'un fichier de prix. Les fichiers
  orphelins (symbole retiré de l'univers, conservés par F01 R1) ne sont pas exportés.
- **`data_as_of`** : la plus petite dernière date parmi les symboles exportés (vue prudente : toutes les séries sont à jour
  au moins jusqu'à cette date) ; `null` s'il n'y a aucun symbole exporté.
- **Grille d'arrondi** : prix et indicateurs de prix (OHLC, SMA, Bollinger, `last_close`, sparklines) à **4 décimales** ;
  RSI à **2 décimales** ; ratios, rendements, poids, confiances et métriques à **4 décimales** ; montants (equity, cash) à
  **2 décimales** ; volumes et quantités en **entiers**. Les flottants sont écrits sous leur représentation la plus courte.
- **Fichier source** : tout fichier lu par l'export (`data/raw/prices/*.json`, `data/runs/*.json`, puis `data/signals/*.json`,
  `data/portfolios/*.json`, `data/backtests/baselines.json`, `models/registry/**`), sous `TH_DATA_DIR` pour ce qui
  relève de `data/` et sous `TH_MODELS_DIR` pour le registre.
- **Stratégie exportée** `[M3]` : stratégie de `config/strategies.yaml` (active ou non) qui a un fichier
  `data/portfolios/{id}.json`. Un portefeuille orphelin (stratégie retirée de la config) n'est pas exporté.
  `kind = model` pour le type `ml_classifier`, `baseline` sinon.
- **`return_30d`** `[M3]` : `equity(as_of) / equity(t₀) − 1`, où `t₀` est la dernière ligne de la courbe d'equity datée
  au plus tard `as_of − 30 jours calendaires` ; `null` si le portefeuille a moins de 30 jours.
- **`sharpe_oos`** `[M3]` : Sharpe hors échantillon d'une stratégie : celui du walk-forward de la model card (§5) pour un
  modèle (le champion pour une stratégie, le `model_id` du signal pour un signal) ; celui de la période de référence
  de `baselines.json` (§8) pour une baseline ; `null` si la source manque.

## Exigences

### Commande et sortie
- **R1** `[M1]` `th export [--out DIR]` (défaut : `dashboard/public/data`) DOIT produire les fichiers du contrat §7
  disponibles au milestone courant, chacun conforme à son modèle pydantic. L'export n'effectue aucun appel réseau et ne
  modifie aucun fichier source.
- **R2** `[M1]` L'export DOIT reconstruire DIR entièrement : les fichiers sont écrits dans un dossier temporaire voisin,
  qui remplace DIR à la fin. Aucun fichier d'un export précédent ne subsiste (ex. ticker retiré de l'univers) ; en cas
  d'échec, DIR reste dans son état antérieur et le dossier temporaire est supprimé.
- **R3** `[M1]` Codes de sortie : **2** erreur de config (F00 R10) ou d'arguments ; **1** fichier source illisible ou non
  conforme à son schéma (rien n'est écrit dans DIR, chaque fichier fautif est cité sur stderr) ; **0** sinon. Un résumé
  (fichiers produits, tailles, `data_as_of`) est affiché sur stdout.
- **R4** `[M1]` Les modèles des fichiers d'export (`ManifestFile`, `TickerFile`, `OverviewFile`, `HealthFile`, puis
  `PortfolioExportFile` et `ModelsFile` en M3) DOIVENT être définis dans `schemas.py` ; `th schemas` DOIT générer les
  `schemas/*.schema.json` correspondants (synchronisation contrôlée par le test existant, F01 R17).
- **R5** `[M1]` Le dashboard DOIT disposer de types TypeScript générés depuis `schemas/*.schema.json`
  (`json-schema-to-typescript`, script `npm run gen:types` vers `dashboard/src/types/`), commités, et la CI DOIT échouer
  si leur régénération produit un diff.

### Fiche ticker
- **R6** `[M1]` `tickers/{SYMBOL}.json` DOIT être produit pour chaque symbole exporté, benchmark compris, au format
  colonnes (un tableau par colonne, tous de même longueur) : `date`, `open`, `high`, `low`, `close` (ajustés des splits,
  tels que stockés, alignés avec les chandeliers), `volume`, `sma20`, `sma50`, `sma200`, `bb_upper`, `bb_lower`, `rsi14`.
  Le milieu de Bollinger n'est pas exporté (égal à `sma20`).
- **R7** `[M1]` F08 DOIT créer `features/indicators.py` (fonctions pures, `numpy` uniquement), qui sera repris et étendu
  par F03 : `sma(x, n)` ; `bollinger(x, n=20, k=2)` avec écart-type de population (`ddof=0`) ; `rsi_wilder(x, n=14)`
  (première moyenne = moyenne simple des `n` premières variations, puis lissage de Wilder ; perte moyenne nulle → 100 ;
  gain et perte moyens nuls → 50). Les indicateurs sont calculés sur `close`.
- **R8** `[M1]` Un indicateur à l'index `t` NE DOIT dépendre que des valeurs d'index `<= t` (fenêtres glissantes passées,
  P1). Tant que la fenêtre est incomplète (warm-up), la valeur est `null` ; aucune valeur `NaN` ou infinie n'est écrite.
- **R9** `[M1]` `tickers/{SYMBOL}.json` DOIT contenir `markers` : les signaux **BUY** et **SELL** de ce symbole lus dans
  `data/signals/{YYYY-MM-DD}.json` (hors `latest.json`), chacun avec `date`, `strategy_id`, `action`, `confidence`, triés
  par date puis `strategy_id`. Les HOLD sont exclus. Sans dossier `data/signals/` (M1), `markers` est une liste vide.

### Accueil, manifest, santé
- **R10** `[M1]` `overview.json` DOIT contenir, pour chaque symbole exporté, `last_close`, `change_1d` (rendement simple
  de la dernière séance, `null` si une seule barre) et `spark` (les 60 dernières clôtures au plus), afin que la page
  Overview ne charge aucun fichier `tickers/*`. Il contient aussi `leaderboard`, `latest_signals` et `kpis` (R16).
- **R11** `[M1]` `manifest.json` DOIT contenir `schema_version`, `generated_at` (UTC ISO-8601, horloge injectable),
  `data_as_of`, `git_sha` (`TH_GIT_SHA` s'il est défini, sinon `git rev-parse HEAD`, sinon `GITHUB_SHA`, sinon `null` ;
  ordre modifié le 2026-11-25 par F10 Q6 : en CI, `GITHUB_SHA` désigne le commit déclencheur, pas le commit de données
  déployé), `currency`,
  `benchmark`, `tickers` (symbole, nom, secteur — pour le benchmark, nom = symbole et secteur `null` —,
  `benchmark: bool`, première et dernière date), `strategies` (vide en M1)
  et `files` : pour chaque autre fichier produit, `path` relatif à DIR, `sha256` (16 premiers caractères hexadécimaux du
  hash des octets) et `bytes`, triés par `path`. Le front ajoute `?v=<sha256>` aux URL (cache-busting).
- **R12** `[M1]` `health.json` DOIT contenir :
  - `last_session` : `S` au moment de l'export ;
  - `tickers` : pour chaque symbole de l'univers et le benchmark, `last_date`, `sessions_behind` (séances NYSE entre
    `last_date` et `S`) et `stale` (même définition que F02 : `last_date < S − 3 séances`) ; sans fichier de prix,
    `last_date` et `sessions_behind` valent `null` et `stale` vaut `true` ;
  - `runs` : les 10 rapports `data/runs/*.json` les plus récents (par `session_date` décroissante), résumés par section
    à partir de la **dernière** exécution de chaque section : `ingest` (`exit_code`, nombre de tickers `ok`, `unchanged`,
    `failed`, symboles avec `history_rewritten`) et `validate` (`exit_code`, nombre de violations et d'avertissements),
    `null` pour une section absente ;
  - `quality_warnings` : les avertissements de la dernière exécution `validate` du rapport le plus récent qui en a une,
    limités à 100, avec `quality_warnings_truncated` (nombre d'avertissements omis) ;
  - `[M3]` dans chaque élément de `runs`, `paper` : résumé de la dernière exécution `paper` du rapport (`exit_code`,
    `signal_date`, `signals_written`, nombre de stratégies par statut, identifiants en échec), `null` si absente
    (pré-requis F09 R22).

### Sections dépendant de features ultérieures
- **R13** `[M1]` QUAND les fichiers source d'une section n'existent pas (`data/signals/`, `data/portfolios/`,
  `models/registry/` absents), l'export DOIT produire cette section vide (listes vides, `null` pour les valeurs uniques)
  et réussir. QUAND un fichier source existe mais est illisible ou non conforme à son schéma, l'export DOIT échouer (R3)
  plutôt que masquer l'erreur (P5).

### Format
- **R14** `[M1]` Tous les nombres DOIVENT respecter la grille d'arrondi ; le JSON DOIT être minifié (séparateurs `,` et `:`,
  sans espace hors des chaînes), en UTF-8, avec un champ `schema_version` dans chaque fichier.
- **R15** `[M1]` À fichiers source, horloge et `git_sha` identiques, deux exports DOIVENT produire des fichiers identiques
  octet pour octet (aucun ordre dépendant d'un dictionnaire ou du système de fichiers).

### Compléments M3
- **R16** `[M3]` `overview.json` DOIT contenir `leaderboard` (une ligne par stratégie ayant un portefeuille : `strategy_id`,
  `kind` ∈ {`baseline`, `model`}, `equity`, `return_30d`, `sharpe_oos`, `random_percentile`), `latest_signals` (contenu de
  `data/signals/latest.json`, chaque signal portant son `model_id` (§4, F07) enrichi du `sharpe_oos` de ce modèle) et `kpis`
  (`best_strategy_30d` : plus grand `return_30d`, baselines comprises, égalité départagée par le plus petit
  `strategy_id`, `null` si aucun). Une ligne par stratégie exportée ; `equity` = dernière equity (`null` avant la
  première séance) ; `sharpe_oos` (Définitions) et `random_percentile` du champion (`promotion`) pour un modèle, de la
  baseline (`backtest.ranking` sur la distribution de `baselines.json`) pour une baseline. Les baselines présentes (`buy_hold`, `buy_hold_spy`, `random_s42`, `sma_cross`) DOIVENT toujours
  figurer dans `leaderboard` et dans `models.json` (P3). Le manifest liste les stratégies (`id`, `kind`, `model_id` du
  champion pour une famille ML, `sharpe_oos`), ce qui permet au front d'afficher modèle et performance de chaque marqueur (P8).
- **R17** `[M3]` `portfolios/{strategy_id}.json` DOIT contenir la courbe d'equity, la courbe de drawdown, les positions,
  les trades, les événements `model_switch` et les métriques live calculées par `backtest/metrics.py` (aucun calcul de
  métrique dupliqué dans `export/`, drawdown compris). Pour tenir la taille cible, seuls les **250 trades les plus
  récents** sont exportés (`trades_total` = nombre total), ainsi que **tous les `model_switch` et les 100 autres
  événements les plus récents** (`events_total`) ; la colonne `cash` de la courbe n'est pas exportée.
- **R18** `[M3]` `models.json` DOIT contenir les model cards (contrat §5), les métriques OOS, la distribution des random
  traders (percentiles 5/25/50/75/95 par métrique, F05 R13–R14) et les courbes de calibration par décile (F06 R4).
  Seuls les modèles non supprimés du registre sont exportés (model card complète du §5) ; `oos_equity.json` ne l'est
  pas. `models.json` est toujours produit, vide (`reference: null`, `families: []`) sans source.

### Performance
- **R19** `[M1]` Pour 20 tickers × 15 ans (≈ 3 780 séances), l'export DOIT durer moins de 30 s et chaque fichier DOIT
  respecter la taille cible du contrat §7.

## Critères d'acceptation

### M1
- [x] Dépôt avec seulement des prix et des rapports de run (fixtures) : `th export` → code 0, fichiers `manifest`,
  `overview`, `health`, `tickers/*` (benchmark compris) produits ; `markers`, `leaderboard`, `latest_signals`,
  `strategies` vides ; aucun fichier `portfolios/` ni `models.json` requis. (R1, R6, R13) — Preuve : `test_dashboard.py::test_prices_only_repo_exports_m1_files` (M1 : 6 fichiers ; depuis M3 : 7 fichiers, `models.json` vide toujours produit (Q13), sections M3 vides, pas de `portfolios/`), `test_cli_export.py::test_exports_to_default_out` ; réel : T24.
- [x] Chaque fichier produit est validé par son modèle pydantic **et** par son JSON Schema (`jsonschema`, Draft 2020-12) ;
  `schemas/` est synchronisé (`test_generated_schemas_match_committed`). (R1, R4) — Preuve : `test_schemas.py::test_export_outputs_match_json_schemas` (7 fichiers d'un export validés par `jsonschema` Draft 2020-12), `::test_json_schema_detects_contract_violation`, `::test_generated_schemas_match_committed`, `::test_no_stale_committed_schema` ; modèles pydantic appliqués à la construction (`build.py`).
- [x] `npm run gen:types` ne produit aucun diff et `npm run typecheck` passe avec les types générés. (R5) — Preuve : `npm run gen:types` puis `test -z "$(git status --porcelain -- src/types)"` OK, `npm run typecheck` OK (vérification) ; étape CI `Types générés à jour` (`test_repo_hygiene.py::test_ci_dashboard_job_checks_generated_types`).
- [x] Un fichier `tickers/OLD.json` présent dans `--out` a disparu après l'export ; une exception simulée en cours
  d'export laisse `--out` identique et ne laisse pas de dossier temporaire. (R2) — Preuve : `test_dashboard.py::test_replace_dir_removes_stale_files`, `::test_failure_during_write_keeps_previous_export`, `::test_no_temp_dir_left_after_failure`, `::test_failure_after_move_restores_previous_export`.
- [x] Un fichier de prix corrompu → code 1, fichier cité sur stderr, `--out` inchangé ; erreur de config ou argument
  invalide → code 2 ; `--out` personnalisé et `TH_DATA_DIR` respectés. (R3) — Preuve : `test_cli_export.py::test_corrupted_price_file_exits_1_and_names_file`, `::test_all_bad_sources_listed`, `::test_config_error_exits_2`, `::test_dangerous_out_exits_2[data|.|config]`, `::test_custom_out_and_data_dir`.
- [x] SMA20/50/200, Bollinger(20, 2) et RSI14 comparés à des valeurs de référence calculées à la main / au tableur sur une
  fixture, à 1e-4 près ; série plate → RSI 50 ; série strictement croissante → RSI 100. (R7) — Preuve : `test_indicators.py::test_sma_reference_values[5|20]`, `::test_bollinger_reference_values`, `::test_rsi_reference_values` (fixture `indicators_reference.json` calculée sans numpy, en fractions exactes), `::test_rsi_flat_series_is_50`, `::test_rsi_strictly_increasing_is_100` ; SMA50/200 et application à l'export : `test_build.py::test_ticker_indicators_match_functions_and_are_rounded`.
- [x] Le nombre de `null` de warm-up est exact (19, 49, 199, 19, 14) ; un ticker de moins de 200 barres a `sma200`
  entièrement `null` ; aucun `NaN` dans la sortie. (R8, R14) — Preuve : `test_indicators.py::test_warmup_lengths[sma20|sma50|sma200|bb_upper|bb_lower|rsi14]`, `test_build.py::test_short_history_sma200_all_null`, `::test_no_nan_in_output`, `::test_render_refuses_nan`, `test_schemas.py::test_export_floats_reject_nan`.
- [x] Test de propriété (hypothesis) : pour tout `t`, les indicateurs à `t` calculés sur la série tronquée à `t` sont égaux
  à ceux calculés sur la série complète. (R8) — Preuve : `test_indicators.py::test_no_lookahead` (6 indicateurs, séries de 2 à 400 valeurs) ; efficacité vérifiée par mutation (look-ahead injecté dans `sma` puis `rsi_wilder` → échec, T4) ; garde-fou `::test_lookahead_detector_catches_centered_window`.
- [x] Avec une fixture `data/signals/` (HOLD le 2026-11-19, BUY le 2026-11-20, SELL le 2026-11-23 sur AAPL),
  `tickers/AAPL.json` contient exactement les marqueurs BUY et SELL aux bonnes dates avec leur confiance. (R9) — Preuve : `test_dashboard.py::test_signals_fixture_markers_on_aapl` (BUY 20/11 à 0,67, SELL 23/11 à 0,38, HOLD exclu), `test_build.py::test_markers_buy_sell_only_sorted`. Date du HOLD corrigée à la vérification (le 2026-11-21 initial est un samedi).
- [x] `overview.json` contient `spark` de 60 valeurs (moins pour un historique court) et `change_1d` correct. (R10) — Preuve : `test_build.py::test_overview_spark_60_values`, `::test_overview_short_history_spark`, `::test_change_1d`, `::test_change_1d_null_single_bar`.
- [x] Le `sha256` et les `bytes` de chaque fichier du manifest correspondent aux fichiers réels ; `git_sha` vaut
  `GITHUB_SHA` s'il est défini et `null` hors dépôt git ; `data_as_of` vaut la date du symbole le plus en retard. (R11) — Preuve : `test_dashboard.py::test_manifest_hashes_match_written_files`, `test_build.py::test_manifest_hashes_match_files`, `test_dashboard.py::test_git_sha_from_env`, `::test_git_sha_from_git_repo`, `::test_git_sha_null_outside_git`, `test_build.py::test_data_as_of_is_min_last_date` ; réel : empreintes vérifiées dans le navigateur (T24).
- [x] `health.json` : symbole de l'univers sans fichier → `last_date: null`, absent de `tickers/` et du manifest ;
  ticker à `S − 4 séances` → `stale: true` (`now_utc` injecté) ; 12 rapports → 10 résumés, triés ; 150 avertissements →
  100 conservés, `quality_warnings_truncated: 50`. (R12) — Preuve : `test_build.py::test_health_missing_file_ticker`, `test_dashboard.py::test_missing_universe_file_skipped`, `test_build.py::test_manifest_skips_symbols_without_prices`, `::test_health_stale_boundary[S-3→false|S-4→true]`, `::test_health_keeps_10_most_recent_runs_sorted`, `::test_health_quality_warnings_truncated_at_100`.
- [x] Un fichier orphelin de `data/raw/prices/` n'est pas exporté. (Définitions) — Preuve : `test_dashboard.py::test_orphan_price_file_not_read` (orphelin valide et orphelin corrompu ignorés).
- [x] Aucun flottant ne dépasse les décimales de sa catégorie (NVDA 2010 à ~0,1 $ garde 4 décimales) ; aucun espace hors
  des chaînes. (R14) — Preuve : `test_build.py::test_rounding_grid` (efficacité vérifiée par mutation : RSI à 4 décimales → échec, T18), `::test_low_priced_ticker_keeps_four_decimals` (cours vers 0,12 $), `::test_every_file_is_minified_utf8`, `::test_render_is_minified_utf8`.
- [x] Deux exports sur les mêmes fixtures avec horloge et `git_sha` figés → fichiers identiques (SHA-256). (R15) — Preuve : `test_dashboard.py::test_two_exports_identical_bytes` ; réel : deux exports ne diffèrent que par `generated_at` (T24).
- [x] Fixture synthétique seedée de 20 tickers × 15 ans : chaque fichier sous sa taille cible, export < 30 s. (R19) — Preuve : `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration` (3 770 séances, prix à 4 décimales : `tickers/` ≤ 425,2 Ko, export 1,0 s, T20) ; réel : 4 250 séances, `tickers/` ≤ 412,8 Ko, 4,9 s (T24).
- [x] `git_sha` vaut `TH_GIT_SHA` s'il est défini, sinon `git rev-parse HEAD` même si `GITHUB_SHA` est défini, sinon
  `GITHUB_SHA`, sinon `null`. (R11, modifié par F10 Q6 ; implémenté et vérifié dans F10) — Preuve :
  `test_dashboard.py::test_git_sha_th_git_sha_first`, `::test_git_sha_repo_head_before_github_sha`,
  `::test_git_sha_github_sha_fallback_outside_git` (F10 T1) ; réel : manifest publié au SHA du commit déployé (F10).
- [x] Aucun fichier source modifié (empreintes identiques) et aucun appel réseau (`pytest-socket`). (R1) — Preuve : `test_dashboard.py::test_sources_untouched` (SHA-256 de `data/` avant/après) ; `--disable-socket` dans `addopts`, `test_repo_hygiene.py::test_network_is_blocked` ; réel : sources identiques avant/après (T24).

### M3
- [x] Avec portefeuilles, signaux et registre en fixtures : `leaderboard` contient toutes les baselines présentes,
  `latest_signals` porte `model_id` et `sharpe_oos`, le manifest liste les stratégies. (R16) — Preuve : `test_dashboard.py::test_m3_fixture_export` (fixture `tests/fixtures/export/m3/` : 4 baselines + `lgbm_dir5`, signaux ML avec `model_id` du champion et `sharpe_oos` 0,8123, signaux de baseline avec le Sharpe de référence, manifest identique au leaderboard), `test_build.py::test_leaderboard_contains_all_baselines`, `::test_latest_signals_carry_model_and_perf`, `::test_baseline_signal_sharpe_from_reference`, `::test_manifest_strategies_match_leaderboard`, `::test_best_strategy_30d_tie_and_null` ; réel : T41 (4 baselines, `lgbm_dir5` sans champion, 101 signaux).
- [x] `portfolios/{id}.json` : drawdown et métriques identiques à `backtest/metrics.py` sur la même courbe ; événements
  `model_switch` présents ; 300 trades → 250 plus récents et `trades_total: 300`. (R17) — Preuve : `test_build.py::test_portfolio_metrics_equal_backtest_metrics`, `::test_portfolio_drawdown_equals_metrics_series` (`metrics.drawdown_series`, `test_metrics.py::test_drawdown_series_min_is_max_drawdown`), `::test_events_keep_all_model_switch`, `::test_trades_truncated_to_250_most_recent` (300 → 250, `trades_total: 300`), `::test_export_computes_no_metric` (P2) ; `test_dashboard.py::test_m3_fixture_export` (`model_switch` du 2026-10-30 exporté, `min(drawdown) == max_drawdown`).
- [x] `models.json` contient model cards, distribution des random traders et calibration, valide son schéma. (R18) — Preuve : `test_build.py::test_models_contains_cards_distribution_and_calibration`, `::test_models_reference_has_all_baselines`, `::test_models_skips_deleted` ; `test_schemas.py::test_export_outputs_match_json_schemas[m3]` (`jsonschema` Draft 2020-12 sur portefeuilles et `models.json`), `::test_models_file_empty_valid` ; `test_dashboard.py::test_m3_fixture_export` (modèle supprimé absent, 20 random traders, calibration) ; réel : T41 (card `lgbm_dir5_20261204_55c0e9` non promue).
- [x] `health.json` : `runs[].paper` résume la dernière exécution `paper` de chaque rapport, `null` sans section. (R12) — Preuve : `test_build.py::test_health_summarises_last_paper_execution`, `::test_health_paper_null_when_absent`, `::test_health_paper_without_signal_date` ; `test_schemas.py::test_health_run_paper_optional_null` ; réel : T41 (`runs[0].paper` : `created: 5`, `null` pour le run antérieur).
- [x] Un portefeuille orphelin n'est pas exporté ; un portefeuille, un registre ou une model card invalide → code 1. (R13) — Preuve : `test_dashboard.py::test_orphan_portfolio_not_read` (orphelin corrompu ignoré), `test_build.py::test_orphan_portfolio_ignored`, `test_dashboard.py::test_invalid_portfolio_fails`, `::test_invalid_registry_fails`, `::test_missing_card_of_live_model_fails`, `::test_card_model_id_must_match_folder`, `::test_all_m3_problems_listed_once` (`ExportSourceError`, rien n'est écrit) ; code 1 : `test_cli_export.py::test_invalid_registry_exits_1` (même chemin `ExportSourceError` → code 1 que `::test_corrupted_price_file_exits_1_and_names_file`), `::test_models_dir_env_respected`.
- [x] Fixture 20 tickers × 15 ans avec portefeuilles et modèles : tailles cibles respectées. (R19) — Preuve : `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration` (5 portefeuilles simulés par le moteur, random trader ≈ 7 250 trades, 6 cards de 48 segments : `portfolios/` ≤ 141 Ko, `models.json` 46 Ko, export 1,5 s à la vérification), `test_synthetic.py::test_synthetic_portfolio_valid`, `::test_synthetic_model_card_valid` ; réel : T41 (30 fichiers, ≈ 7,3 s).

## Hors périmètre
- Rendu et logique d'affichage (F09) ; déclenchement en CI et déploiement (F10).
- Export incrémental : l'export recalcule tout à chaque run (une réécriture d'historique F01 R4 est donc prise en compte
  sans traitement particulier).
- Marqueurs issus des backtests historiques : seuls les signaux live sont marqués (les trades figurent dans `portfolios/`).
- Affichage d'un échec de `th validate` sur le site : F10 ne déploie pas dans ce cas et le rapport n'est pas commité,
  donc `health.json` ne le montre pas (il est visible dans l'artefact du workflow).
- Re-validation des règles qualité F02 : l'export ne vérifie que la conformité au schéma.

## Dépendances introduites (à justifier dans `plan.md`)
- `numpy` déclaré en dépendance directe (aujourd'hui transitive via pandas) pour `features/indicators.py`.
- `json-schema-to-typescript` (devDependency du dashboard) pour R5.

## Pré-requis de contrat pour M3 (à régler dans les specs concernées avant l'implémentation M3)
- §3 / F07 : ajouter au portefeuille les événements `model_switch` et `pending_orders` — réglé : contrat §3 (F04, revue F07 du 2026-12-06).
- §4 / §7 / F07 : `model_id` porté par chaque signal, `confidence` facultative des signaux et des marqueurs (`null` pour une baseline) — réglé par F07 (R10, R17), qui adapte aussi le marqueur M1 ; section `paper` du rapport de run définie en §6 (F07 R14).
- §5 / F06 : stocker la calibration par décile (F06 R4) dans `model_card.json` — réglé : `metrics_oos.calibration`, contrat §5 (revue F06 du 2026-12-05) ; `random_percentile` des modèles dans `registry.json` (`promotion`).
- F05 R13–R14 : emplacement et format de la distribution des random traders — réglé : `data/backtests/baselines.json`, contrat §8 (revue F05 du 2026-12-05).
- §7 : détailler les formats `portfolios/{strategy_id}.json` et `models.json` — réglé : contrat §7 (plan M3 validé le 2026-12-07).

## Décisions (2026-11-24, à valider avec la spec)
- **Q1** Indicateurs en M1 : F08 crée `features/indicators.py` (SMA, Bollinger, RSI) en `numpy` pur ; F03 le reprend et
  l'étend, sans duplication (R7).
- **Q2** Marqueurs : signaux live BUY/SELL uniquement, lus dans `data/signals/` ; HOLD exclus (R9).
- **Q3** Arrondi : grille des Définitions ; 4 décimales pour les prix car les cours anciens ajustés des splits peuvent
  valoir moins de 1 $ (R14).
- **Q4** `data_as_of` = minimum des dernières dates des symboles exportés (Définitions).
- **Q5** `health.json` : 10 derniers rapports, 100 avertissements au plus ; `overview.json` : sparklines de 60 clôtures (R10, R12).
- **Q6** Fichier source absent → section vide ; fichier source invalide → échec en code 1 (R3, R13).
- **Q7** Une seule spec, exigences et critères étiquetés `[M1]`/`[M3]` ; statut « ✔️ Done (M1) » possible avant M3.
- **Q8** Les trous de contrat M3 (§3, §5, F05) sont listés comme pré-requis, pas résolus dans F08.
- **Q9** Génération des types TS portée par F08 (le contrat et son critère d'acceptation lui appartiennent) (R5).

## Décisions M3 (2026-12-07, plan M3)
- **Q10** `return_30d` sur 30 jours calendaires, `null` si le portefeuille a moins de 30 jours (Définitions).
- **Q11** `health.json` résume la section `paper` des rapports (R12, pré-requis F09 R22).
- **Q12** Troncatures de `portfolios/*` : 250 trades, tous les `model_switch` et 100 autres événements ; pas de
  colonne `cash` (R17).
- **Q13** `models.json` toujours produit, vide sans source (R18).
- **Q14** `sharpe_oos` d'un signal de baseline = Sharpe de référence de `baselines.json` (P8).
- **Q15** Stratégies exportées : dans la config et ayant un portefeuille (Définitions).
- **Q16** Model cards : modèles non supprimés seulement, card complète ; `oos_equity.json` non exporté (R18).

## Questions ouvertes
Aucune (M1 et M3).
