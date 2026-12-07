# Tâches — F08 Export des données pour le dashboard (M1)

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> **Portée M1** (décision 7 du plan) : T1–T24. **M3** (plan M3 validé le 2026-12-07) : T25–T41, en fin de fichier.
> Toutes les tâches tournent sous `--disable-socket`. Seule T24 fait un appel réseau, manuel et hors `pytest`.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest` sortent en 0.
> « Qualité dashboard verte » = `npm run lint && npm run typecheck && npm run build && npm run check:dist` sortent en 0 (dans `dashboard/`).

## Dépendances

- [x] **T1** Dépendances Python : `numpy` direct, `hypothesis` et `jsonschema` en dev — R7, R8, R1
  - Tests : `tests/test_repo_hygiene.py::test_provider_packages_importable` étendu à `numpy`, `hypothesis`, `jsonschema`
    (paramètres ajoutés, test existant).
  - Fichiers : `pyproject.toml` (`numpy>=2.5` dans `dependencies` ; `hypothesis`, `jsonschema` dans le groupe `dev`), `uv.lock`.
  - Fini quand : `uv lock --check` et `uv sync --locked` sortent en 0 ; aucun nouveau paquet de production installé
    (numpy était déjà présent via pandas) ; qualité verte.

## Indicateurs (`features/indicators.py`, pur)

- [x] **T2** `sma` et `bollinger` — R7, R8
  - Préalable : créer `tests/fixtures/export/indicators_reference.json` : une série de 30 clôtures et les valeurs attendues de
    SMA(5), SMA(20), Bollinger(20, 2) haut/bas avec écart-type de population, calculées **indépendamment** du code (tableur
    ou calcul à la main), avec la méthode notée dans le fichier.
  - Tests : `tests/features/test_indicators.py::test_sma_reference_values`, `::test_bollinger_reference_values` (1e-4),
    `::test_bollinger_population_std` (série où ddof=0 et ddof=1 diffèrent nettement), `::test_sma_warmup_is_nan` (n−1 `NaN`),
    `::test_short_series_all_nan` (longueur < n), `::test_invalid_window_raises` (n = 0, n < 0).
  - Fichiers : `src/tradinghelper/features/__init__.py`, `src/tradinghelper/features/indicators.py` (`FloatArray`, `sma`,
    `bollinger`), `tests/features/__init__.py` si nécessaire, `tests/features/test_indicators.py`.
  - Fini quand : tests verts ; `indicators.py` n'importe que `numpy` et la bibliothèque standard
    (`tests/test_repo_hygiene.py::test_indicators_module_is_pure`, ajouté : ni `pandas`, ni `os`, ni `pathlib`, ni `tradinghelper.data`) ; qualité verte.

- [x] **T3** `rsi_wilder` — R7, R8
  - Tests : `test_indicators.py::test_rsi_reference_values` (valeurs RSI(14) ajoutées à la fixture de T2, calculées au
    tableur selon Wilder), `::test_rsi_warmup_is_14_nan`, `::test_rsi_flat_series_is_50`, `::test_rsi_strictly_increasing_is_100`,
    `::test_rsi_strictly_decreasing_is_0`, `::test_rsi_bounds` (toutes les valeurs dans [0, 100]).
  - Fichiers : `src/tradinghelper/features/indicators.py` (`rsi_wilder`), `tests/features/test_indicators.py`, fixture.
  - Fini quand : tests verts ; qualité verte.

- [x] **T4** Propriété anti-look-ahead et warm-up des indicateurs exportés — R8
  - Tests : `test_indicators.py::test_no_lookahead` (hypothesis : série de prix positifs de longueur 1–400, `t` quelconque ;
    pour SMA20/50/200, Bollinger et RSI14, la valeur à `t` calculée sur `x[:t+1]` est égale, `NaN` compris, à celle calculée
    sur `x`), `::test_warmup_lengths[sma20=19|sma50=49|sma200=199|bb=19|rsi14=14]`.
  - Fichiers : `tests/features/test_indicators.py`.
  - Fini quand : tests verts (profil hypothesis par défaut, sans `deadline` dépassée) ; qualité verte.

## Contrats (`schemas.py`)

- [x] **T5** [P] `Signal` et `SignalsFile` (contrat §4) — R4, R9
  - Tests : `tests/test_schemas.py::test_signals_file_contract_example_valid` (exemple du §4), `::test_signals_file_rules[...]`,
    paramétré sur : `action` hors {BUY, HOLD, SELL}, `confidence` > 1 ou < 0, `target_weight` < 0, `horizon_days` = 0,
    clé inconnue, `schema_version: 2` → refusés ; `explanation` absente → acceptée.
  - Fichiers : `src/tradinghelper/schemas.py` (`Action`, `FeatureContribution`, `Signal`, `SignalsFile`), `tests/test_schemas.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T6** Modèles `TickerFile` et `OverviewFile` — R4, R6, R10, R14
  - Tests : `test_schemas.py::test_ticker_file_contract_example_valid` (exemple du §7), `::test_ticker_series_lengths_must_match`,
    `::test_export_floats_reject_nan` (`NaN` et `Infinity` dans une colonne de prix, un indicateur, `change_1d` → refusés),
    `::test_marker_action_buy_or_sell_only` (HOLD refusé), `::test_overview_contract_example_valid`,
    `::test_overview_spark_max_60`, `::test_export_signal_extends_signal` (`model_id`, `sharpe_oos`).
  - Fichiers : `src/tradinghelper/schemas.py` (`Num`, `ExportMarker`, `TickerSeries`, `TickerFile`, `OverviewTicker`,
    `LeaderboardRow`, `ExportSignal`, `Kpis`, `OverviewFile`), `tests/test_schemas.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T7** Modèles `ManifestFile` et `HealthFile` — R4, R11, R12
  - Tests : `test_schemas.py::test_manifest_contract_example_valid`, `::test_manifest_files_sorted_and_unique`,
    `::test_manifest_sha256_16_hex`, `::test_manifest_git_sha_pattern_or_null`, `::test_health_contract_example_valid`,
    `::test_health_ticker_without_file_must_be_stale`, `::test_health_run_validate_alias_roundtrip` (clé JSON `validate`,
    jamais `validate_`, sans `UserWarning` de pydantic), `::test_health_limits` (11 runs, 101 avertissements → refusés).
  - Fichiers : `src/tradinghelper/schemas.py` (`ManifestTicker`, `ManifestStrategy`, `ManifestEntry`, `ManifestFile`,
    `HealthTicker`, `HealthIngest`, `HealthValidate`, `HealthRun`, `HealthFile`), `tests/test_schemas.py`.
  - Fini quand : tests verts ; `pytest -W error::UserWarning tests/test_schemas.py` vert ; qualité verte.

- [x] **T8** Génération des JSON Schemas — R4
  - Tests : `test_schemas.py::test_generated_schemas_match_committed` (existant, couvre les nouveaux fichiers),
    `::test_schema_models_include_export_and_signals` (noms `signals`, `export_manifest`, `export_ticker`,
    `export_overview`, `export_health`).
  - Fichiers : `src/tradinghelper/schemas.py` (`SCHEMA_MODELS`), `schemas/*.schema.json` (régénérés par `uv run th schemas`).
  - Fini quand : `uv run th schemas` écrit 7 fichiers ; un 2e lancement ne produit aucun diff ; qualité verte.

## Construction pure (`export/build.py`)

- [x] **T9** Rendu minifié, empreinte et arrondi — R14, R15
  - Tests : `tests/export/test_build.py::test_render_is_minified_utf8` (aucun espace hors chaînes, `é` non échappé),
    `::test_render_refuses_nan`, `::test_render_uses_json_aliases` (`validate`), `::test_digest_is_16_hex_of_sha256`,
    `::test_rounded_nan_to_none`, `::test_rounded_decimals[4|2]`, `::test_rounded_returns_python_floats`.
  - Fichiers : `src/tradinghelper/export/__init__.py`, `src/tradinghelper/export/build.py` (constantes d'arrondi, `rounded`,
    `render`, `digest`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; `build.py` ne fait aucune E/S
    (`tests/test_repo_hygiene.py::test_build_module_is_pure`, ajouté : ni `os`, `pathlib`, `shutil`, `tempfile`,
    `tradinghelper.data.storage`, ni appel à `open`) ; qualité verte.

- [x] **T10** Fiche ticker et marqueurs — R6, R8, R9, R14
  - Tests : `test_build.py::test_ticker_columns_and_lengths` (colonnes du §7, sans `adj_close` ni milieu de Bollinger),
    `::test_ticker_ohlcv_copied_from_bars`, `::test_ticker_indicators_rounded` (prix 4, RSI 2),
    `::test_short_history_sma200_all_null`, `::test_no_nan_in_output`, `::test_markers_buy_sell_only_sorted`
    (HOLD exclu ; tri date puis `strategy_id`), `::test_markers_ignore_unexported_symbols`, `::test_markers_date_from_file`.
  - Fichiers : `src/tradinghelper/export/build.py` (`build_ticker`, `collect_markers`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T11** Accueil et `data_as_of` — R10, R11
  - Tests : `test_build.py::test_overview_spark_60_values`, `::test_overview_short_history_spark`, `::test_change_1d`,
    `::test_change_1d_null_single_bar`, `::test_overview_m1_sections_empty` (`leaderboard`, `latest_signals` vides,
    `kpis.best_strategy_30d` nul), `::test_data_as_of_is_min_last_date`, `::test_data_as_of_null_without_files`.
  - Fichiers : `src/tradinghelper/export/build.py` (`compute_data_as_of`, `build_overview`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T12** Santé — R12
  - Tests : `test_build.py::test_health_missing_file_ticker` (`last_date` et `sessions_behind` nuls, `stale: true`),
    `::test_health_sessions_behind` (jour férié et demi-séance comptés correctement), `::test_health_stale_boundary[S-3→false|S-4→true]`,
    `::test_health_keeps_10_most_recent_runs_sorted` (12 rapports), `::test_health_summarises_last_execution_of_each_section`
    (2 exécutions `ingest` : seule la dernière compte ; section absente → `null`), `::test_health_history_rewritten_symbols`,
    `::test_health_quality_warnings_from_latest_validate` (le rapport le plus récent sans `validate` est sauté),
    `::test_health_quality_warnings_truncated_at_100` (150 → 100 et `truncated: 50`), `::test_health_last_session_is_s`.
  - Fichiers : `src/tradinghelper/export/build.py` (`build_health`, réutilise `quality.STALE_SESSIONS`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T13** Manifest — R11
  - Tests : `test_build.py::test_manifest_hashes_match_files`, `::test_manifest_excludes_itself`, `::test_manifest_files_sorted`,
    `::test_manifest_tickers_order_and_dates` (ordre de `universe_targets`, première et dernière date),
    `::test_benchmark_meta_name_symbol_sector_null`, `::test_benchmark_also_in_universe_keeps_name`,
    `::test_manifest_strategies_empty_in_m1`, `::test_manifest_generated_at_and_git_sha_passthrough`.
  - Fichiers : `src/tradinghelper/export/build.py` (`SymbolMeta`, `build_manifest`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

## Orchestration (`export/dashboard.py`)

- [x] **T14** [P] Générateur de données synthétiques pour les tests — R19
  - Tests : `tests/test_synthetic.py::test_generated_files_are_valid_prices` (`PricesFile.model_validate` et
    `quality.check_rows` sans violation), `::test_same_seed_same_bytes`, `::test_dates_are_nyse_sessions`.
  - Fichiers : `tests/synthetic.py` (`write_synthetic_prices(dir, symbols, sessions, rng)` : marche aléatoire géométrique
    seedée, OHLC cohérents, prix à 4 décimales, sérialisation canonique via `storage.dumps_prices`), `tests/test_synthetic.py`.
  - Fini quand : tests verts ; génération de 21 × 3 780 barres < 5 s ; qualité verte.

- [x] **T15** Lecture des sources — R13, R3
  - Préalable : fixtures `tests/fixtures/export/signals/` (HOLD le 2026-11-19, BUY le 2026-11-20, SELL le 2026-11-23
    sur AAPL, plus `latest.json`) et `tests/fixtures/export/runs/` (rapports valides).
  - Tests : `tests/export/test_dashboard.py::test_read_sources_prices_only` (pas de `runs/` ni `signals/` → listes vides),
    `::test_orphan_price_file_not_read`, `::test_missing_universe_file_skipped`, `::test_latest_json_not_read_as_dated_signals`,
    `::test_non_matching_filenames_ignored`, `::test_only_10_most_recent_reports_read` (un 11e corrompu est ignoré),
    `::test_invalid_sources_all_listed` (prix corrompu + signal invalide + rapport récent invalide → une seule
    `ExportSourceError` avec 3 problèmes).
  - Fichiers : `src/tradinghelper/export/dashboard.py` (`SourceProblem`, `ExportSourceError`, `Sources`, `read_sources`),
    fixtures, `tests/export/test_dashboard.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T16** Garde-fou sur `--out` et remplacement du dossier — R2, R3
  - Tests : `test_dashboard.py::test_check_target_refuses[repo_root|parent_of_repo|data_root|parent_of_data_root|non_empty_without_manifest]`,
    `::test_check_target_accepts[missing_dir|empty_dir|previous_export]`, `::test_replace_dir_removes_stale_files`,
    `::test_replace_dir_creates_parent_and_subdirs` (`tickers/`), `::test_failure_during_write_keeps_previous_export`
    (écriture qui lève au 3e fichier), `::test_no_temp_dir_left_after_failure`,
    `::test_failure_after_move_restores_previous_export` (renommage final qui lève).
  - Fichiers : `src/tradinghelper/export/dashboard.py` (`ExportTargetError`, `check_target`, `replace_dir`),
    `tests/export/test_dashboard.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T17** `export()` de bout en bout et `git_sha` — R1, R9, R11, R13, R15
  - Tests : `test_dashboard.py::test_prices_only_repo_exports_m1_files` (`manifest`, `overview`, `health`, `tickers/*`
    benchmark compris ; `markers`, `leaderboard`, `latest_signals`, `strategies` vides ; pas de `portfolios/` ni `models.json`),
    `::test_signals_fixture_markers_on_aapl`, `::test_sources_untouched` (SHA-256 de tout `data/` avant/après),
    `::test_out_unchanged_when_source_invalid`, `::test_two_exports_identical_bytes` (horloge et `git_sha` figés),
    `::test_git_sha_from_env`, `::test_git_sha_from_git_repo` (dépôt git temporaire), `::test_git_sha_null_outside_git`.
  - Fichiers : `src/tradinghelper/export/dashboard.py` (`ExportOutcome`, `render_files`, `resolve_git_sha`, `export`),
    `tests/export/test_dashboard.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T18** [P] Validation des sorties par les JSON Schemas — R1, R4, R14
  - Tests : `tests/test_schemas.py::test_export_outputs_match_json_schemas` (`jsonschema`, Draft 2020-12, chaque fichier
    d'un export de fixtures validé par son schéma de `schemas/`), `tests/export/test_build.py::test_rounding_grid`
    (parcours de chaque fichier produit : décimales par catégorie ; une série NVDA 2010 à ~0,1 $ garde 4 décimales),
    `::test_schema_version_in_every_file`.
  - Fichiers : `tests/test_schemas.py`, `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

## CLI

- [x] **T19** Commande `th export` — R1, R3, R11
  - Tests : `tests/test_cli_export.py::test_exports_to_default_out` (racine de dépôt temporaire),
    `::test_custom_out_and_data_dir` (`--out`, `TH_DATA_DIR`), `::test_summary_on_stdout` (fichiers, taille, plus gros
    fichier, `data_as_of`), `::test_corrupted_price_file_exits_1_and_names_file`, `::test_all_bad_sources_listed`,
    `::test_dangerous_out_exits_2`, `::test_config_error_exits_2`, `::test_generated_at_uses_injected_clock`,
    `::test_git_sha_injected`, `::test_help_lists_export`.
  - Fichiers : `src/tradinghelper/cli.py` (commande `export`, point d'injection `_git_sha`), `tests/test_cli_export.py`.
  - Fini quand : tests verts ; `uv run th export --help` documente `--out` et les codes de sortie ; qualité verte.

- [x] **T20** Taille et durée pour 20 tickers × 15 ans — R19
  - Tests : `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration` (générateur de T14, 20 tickers + SPY ×
    ≈ 3 780 séances ; `manifest` < 10 Ko, `overview` < 100 Ko, chaque `tickers/*` < 500 Ko, `health` < 20 Ko ;
    durée de `export()` < 30 s).
  - Fichiers : `tests/export/test_dashboard.py`.
  - Fini quand : test vert ; tailles mesurées notées dans le message de commit. **Si une cible est dépassée : s'arrêter et
    proposer une modification de spec** (risque identifié dans le plan).

## Dashboard

- [x] **T21** Génération des types TypeScript — R5
  - Tests : vérification par commande (pas de test Python) : `npm run gen:types` deux fois de suite → aucun diff ;
    `npm run typecheck` vert ; un fichier temporaire `src/types/_check.ts` important `TickerFile` et accédant à
    `series.close` compile, puis est supprimé.
  - Fichiers : `dashboard/package.json` (devDependency `json-schema-to-typescript`, script `gen:types`),
    `dashboard/package-lock.json`, `dashboard/scripts/gen-types.mjs`, `dashboard/src/types/*.ts` (générés),
    `dashboard/eslint.config.js` (ignorer `src/types/`).
  - Fini quand : qualité dashboard verte ; chaque fichier généré porte l'en-tête « généré, ne pas modifier » ; un type par
    schéma de `schemas/`.

- [x] **T22** Contrôle des types en CI — R5
  - Tests : `tests/test_repo_hygiene.py::test_ci_dashboard_job_checks_generated_types` (l'étape
    `npm run gen:types && git diff --exit-code -- src/types` est présente avant `npm run typecheck`).
  - Fichiers : `.github/workflows/ci.yml`, `tests/test_repo_hygiene.py`.
  - Fini quand : test vert ; actions toujours épinglées par SHA (`test_ci_actions_pinned_by_sha`) ; qualité verte.

## Documentation et contrôle réel

- [x] **T23** Documentation de `th export` — R1, R3, R5
  - Tests : `tests/test_repo_hygiene.py::test_readme_documents_export` (section `th export`, `--out`, codes de sortie,
    `npm run gen:types`), `::test_docs_list_export_modules` (`CLAUDE.md` liste `export/build.py` parmi les modules purs
    et `export/dashboard.py` parmi les modules à effets de bord ; `02-architecture.md` mentionne `export/build.py`).
  - Fichiers : `README.md`, `CLAUDE.md` (modules, commande `uv run th export [--out DIR]`), `specs/02-architecture.md`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T24** Smoke test réel (manuel, réseau) — R1, R12, R19
  - Tests : aucun test automatisé (réseau interdit dans `pytest`). Procédure :
    `TH_DATA_DIR=<tmp> uv run th ingest`, `TH_DATA_DIR=<tmp> uv run th validate`, `TH_DATA_DIR=<tmp> uv run th export --out <tmp>/export`,
    puis un 2e `th export` ; `dashboard/` : `npm run dev` avec l'export copié dans `public/data/`.
  - Fichiers : aucun fichier de production ; résultat consigné dans cette tâche (tailles réelles, `data_as_of`, durée).
  - Fini quand : code 0 ; 21 fichiers `tickers/` ; tailles réelles sous les cibles ; les deux exports ne diffèrent que par
    `generated_at` ; `manifest.json` chargé sans erreur dans le navigateur.
  - Résultat (2026-11-24, 23:39 UTC, `TH_DATA_DIR` temporaire hors dépôt) :
    - `th ingest` : code 0, 21 symboles mis à jour, 0 échec, S = 2026-11-24, 20 s ;
    - `th validate` : code 0, 21 fichiers, 0 violation, 0 avertissement ;
    - `th export` : code 0, 24 fichiers (21 `tickers/`), 8,1 Mo au total, `data_as_of` 2026-11-24,
      `git_sha` renseigné, 4,9 s par export ; données sources identiques avant/après (SHA-256) ;
    - tailles réelles (4 250 séances, 2010-01-04 → 2026-11-24, près de 17 ans) : `tickers/` 344,6 à
      412,8 Ko (SPY), `overview.json` 9,9 Ko, `manifest.json` 4,6 Ko, `health.json` 1,8 Ko ;
    - 2e export : seul `generated_at` diffère dans `manifest.json`, les 23 autres fichiers sont identiques ;
    - dashboard (`npm run dev`, export copié dans `public/data/`) : `manifest.json` chargé, les 23 fichiers
      listés servis avec empreinte et taille conformes, fiche AAPL lisible, aucune erreur console.

- [x] **T_final** Vérification : tous les critères d'acceptation M1 de la spec (→ `/spec-verify F08`) — 17/17 prouvés, statut Done (M1) le 2026-11-25.

## Couverture exigences → tâches
| Exigence | Tâches |
|---|---|
| R1 Commande, conformité aux modèles, lecture seule | T1, T17, T18, T19, T23, T24 |
| R2 Reconstruction complète du dossier | T16 |
| R3 Codes de sortie, stderr, résumé | T15, T16, T19, T23 |
| R4 Modèles dans `schemas.py`, `th schemas` | T5, T6, T7, T8, T18 |
| R5 Types TS générés, contrôle CI | T21, T22, T23 |
| R6 Fiche ticker au format colonnes | T6, T10 |
| R7 `features/indicators.py` | T1, T2, T3 |
| R8 Fenêtres passées, `null` au warm-up | T1, T2, T3, T4, T10 |
| R9 Marqueurs BUY/SELL | T5, T10, T17 |
| R10 `overview.json` (sparklines, dernier cours) | T6, T11 |
| R11 `manifest.json` | T7, T11, T13, T17, T19 |
| R12 `health.json` | T7, T12, T24 |
| R13 Source absente → vide, invalide → échec | T15, T17 |
| R14 Grille d'arrondi, JSON minifié | T6, T9, T10, T18 |
| R15 Déterminisme | T9, T17 |
| R16 `[M3]` Leaderboard, signaux enrichis, P3/P8 | — (M3, décision 7 : modèles vides typés en T6/T13) |
| R17 `[M3]` Portefeuilles | — (M3, décision 7) |
| R18 `[M3]` `models.json` | — (M3, décision 7) |
| R19 Taille et durée | T14, T20, T24 (partie M3 différée) |

16/16 exigences M1 couvertes ; R16–R18 hors de ce découpage (M3).

## Couverture critères d'acceptation M1 → tâches
| Critère (spec, M1) | Tâches |
|---|---|
| Dépôt prix seuls → code 0, fichiers M1, sections vides | T17 |
| Modèle pydantic **et** JSON Schema ; `schemas/` synchronisé | T8, T18 |
| `gen:types` sans diff, `typecheck` vert | T21, T22 |
| Fichier obsolète supprimé ; exception → `--out` intact, pas de temporaire | T16 |
| Prix corrompu → 1 ; config/argument → 2 ; `--out` et `TH_DATA_DIR` | T15, T19 |
| Indicateurs vs références ; RSI 50 / 100 | T2, T3 |
| Warm-up exact, historique court, aucun `NaN` | T2, T3, T4, T10 |
| Propriété hypothesis anti-look-ahead | T4 |
| Marqueurs BUY/SELL de la fixture signaux | T10, T17 |
| `spark` de 60 valeurs, `change_1d` | T11 |
| Hash et taille du manifest, `git_sha`, `data_as_of` | T11, T13, T17 |
| `health.json` : fichier absent, `stale`, 10 runs, 100 avertissements | T12 |
| Orphelin non exporté | T15 |
| Arrondis (NVDA 2010), JSON minifié | T9, T18 |
| Deux exports identiques | T17 |
| 20 tickers × 15 ans : tailles et durée | T14, T20 |
| Sources non modifiées, aucun réseau | T17 |

17/17 critères M1 couverts.

---

# Tâches M3 — export complet (R12 `[M3]`, R13, R16–R19)

> Découpage du « Plan M3 » de `plan.md` (décisions Q10–Q16 de la spec). Mêmes conventions que M1 : tests d'abord,
> « qualité verte », « qualité dashboard verte », aucun réseau dans `pytest`. Chaque modification de `schemas.py` est
> suivie de `uv run th schemas` (fichiers `schemas/` commités dans la même tâche).

## Moteur et contrats

- [x] **T25** `metrics.drawdown_series` — R17
  - Tests : `tests/backtest/test_metrics.py::test_drawdown_series_values` (courbe à la main : 0 aux nouveaux plus hauts,
    valeurs négatives ensuite), `::test_drawdown_series_min_is_max_drawdown` (min de la série == `compute(...).max_drawdown`
    sur plusieurs courbes), `::test_drawdown_series_empty_and_single_point`.
  - Fichiers : `src/tradinghelper/backtest/metrics.py` (`drawdown_series`, `_drawdown` la réutilise), `tests/backtest/test_metrics.py`.
  - Fini quand : tests F04 existants inchangés et verts ; `test_f04_module_is_pure` vert ; couverture `backtest` ≥ 90 % ; qualité verte.

- [x] **T26** Modèle `PortfolioExportFile` — R4, R14, R17
  - Tests : `tests/test_schemas.py::test_portfolio_export_columns_same_length`, `::test_portfolio_export_trades_max_250`,
    `::test_portfolio_export_totals_not_below_lengths` (`trades_total >= len(trades)`, idem `events`),
    `::test_portfolio_export_rejects_nan`, `::test_portfolio_export_example_valid` (exemple du contrat §7).
  - Fichiers : `src/tradinghelper/schemas.py` (`EquityColumns`, `ExportPosition`, `PortfolioExportFile`, `MAX_EXPORT_TRADES`,
    `MAX_EXPORT_EVENTS`, `SCHEMA_MODELS["export_portfolio"]`), `schemas/export_portfolio.schema.json`, `tests/test_schemas.py`.
  - Fini quand : `test_generated_schemas_match_committed` vert ; qualité verte.

- [x] **T27** Modèle `ModelsFile` — R4, R18
  - Fait (2026-12-07) : exemple §7 complété (card valide, abrégée) ; `::test_models_file_rejects_deleted_model` remplacé par
    `::test_models_file_rejects_champion_mismatch` (un modèle supprimé n'a pas de card, il n'est pas représentable dans
    `ModelsFile` : son exclusion est testée en T32, `::test_models_skips_deleted`).
  - Tests : `test_schemas.py::test_models_file_example_valid` (exemple §7), `::test_models_file_empty_valid`
    (`reference: null`, `families: []`), `::test_models_file_rejects_unsorted_families`,
    `::test_models_file_rejects_deleted_model`, `::test_export_baseline_percentile_in_unit_interval`.
  - Fichiers : `schemas.py` (`ExportBaseline`, `RandomSummary`, `ReferenceSummary`, `ExportModel`, `ExportFamily`,
    `ModelsFile`, `SCHEMA_MODELS["export_models"]`), `schemas/export_models.schema.json`, `tests/test_schemas.py`.
  - Fini quand : schémas synchronisés ; qualité verte.

- [x] **T28** `HealthPaper`, `LeaderboardRow.equity` facultatif, types TS — R4, R5, R12
  - Avancé avant T25 (2026-12-07) : `HealthPaper`, `HealthRun.paper` (rempli à `null` jusqu'à T34), schéma, types TS et
    fixtures du dashboard régénérés, tests `test_health_run_paper_optional_null`, `::test_health_paper_failed_sorted_unique`,
    `::test_health_paper_consistent_like_paper_run` — l'exemple `paper` du contrat §7 (plan M3) cassait les tests d'exemple.
    Reste fait le 2026-12-07 : `LeaderboardRow.equity` facultatif (`::test_leaderboard_equity_nullable`).
  - Tests : `test_schemas.py::test_health_run_paper_optional_null`, `::test_health_paper_failed_sorted_unique`,
    `::test_leaderboard_equity_nullable` ; contrôle `npm run gen:types` sans diff après commit.
  - Fichiers : `schemas.py` (`HealthPaper`, `HealthRun.paper`, `LeaderboardRow.equity`), `schemas/export_health.schema.json`,
    `schemas/export_overview.schema.json`, `dashboard/src/types/*.ts` (régénérés, dont `export_portfolio.ts`, `export_models.ts`).
  - Fini quand : `npm run gen:types` puis `git status --porcelain -- dashboard/src/types` vide ; qualité verte ;
    qualité dashboard verte (le code F09 M1 compile avec `paper` et `equity: number | null`).

## Construction pure (`export/build.py`)

- [x] **T29** `return_30d` et `strategy_infos` — R16
  - Tests : `tests/export/test_build.py::test_return_30d[moins de 30 jours→null|30 jours exacts|t0 sur jour non coté|portefeuille vide→null]`,
    `::test_strategy_infos_kind_from_type`, `::test_strategy_infos_model_uses_champion` (`model_id`, `sharpe_oos` de la card,
    `random_percentile` de `promotion`), `::test_ml_without_champion_has_null_model`,
    `::test_baseline_info_from_reference` (`sharpe_oos` de `baselines.json`, percentile par `backtest.ranking`),
    `::test_baseline_info_null_without_reference`, `::test_orphan_portfolio_ignored`, `::test_inactive_configured_strategy_kept`.
  - Fichiers : `src/tradinghelper/export/build.py` (`RETURN_WINDOW_DAYS`, `StrategyInfo`, `return_30d`, `strategy_infos`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T30** `build_portfolio` : colonnes, positions, métriques — R14, R17
  - Tests : `test_build.py::test_portfolio_metrics_equal_backtest_metrics` (même courbe, trades, benchmark, référence `buy_hold`
    et `rf` → métriques identiques à `compute` arrondies à 4 décimales), `::test_portfolio_without_buy_hold_reference`
    (`excess_vs_buy_hold` null), `::test_portfolio_drawdown_equals_metrics_series`, `::test_position_weights_and_cash_sum_to_one`,
    `::test_empty_portfolio_exports_empty_columns` (`as_of: null`), `::test_portfolio_rounding_grid` (prix 4, montants 2,
    ratios 4, quantités entières), `::test_export_computes_no_metric` (structure : `export/build.py` n'appelle ni
    `np.std`, ni `np.percentile`, ni `np.maximum.accumulate` ; P2).
  - Fichiers : `export/build.py` (`build_portfolio`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T31** Troncatures des trades et des événements — R17, R19
  - Tests : `test_build.py::test_trades_truncated_to_250_most_recent` (300 trades → les 250 derniers dans l'ordre du fichier,
    `trades_total: 300`), `::test_events_keep_all_model_switch` (3 `model_switch` anciens + 150 dividendes → 3 + 100 plus récents,
    ordre du fichier, `events_total: 153`), `::test_no_truncation_below_limits`.
  - Fichiers : `export/build.py`, `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T32** `build_models` — R18 (P3)
  - Tests : `test_build.py::test_models_contains_cards_distribution_and_calibration`, `::test_models_reference_has_all_baselines`
    (4 baselines de la fixture), `::test_baseline_random_percentile_uses_ranking`, `::test_models_random_percentiles_only`
    (pas de valeurs par seed, `n_seeds`), `::test_models_skips_deleted`, `::test_models_sorted` (familles par nom, modèles par
    séance décroissante puis `model_id`), `::test_models_rounding` (métriques et calibration à 4 décimales,
    `max_drawdown_duration` entier), `::test_models_empty_without_sources`.
  - Fichiers : `export/build.py` (`build_models`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T33** Accueil et manifest M3 : leaderboard, KPI, signaux enrichis — R16 (P3, P8)
  - Tests : `test_build.py::test_leaderboard_contains_all_baselines`, `::test_leaderboard_sorted_by_strategy_id`,
    `::test_leaderboard_equity_null_before_first_session`, `::test_best_strategy_30d_tie_and_null`,
    `::test_latest_signals_carry_model_and_perf` (signal ML → Sharpe de la card de son `model_id`),
    `::test_baseline_signal_sharpe_from_reference`, `::test_signal_of_deleted_model_has_null_sharpe`,
    `::test_latest_signals_empty_without_latest`, `::test_manifest_strategies_match_leaderboard`.
  - Fichiers : `export/build.py` (`enrich_signals`, `build_overview` et `build_manifest` étendus), `tests/export/test_build.py`
    (tests M1 adaptés aux nouvelles signatures, assertions M1 inchangées).
  - Fini quand : tests verts ; qualité verte.

- [x] **T34** `health.json` : résumé `paper` — R12
  - Tests : `test_build.py::test_health_summarises_last_paper_execution` (deux exécutions : seule la dernière est résumée,
    comptes par statut, `failed` trié), `::test_health_paper_null_when_absent`, `::test_health_paper_without_signal_date`.
  - Fichiers : `export/build.py` (`_paper_summary`, `build_health`), `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.

## Orchestration et CLI

- [x] **T35** Lecture des sources M3 — R13
  - Tests : `tests/export/test_dashboard.py::test_m3_sources_absent_give_empty_sections`, `::test_invalid_portfolio_fails`,
    `::test_invalid_baselines_fails`, `::test_invalid_registry_fails`, `::test_missing_card_of_live_model_fails`,
    `::test_deleted_model_card_not_read`, `::test_orphan_portfolio_not_read` (orphelin corrompu ignoré),
    `::test_invalid_latest_signals_fails`, `::test_all_m3_problems_listed_once`.
  - Fichiers : `src/tradinghelper/export/dashboard.py` (`Sources` étendu, `read_sources(universe, strategies, data_root, models_root)`),
    `tests/export/test_dashboard.py`.
  - Fini quand : tests verts ; tests M1 existants verts ; qualité verte.
  - Note : tests ajoutés `::test_m3_sources_read`, `::test_configured_strategy_without_portfolio_skipped`,
    `::test_portfolio_strategy_id_must_match_filename`, `::test_card_model_id_must_match_folder`,
    `::test_invalid_registry_skips_cards` ; `export()` reçoit déjà `strategies` et `models_root` (passés par
    `th export` : `config.strategies`, `models_dir()`) pour appeler `read_sources` ; le rendu M3 reste à T36.

- [x] **T36** `render_files`, `export()` et `th export` en M3 — R1, R3, R13, R16–R18
  - Tests : `test_dashboard.py::test_m3_files_rendered` (`portfolios/{id}.json` par stratégie exportée, `models.json`, tous
    dans le manifest), `::test_prices_only_repo_exports_m1_files` adapté (7 fichiers : `models.json` vide, pas de `portfolios/`) ;
    `tests/test_cli_export.py::test_models_dir_env_respected`, `::test_invalid_registry_exits_1`, `::test_strategies_config_error_exits_2`.
  - Fichiers : `export/dashboard.py` (`render_files`, `export`), `src/tradinghelper/cli.py` (`config.strategies`, `config.backtest`,
    `models_dir()`, docstring), tests.
  - Fini quand : tests verts ; `uv run th export --out <tmp>` sur le dépôt réel sort en 0 ; qualité verte.
  - Note : `render_files(universe, strategies, backtest, sources, …)` ; `reference` = portefeuille `buy_hold`
    (`REFERENCE_ID`) s'il est exporté. Ajout de `models.json` : jeux `dashboard/tests/fixtures/{empty,m1,m1-signals}`
    régénérés dès cette tâche (`models.json` + manifest, sinon `test_dashboard_fixtures` rouge) ; T39 garde la
    vérification F09. `test_export_outputs_match_json_schemas` couvre `models.json`. Contrôle réel : code 0, 30 fichiers
    (5 `portfolios/`, `models.json` 10,5 Ko), 7 s.

## Fixtures et scénarios

- [x] **T37** Fixture M3 et scénario complet — R1, R14, R15, R16, R17, R18
  - Préalable : `tests/fixtures/export/m3/` : 5 portefeuilles (dont `lgbm_dir5` avec un `model_switch`, un portefeuille
    sans séance, un orphelin), `baselines.json`, registre (champion, candidat, modèle supprimé) et cards, `latest.json`
    cohérent ; chaque fichier validé par son modèle.
  - Tests : `test_dashboard.py::test_m3_fixture_export` (critère R16 : baselines dans le leaderboard, `model_id` et
    `sharpe_oos` des signaux, stratégies du manifest ; critère R17 : `model_switch` exporté ; critère R18 : cards,
    distribution, calibration), `::test_two_exports_identical_bytes` étendu au scénario M3 ;
    `tests/test_schemas.py::test_export_outputs_match_json_schemas` étendu (portfolios, models) ;
    `test_build.py::test_rounding_grid` étendu aux fichiers M3.
  - Fichiers : `tests/fixtures/export/m3/**`, `tests/export/test_dashboard.py`, `tests/test_schemas.py`, `tests/export/test_build.py`.
  - Fini quand : tests verts ; qualité verte.
  - Note : fixture produite par `tests/export_m3_fixture.py` (`--check`, vérifié par
    `test_dashboard.py::test_m3_fixture_up_to_date`) : portefeuilles simulés par le moteur F04 sur les prix synthétiques
    des tests d'export (seed 1) ; 5 stratégies configurées (`buy_hold_spy` inactif et sans séance) + orphelin
    `old_strategy` ; registre avec modèle supprimé, champion (`model_switch` le 2026-10-30) et candidat non promu.
    `sample_m3_export_files()` (même module) alimente les tests de schémas et d'arrondi. Commande ajoutée à `CLAUDE.md`.

- [x] **T38** Taille et durée avec portefeuilles et modèles — R19
  - Tests : `tests/test_synthetic.py::test_synthetic_portfolio_valid` (`PortfolioFile` valide, seedé, reproductible),
    `::test_synthetic_model_card_valid` (48 segments, 28 features) ; `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration`
    étendu : 5 portefeuilles de 15 ans (random trader simulé par `engine.run`, ≈ 7 500 trades), registre de 6 modèles ;
    `portfolios/*` < 200 Ko, `models.json` < 200 Ko, export < 30 s.
  - Fichiers : `tests/synthetic.py` (`synthetic_portfolio`, `synthetic_model_card`), `tests/test_synthetic.py`, `tests/export/test_dashboard.py`.
  - Fini quand : tests verts, tailles et durée relevées dans cette tâche ; si une cible est dépassée, **s'arrêter** et proposer
    une modification de spec ; qualité verte.
  - Relevé (2026-12-07, poste local) : export 15 ans en **1,3 s** (cible 30 s) ; `portfolios/` : `buy_hold` 112 Ko,
    `buy_hold_spy` 109 Ko, `sma_cross` 140 Ko, `random_s42` 140 Ko (≈ 7 250 trades, 250 exportés), `lgbm_dir5` 141 Ko
    (cible 200 Ko) ; `models.json` 46 Ko pour 6 cards de 48 segments (cible 200 Ko) ; `overview.json` 14 Ko,
    `manifest.json` 5 Ko, `health.json` 2 Ko. Aucune cible dépassée. Mise en place hors chronométrage :
    `simulate_portfolio` (moteur F04, ≈ 0,3 à 2,2 s par portefeuille).

- [x] **T39** Fixtures du dashboard régénérées — R5, R16
  - Tests : `tests/test_dashboard_fixtures.py` (existant : `--check` vert après régénération) ; tests Vitest et Playwright F09 M1.
  - Fichiers : `tests/dashboard_fixtures.py` (sources M3 vides : `models.json`, `runs[].paper`), `dashboard/tests/fixtures/{empty,m1,m1-signals}/**`.
  - Fini quand : `uv run python tests/dashboard_fixtures.py --check` sort en 0 ; `npm test` et `npm run test:e2e` verts ;
    qualité dashboard verte.
  - Note : régénération faite dès T36 (`models.json` + manifest des 3 jeux) ; cette tâche documente les sections M3 vides
    dans `tests/dashboard_fixtures.py` et ajoute `test_dashboard_fixtures.py::test_m3_sections_empty`. `--check` 0 ;
    `gen:types` sans diff ; lint, typecheck, Vitest 276, build, `check:dist`, Playwright 94 verts.

## Documentation et contrôle réel

- [x] **T40** Documentation — R1, R13
  - Tests : `tests/test_repo_hygiene.py::test_readme_documents_export` étendu (sources M3 lues, `TH_MODELS_DIR`, `models.json`
    toujours produit).
  - Fichiers : `README.md` (section `th export`), `CLAUDE.md` (commande `th export` : sources lues, `TH_MODELS_DIR`).
  - Fini quand : tests verts ; qualité verte.
  - Note : ajout de `test_repo_hygiene.py::test_claude_md_documents_export_sources` ; README : phrase d'introduction
    des commandes corrigée (`th paper` est déjà dans le daily depuis F10 ; seules les pages F09 M3 restent à venir).

- [x] **T41** Contrôle réel sur les données du dépôt (local, sans réseau) — R1, R16–R19
  - Tests : aucun test automatisé. Procédure : `uv run th export --out <tmp>/export` sur le dépôt (5 portefeuilles, registre,
    `baselines.json` réels), deux fois ; `dashboard/` : `npm run dev` avec l'export copié dans `public/data/`.
  - Fichiers : aucun fichier de production ; résultat consigné ici (tailles, durée, contenu du leaderboard et de `models.json`).
  - Fini quand : code 0 ; 5 fichiers `portfolios/` ; `leaderboard` avec les 4 baselines et `lgbm_dir5` (`model_id: null`,
    aucun champion) ; `models.json` avec la card `lgbm_dir5_20261204_55c0e9` non promue ; deux exports identiques hors
    `generated_at` ; fichiers chargés sans erreur console par le dashboard.
  - Résultat (2026-12-07, données du dépôt au 2026-12-04, poste local) :
    - `uv run th export --out <tmp>/export1` puis `export2` : code 0, **30 fichiers**, 8 315 Ko, ≈ 7,3 s ; `git status`
      vide (aucune source modifiée). Seul `manifest.json` diffère entre les deux exports, et uniquement par `generated_at`.
    - `portfolios/` : `buy_hold`, `buy_hold_spy`, `lgbm_dir5`, `random_s42`, `sma_cross` (0,6 à 1,9 Ko : une séance,
      `as_of` 2026-12-04, aucun trade, métriques `null`).
    - `leaderboard` : 4 baselines (`sharpe_oos` 1,0344 / 0,7887 / 1,0389 / 1,1746, percentiles 0,86 / 0,08 / 0,875 / 0,99)
      et `lgbm_dir5` (`kind: model`, `model_id: null`, `sharpe_oos: null`, aucun champion) ; `best_strategy_30d: null`
      (historique < 30 jours) ; 101 signaux dans `latest_signals` ; `strategies` du manifest identiques.
    - `models.json` (10,5 Ko) : référence `baselines.json` (4 baselines, 100 random traders), famille `lgbm_dir5` sans
      champion, card `lgbm_dir5_20261204_55c0e9` `candidate` non promue (48 segments).
    - `health.json` : `runs[0].paper` = `{exit_code: 0, signal_date: 2026-12-04, created: 5, …}`, `null` pour le run antérieur.
    - Dashboard (`npm run dev`, export dans `public/data/`, non commité) : vue d'ensemble et page AAPL chargées (200 sur
      `manifest.json`, `overview.json`, `tickers/AAPL.json`), aucune erreur console ; graphique AAPL `data-markers="2"`
      (BUY `buy_hold` et `sma_cross` du 2026-12-04). Les pages portefeuilles, modèles et santé relèvent de F09 M3.

- [x] **T_final M3** Vérification : tous les critères d'acceptation M3 de la spec (→ `/spec-verify F08`).
  - Résultat (2026-12-07) : 6/6 critères M3 prouvés (83 tests ciblés verts) ; suite complète : ruff, format, mypy strict,
    pytest 2472 verts (+ 9 budgets sans couverture), couverture 99,04 % ; fixtures `--check` (dashboard, m3) ; dashboard :
    `gen:types` sans diff, lint, typecheck, Vitest 276, build, `check:dist`, Playwright 94. Statut M3 : ✔️ Done (validé le 2026-12-07).

## Couverture exigences M3 → tâches
| Exigence (partie M3) | Tâches |
|---|---|
| R1 Conformité aux modèles, lecture seule | T36, T37, T40, T41 |
| R3 Codes de sortie | T36 |
| R4 Modèles et schémas | T26, T27, T28 |
| R5 Types TS générés | T28, T39 |
| R12 `[M3]` Résumé `paper` | T28, T34 |
| R13 Source absente → vide, invalide → échec | T35, T36, T40 |
| R14 Grille d'arrondi | T26, T30, T37 |
| R15 Déterminisme | T37 |
| R16 Leaderboard, KPI, signaux enrichis, manifest | T29, T33, T36, T37, T39, T41 |
| R17 Portefeuilles | T25, T26, T30, T31, T36, T37, T41 |
| R18 `models.json` | T27, T32, T36, T37, T41 |
| R19 Tailles et durée (M3) | T31, T38, T41 |

12/12 exigences concernées par M3 couvertes (R2, R6–R11 inchangées en M3, couvertes par M1).

## Couverture critères d'acceptation M3 → tâches
| Critère (spec, M3) | Tâches |
|---|---|
| Fixtures : baselines du leaderboard, `model_id` et `sharpe_oos` des signaux, stratégies du manifest (R16) | T29, T33, T37 |
| `portfolios/{id}.json` : drawdown et métriques = `metrics.py`, `model_switch`, 300 → 250 trades (R17) | T25, T30, T31, T37 |
| `models.json` : cards, distribution, calibration, schéma valide (R18) | T27, T32, T37 |
| `health.json` : `runs[].paper` (R12) | T28, T34 |
| Orphelin non exporté ; source M3 invalide → code 1 (R13) | T29, T35, T36 |
| 20 tickers × 15 ans avec portefeuilles et modèles : tailles cibles (R19) | T38 |

6/6 critères M3 couverts.
