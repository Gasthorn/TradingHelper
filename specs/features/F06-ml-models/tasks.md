# Tâches — F06 Modèles d'IA : entraînement, évaluation, registre

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> Toutes les tâches tournent sous `--disable-socket` ; aucune ne fait d'appel réseau.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest`
> sortent en 0.
> Un commit par tâche (`feat(F06): T7 temporal split with purge (R3)`), sur la branche `feat/F06-ml-models` (qui porte
> la spec approuvée et le plan).
> Les tests qui entraînent un vrai modèle utilisent des hyperparamètres réduits (`num_boost_round` ≤ 50,
> `num_threads` = 1) ; si une tâche mesure plus de 60 s de tests, appliquer la politique `slow` du plan.

## Décision, dépendance et contrat

- [x] **T1** ADR 0004 : cache de features et contexte de construction — R2, R12, R18
  - Tests : aucun (document).
  - Fichiers : `specs/adr/0004-cache-de-features-et-contexte-de-construction.md` (template `specs/_templates/adr.md`).
  - Fini quand : l'ADR est au statut « Acceptée » et contient :
    - le contexte : coût de `build` par séance (≈ 24 min par famille), récurrences sur tout l'historique ;
    - les options : `build` par séance, calcul incrémental, fenêtre de queue, amendement de F04 R20, cache (retenu) ;
    - la décision : `FeatureCache` construit une fois, transmis par `BuildContext` ou par fermeture, `fit` limité à
      `[history.since, until]`, `decide` à `ctx.date` ;
    - les garanties (F03, harnais `assert_no_look_ahead_with_data`, test complet / tronqué) et les conséquences
      (≈ 19 Mo de mémoire, harnais obligatoire pour tout type du registre).

- [x] **T2** [P] Dépendance `lightgbm` et confinement — R14, R16
  - Tests : `tests/test_repo_hygiene.py` :
    - `::test_direct_dependencies_declared` complété (`lightgbm` dans les dépendances d'exécution, `scikit-learn`
      absent) ;
    - `::test_provider_packages_importable[lightgbm]` ;
    - `::test_provider_imports_confined[lightgbm]` (autorisé : `models/lgbm.py` seulement ; vacuement vrai tant que le
      module n'existe pas).
  - Fichiers : `pyproject.toml` (`lightgbm>=4.7`, override mypy `lightgbm.*` si nécessaire), `uv.lock` (`uv lock`),
    `tests/test_repo_hygiene.py`.
  - Fini quand : `uv sync` installe `lightgbm` 4.7 ; `uv run python -c "import lightgbm"` sort en 0 ; tests verts ;
    CI verte sur `ubuntu-latest` (présence de `libgomp` vérifiée) ; qualité verte.

- [x] **T3** Contrat §5 : `ModelCard`, `OosEquityFile`, `Registry` et schémas générés — R6, R8
  - Tests : `tests/test_schemas.py` :
    - `::test_model_card_valid_instance` (exemple du contrat §5, aller-retour `model_dump(mode="json")`) ;
    - `::test_model_card_rules[...]`, paramétré sur : champ `status` présent → refusé ; `data_hash` ou `recipe_hash`
      sans `sha256:` → refusé ; `oos_period` ou `train_period` avec début > fin → refusé ; `NaN` dans une métrique →
      refusé ; `schema_version: 2` → refusé ; calibration avec `n < 1` → refusé ;
    - `::test_oos_equity_valid_instance`, `::test_oos_equity_dates_increasing` ;
    - `::test_registry_valid_instance`, `::test_registry_single_champion_validator` (deux `champion` dans une famille,
      ou `champion` différent de `families.{f}.champion` → refusé), `::test_registry_failed_conditions_enum` ;
    - `::test_section5_models_registered` (`SCHEMA_MODELS` : `model_card`, `oos_equity`, `registry`) ;
    - `::test_model_card_validates_json_schema`, `::test_registry_validates_json_schema` (`jsonschema`) ;
    - `::test_generated_schemas_match_committed` (existant, liste des schémas attendus complétée).
  - Fichiers : `src/tradinghelper/schemas.py` (`ModelParams`, `SegmentInfo`, `MlMetrics`, `CalibrationBin`,
    `OosMetrics`, `ModelCard`, `OosEquityFile`, `PromotionResult`, `RegistryModel`, `FamilyRegistry`,
    `ChampionChange`, `Registry` ; réutilise `Metrics` et `SimulationConfig`), `schemas/model_card.schema.json`,
    `schemas/oos_equity.schema.json`, `schemas/registry.schema.json` (`uv run th schemas`),
    `dashboard/src/types/{model_card,oos_equity,registry}.ts` (`npm run gen:types`), `tests/test_schemas.py`.
  - Fini quand : tests verts ; `cd dashboard && npm run gen:types && git status --porcelain -- src/types` vide après le
    commit ; `npm run typecheck` vert ; qualité verte.

- [x] **T4** [P] Sérialisation canonique de `oos_equity.json` — R6, R16
  - Tests : `tests/data/test_storage.py::test_dumps_oos_equity_canonical` (une ligne `[date, equity, cash]` par
    séance, indentation 2, LF, saut de ligne final, flottants en représentation la plus courte),
    `::test_dumps_oos_equity_roundtrip` (relu par `OosEquityFile.model_validate_json` → égal),
    `::test_dumps_oos_equity_deterministic`.
  - Fichiers : `src/tradinghelper/data/storage.py` (`dumps_oos_equity`), `tests/data/test_storage.py`.
  - Fini quand : tests verts ; qualité verte.

## Features et jeux d'entraînement

- [x] **T5** Variantes numpy `build_arrays` et `direction_arrays` — R2
  - Tests : `tests/features/test_arrays.py` :
    - `::test_build_arrays_matches_build` (mêmes dates, symboles et valeurs que `build`, fixtures F03, dont une avec
      dividende et une vide) ;
    - `::test_direction_arrays_matches_direction` (valeurs et `NaN` identiques) ;
    - `::test_horizon_end` (date de la ligne `t+1+h` ; `NaT` exactement là où le label est `NaN`) ;
    - tous les tests F03 existants inchangés et verts (garde-fou du refactoring).
  - Fichiers : `src/tradinghelper/features/builder.py` (`FeatureArrays`, `build_arrays` ; `build` en enveloppe),
    `src/tradinghelper/features/labels.py` (`DirectionArrays`, `direction_arrays` ; `direction` en enveloppe),
    `tests/features/test_arrays.py`.
  - Fini quand : tests verts ; `tests/features/test_performance.py` toujours sous 30 s ; qualité verte.

- [x] **T6** `FeatureCache` — R2
  - Tests : `tests/models/test_dataset.py` :
    - `::test_rows_on_returns_day_rows` (symboles triés, matrice identique à `build_arrays`) ;
    - `::test_rows_on_unknown_day_empty` ;
    - `::test_rows_between_bounds` (`since` inclus, `until` inclus, `since=None`) ;
    - `::test_cache_row_equals_build_until_t` (warm-up : pour une ligne de début de fenêtre, valeur du cache ==
      `build_arrays(market, until=t)` ; aucune perte des 251 premières séances de la fenêtre) ;
    - `::test_rows_on_is_constant_time` (pas de parcours : index de début par date).
  - Fichiers : `src/tradinghelper/models/__init__.py`, `src/tradinghelper/models/dataset.py` (`FeatureCache`),
    `tests/models/__init__.py` si nécessaire, `tests/models/test_dataset.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T7** Lignes d'entraînement et découpage temporel avec purge — R2, R3
  - Tests : `tests/models/test_dataset.py` :
    - `::test_training_rows_within_view` (dates dans `[since, until]`, labels finis seulement, jointure
      `(date, symbol)` exacte) ;
    - `::test_purge_h_plus_1` (exemple construit : une ligne dont la ligne `t+1+h` tombe après `v0` est exclue des
      deux ensembles) ;
    - `::test_validation_after_training` (toute date de validation `>= v0` > toute date d'apprentissage) ;
    - `::test_empty_or_single_class_raises[train_empty|valid_empty|train_one_class|valid_one_class]`
      (`TrainingError` avec segment et motif).
  - Fichiers : `src/tradinghelper/models/dataset.py` (`TrainingSet`, `training_rows`, `temporal_split`),
    `src/tradinghelper/models/family.py` (`TrainingError`, `ModelLoadError` seulement à ce stade),
    `tests/models/test_dataset.py`.
  - Fini quand : tests verts ; qualité verte.

## Évaluation

- [x] **T8** [P] AUC, log-loss, accuracy — R4
  - Tests : `tests/models/test_evaluate.py` :
    - `::test_auc_hand_computed` (valeurs calculées à la main), `::test_auc_ties` (rangs moyens),
      `::test_auc_single_class_none`, `::test_auc_matches_pairwise_definition` (hypothesis, comparaison à la définition
      par paires) ;
    - `::test_log_loss_hand_computed`, `::test_log_loss_clipped` (`p = 0` ou `1` → fini) ;
    - `::test_accuracy` (`p = 0.5` compté comme 0).
  - Fichiers : `src/tradinghelper/models/evaluate.py` (`auc`, `log_loss`, `accuracy`), `tests/models/test_evaluate.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T9** Calibration par décile et `ml_metrics` — R4
  - Tests : `tests/models/test_evaluate.py` :
    - `::test_calibration_equal_count_deciles` (100 prédictions → 10 classes de 10, `p_mean` et `observed` à la main) ;
    - `::test_calibration_uneven_split` (103 prédictions → tailles 11/10, différence ≤ 1) ;
    - `::test_calibration_tie_break` (ex aequo de `p` départagés par `(date, symbol)`) ;
    - `::test_calibration_fewer_than_10` (`min(10, n)` classes, décision 5 du plan) ;
    - `::test_ml_metrics_fields` (`auc`, `log_loss`, `accuracy`, `n_predictions`, `positive_rate`).
  - Fichiers : `src/tradinghelper/models/evaluate.py` (`calibration`, `ml_metrics`), `tests/models/test_evaluate.py`.
  - Fini quand : tests verts ; qualité verte.

## Famille de modèles

- [x] **T10** Protocole `ModelFamily` et `FAMILIES` — R14
  - Tests : `tests/models/test_family.py::test_families_registry_contains_lgbm_dir5` (après T11 ; ici : registre
    vide accepté), `::test_family_protocol_runtime_checkable` (famille factice de test conforme),
    `::test_validate_hyperparams_strict` (famille factice : clé inconnue → erreur pydantic).
  - Fichiers : `src/tradinghelper/models/family.py` (`FittedModel`, `ModelFamily`, `FAMILIES`),
    `tests/models/test_family.py`, `tests/support/dummy_family.py` (famille factice déterministe, réutilisée en T30).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T11** Famille `lgbm_dir5` : apprentissage déterministe avec early stopping — R3, R16
  - Tests : `tests/models/test_lgbm.py` :
    - `::test_params_defaults` (décision 4 du plan), `::test_params_reject_unknown_and_wrong_types` ;
    - `::test_early_stopping_then_refit_with_n_iter` (`n_iter` = meilleure itération sur la validation ; modèle
      final réentraîné sur toutes les lignes avec `n_iter` arbres) ;
    - `::test_training_order_preserved` (aucun mélange : lignes passées dans l'ordre temporel) ;
    - `::test_same_seed_same_model_text` (deux `fit` → `to_text()` identiques octet pour octet) ;
    - `::test_deterministic_params_set` (`deterministic`, `force_col_wise`, `num_threads`, `seed` présents dans le
      texte du modèle).
  - Fichiers : `src/tradinghelper/models/lgbm.py` (`LgbmParams`, `LgbmDir5.fit`, `LgbmModel.to_text`),
    `src/tradinghelper/models/family.py` (`FAMILIES = {"lgbm_dir5": LgbmDir5()}`), `tests/models/test_lgbm.py`.
  - Fini quand : tests verts ; `lightgbm` importé seulement dans `models/lgbm.py` (test T2) ; qualité verte.

- [ ] **T12** Famille `lgbm_dir5` : prédiction, contributions, rechargement — R12, R13
  - Tests : `tests/models/test_lgbm.py` :
    - `::test_predict_probabilities_in_unit_interval` ;
    - `::test_contributions_sum_to_raw_score` (somme des contributions + biais == score brut, à 1e-9) ;
    - `::test_contributions_exclude_bias` (`n_features` colonnes) ;
    - `::test_load_roundtrip` (`load(to_text())` prédit identiquement) ;
    - `::test_load_corrupted_raises` (`ModelLoadError`).
  - Fichiers : `src/tradinghelper/models/lgbm.py` (`predict`, `contributions`, `LgbmDir5.load`),
    `tests/models/test_lgbm.py`.
  - Fini quand : tests verts ; qualité verte.

## Stratégie `ml_classifier`

- [ ] **T13** Paramètres, `BuildContext`, fabrique et entrée de config — R11
  - Tests : `tests/strategies/test_ml_classifier.py` :
    - `::test_config_entry_builds` (entrée de `config/strategies.yaml` + `BuildContext.for_data`) ;
    - `::test_invalid_params[id_mismatch|sell_gt_half|buy_lt_half|sell_zero|buy_one|max_weight_zero|max_weight_gt_1|unknown_hyperparam|unknown_family|seed_negative|seed_bool]`
      (`StrategyConfigError` nommant `id` et champ) ;
    - `::test_missing_context_raises` (`build(entry)` sans contexte → `StrategyConfigError`) ;
    - `::test_seed_copied_to_strategy` ;
    - `tests/strategies/test_registry.py` existants verts (baselines construites avec ou sans contexte) ;
    - `tests/test_config.py::test_default_config_has_lgbm_dir5`.
  - Fichiers : `src/tradinghelper/strategies/ml_classifier.py` (`MlClassifierParams`, squelette `MlClassifier`),
    `src/tradinghelper/strategies/registry.py` (`BuildContext`, `build(entry, context=None)`, fabrique),
    `src/tradinghelper/strategies/__init__.py`, `config/strategies.yaml` (entrée `lgbm_dir5` active, commentée),
    `tests/strategies/test_ml_classifier.py`, `tests/test_config.py`.
  - Fini quand : tests verts ; `REGISTRY` contient 5 types ; qualité verte. (`test_every_registry_type_has_sample_entries`
    échoue jusqu'à T19 : le marquer `xfail(strict=True)` avec renvoi à T19.)

- [ ] **T14** `fit` en mode walk-forward — R2, R3
  - Tests : `tests/strategies/test_ml_classifier.py` :
    - `::test_fit_trains_on_view_rows` (lignes `[history.since, until]` seulement, via un `recorder` de famille
      espionne) ;
    - `::test_fit_reads_no_cache_row_after_until` (cache espion qui enregistre les tranches lues) ;
    - `::test_fit_full_vs_truncated_cache_same_model` (cache de `market` et de `market.truncated(until)` → `model.txt`
      identiques) ;
    - `::test_label_fn_injection` (le `label_fn` fourni est utilisé) ;
    - `::test_fit_noop_when_model_loaded` (décision 1 du plan).
  - Fichiers : `src/tradinghelper/strategies/ml_classifier.py` (`fit`, `default_labels`, `recorder`),
    `tests/strategies/test_ml_classifier.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T15** Politique de décision — R12
  - Tests : `tests/strategies/test_ml_classifier.py` (modèle factice qui renvoie des `p` choisis) :
    - `::test_policy_statuses` (seuils stricts : `p = 0.55` → HOLD, `0.5501` → BUY, `0.45` → HOLD) ;
    - `::test_hold_keeps_weight` (poids courant recopié ; aucun ordre émis par le moteur sur ce symbole) ;
    - `::test_buy_budget_and_cap_excess_cash` (budget `B`, plafond `max_weight`, excédent en cash, Σ ≤ 1) ;
    - `::test_sell_targets_zero` ;
    - `::test_none_when_nothing_changes` (aucun BUY, SELL seulement sur des symboles non détenus) ;
    - `::test_missing_features_is_hold` ; `::test_benchmark_excluded` ;
    - `::test_reasons_format` (`"signal p=0.6712"`) ;
    - `::test_weights_valid_for_engine` (hypothesis : `p` et poids courants aléatoires → `validate_weights` passe).
  - Fichiers : `src/tradinghelper/strategies/ml_classifier.py` (`decide`, `_statuses`, `_target_weights`),
    `tests/strategies/test_ml_classifier.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T16** Prédictions et explication — R13
  - Tests : `tests/strategies/test_ml_classifier.py` :
    - `::test_predictions_fields` (`p`, statut, confiance `max(p, 1 − p)`) ;
    - `::test_explanation_top5_without_bias` ;
    - `::test_explanation_order_and_names` (tri `(−|c|, nom)`, noms dans `FEATURE_COLUMNS`, convertible en
      `FeatureContribution` du contrat §4) ;
    - `::test_explain_false_skips_contributions` (pas d'appel à `contributions`).
  - Fichiers : `src/tradinghelper/strategies/ml_classifier.py` (`Prediction`, `predictions`),
    `tests/strategies/test_ml_classifier.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T17** Registre : lecture et chargement du champion — R6, R12
  - Tests : `tests/models/test_registry.py` :
    - `::test_models_dir_env_override` (`TH_MODELS_DIR`, décision 6) et défaut `models/registry/` ;
    - `::test_read_registry_missing_returns_empty`, `::test_read_registry_corrupted_raises` (`RegistryError`) ;
    - `::test_read_model` (card, courbe, texte) ;
    - `::test_load_champion_none_without_champion` ;
    - `::test_load_champion_feature_set_mismatch_raises` (`feature_set_version` ou `features` différents →
      `ModelLoadError`).
  - Fichiers : `src/tradinghelper/models/registry.py` (`MODELS_DIR_ENV`, `models_dir`, `RegistryError`,
    `read_registry`, `read_model`, `load_champion`), `tests/models/test_registry.py`, `tests/market_fixtures.py`
    (registre de test écrit à la main).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T18** Mode production — R12
  - Tests : `tests/strategies/test_ml_classifier.py` :
    - `::test_production_loads_champion` (`BuildContext(models_root=…)` → modèle du champion utilisé) ;
    - `::test_production_without_champion_returns_none` ;
    - `::test_production_feature_set_mismatch_raises`, `::test_corrupted_model_raises` (`ModelLoadError`) ;
    - `::test_resume_equals_single_run` (P2 : run coupé, état JSON relu, reprise == run en une fois).
  - Fichiers : `src/tradinghelper/strategies/registry.py` (fabrique : chargement du champion),
    `src/tradinghelper/strategies/ml_classifier.py`, `tests/strategies/test_ml_classifier.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T19** Harnais anti-look-ahead avec données — R18
  - Tests :
    - `tests/backtest/test_look_ahead.py::test_with_data_honest_passes`, `::test_with_data_detects_leaky_cache`
      (stratégie fautive qui lit la ligne `t+1` du cache → `AssertionError`), tests existants inchangés ;
    - `tests/strategies/test_baselines_look_ahead.py` : entrées d'exemple `ml_classifier` (modes `walk_forward` et
      `production`), boucle sur `REGISTRY` via `assert_no_look_ahead_with_data`,
      `::test_registry_type_has_no_look_ahead[ml_classifier-<mode>-empty|held]`, retrait du `xfail` de T13,
      `::test_samples_produce_decisions` (décisions non nulles pour `ml_classifier`).
  - Fichiers : `tests/support/look_ahead.py` (`assert_no_look_ahead_with_data` ; `assert_no_look_ahead` délègue),
    `tests/strategies/test_baselines_look_ahead.py`, `tests/backtest/test_look_ahead.py`.
  - Fini quand : tests verts, dont tous les tests F04/F05 du harnais ; qualité verte.

## Entraînement

- [ ] **T20** `recipe_hash` et `model_id` — R6, R16
  - Tests : `tests/models/test_train.py::test_recipe_hash_canonical` (ordre des clés indifférent),
    `::test_recipe_hash_changes_with_params_fsv_and_config`, `::test_recipe_hash_ignores_active_and_git_sha`,
    `::test_model_id_format` (`{family}_{YYYYMMDD}_{6 hex}`), `::test_model_id_changes_with_data_recipe_or_sha`.
  - Fichiers : `src/tradinghelper/models/train.py` (`recipe_hash`, `model_id`), `tests/models/test_train.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T21** Walk-forward, prédictions OOS et métriques — R1, R4
  - Tests : `tests/models/test_train.py` (fixture 5 tickers × 8 ans, hyperparamètres réduits) :
    - `::test_walk_forward_uses_train_years_and_test_months` (segments conformes à `walk_forward.split_segments`) ;
    - `::test_oos_start_equals_reference_period` (`oos_period[0] == default_period(...)[0]`, `oos_period[1] == S`) ;
    - `::test_oos_predictions_cover_test_segments_with_labels` (chaque ligne de test avec label défini, une fois, par
      le modèle de son segment) ;
    - `::test_financial_metrics_equal_metrics_compute` (référence `buy_hold` simulée sur la même période) ;
    - `::test_ml_metrics_and_calibration_present` ;
    - `::test_training_error_names_segment`.
  - Fichiers : `src/tradinghelper/models/train.py` (étapes walk-forward et évaluation de `train_family`),
    `tests/models/test_train.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T22** Modèle final et model card — R1, R6
  - Tests : `tests/models/test_train.py` :
    - `::test_final_model_window_is_last_train_years` (`train_period = [première séance >= S⁺ − train_years, S]`) ;
    - `::test_card_fields` (`session`, `git_sha`, `data_hash`, `recipe_hash`, `feature_set_version`, `features`,
      `params`, `backtest_config`, `n_iter`, segments avec `n_iter`, métriques, aucun statut) ;
    - `::test_card_validates_schema` ; `::test_oos_equity_is_walk_forward_curve` ;
    - `::test_train_family_deterministic` (deux appels → `TrainingResult` égaux).
  - Fichiers : `src/tradinghelper/models/train.py` (`TrainingResult`, fin de `train_family`),
    `tests/models/test_train.py`.
  - Fini quand : tests verts ; qualité verte.

## Registre et commande `th train`

- [ ] **T23** Écriture atomique d'un modèle — R6, R9, R10
  - Tests : `tests/models/test_registry.py` :
    - `::test_model_dir_contents` (`model.txt`, `model_card.json`, `oos_equity.json` ; entrée `candidate` ajoutée,
      `promotion: null`) ;
    - `::test_rerun_identical_unchanged` (aucune réécriture, mtime inchangé) ;
    - `::test_same_id_different_content_raises` (`ModelExistsError`) ;
    - `::test_model_too_large_raises_nothing_written` (`MAX_MODEL_BYTES` abaissé par monkeypatch) ;
    - `::test_failure_during_model_write_leaves_nothing`, `::test_failure_before_registry_leaves_nothing` (échecs
      simulés) ;
    - `::test_orphan_dir_reregistered_on_rerun` ; `::test_stale_tmp_dirs_cleaned`.
  - Fichiers : `src/tradinghelper/models/registry.py` (`write_model`, `ModelExistsError`, `ModelTooLargeError`,
    `MAX_MODEL_BYTES`), `tests/models/test_registry.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T24** Commande `th train` — R1, R15, R16
  - Tests : `tests/test_cli_train.py` (`TH_DATA_DIR`, `TH_MODELS_DIR`, `TH_CONFIG_DIR`, horloge et `git_sha` injectés) :
    - `::test_train_all_active_families`, `::test_train_single_family` ;
    - `::test_unknown_or_inactive_family_exits_2`, `::test_invalid_params_exit_2` ;
    - `::test_market_data_error_exits_1`, `::test_training_error_exits_1`, `::test_model_too_large_exits_1`,
      `::test_collision_exits_1` ;
    - `::test_writes_nothing_outside_models` (`data/portfolios/`, `data/signals/`, `data/runs/` intacts) ;
    - `::test_two_runs_identical_bytes` (`model.txt`, `oos_equity.json`, `model_card.json` : SHA-256 égaux) ;
    - `::test_summary_stdout`.
  - Fichiers : `src/tradinghelper/cli.py` (`train`, `_models_dir`), `tests/test_cli_train.py`.
  - Fini quand : tests verts ; `uv run th train --help` documente l'option ; qualité verte.

## Promotion et commande `th promote`

- [ ] **T25** Décision de promotion — R5
  - Tests : `tests/models/test_promote.py::test_promotion_table[beats|not_beats|refresh_equal|new_recipe_equal|percentile_074|percentile_075|excess_zero|excess_positive|no_champion|sharpe_none_candidate|sharpe_none_champion|common_period_too_short]`
    (cartes et courbes construites, résultat `promoted` et `failed` attendus),
    `::test_common_period_is_intersection`, `::test_sharpe_recomputed_on_common_period`.
  - Fichiers : `src/tradinghelper/models/promote.py` (`Candidate`, `common_period`, `evaluate_candidate`),
    `tests/models/test_promote.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T26** Transitions de statut et rétention — R8, R10
  - Tests : `tests/models/test_promote.py` :
    - `::test_promoted_becomes_champion_old_retired_history` ;
    - `::test_not_promoted_stays_candidate` ; `::test_promotion_result_recorded` ;
    - `::test_candidate_older_than_28_days_retired` (27 jours → reste ; 29 jours → `retired`) ;
    - `::test_single_champion` ; `::test_first_champion_history_from_null` ;
    - `::test_retention_keeps_5_latest_and_champion` (7 modèles, champion ancien conservé ; supprimés marqués
      `deleted`, `retired`).
  - Fichiers : `src/tradinghelper/models/promote.py` (`apply_promotion`, `select_deletions`),
    `tests/models/test_promote.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T27** Commande `th promote` — R7, R8, R10, R15
  - Tests : `tests/test_cli_promote.py` (registre et `baselines.json` construits sous `tmp_path`) :
    - `::test_promotes_and_writes_registry`, `::test_not_promoted_exits_0` ;
    - `::test_baselines_missing_exits_1`, `::test_baselines_mismatch_exits_1[period|data_hash|config]` (registre
      inchangé) ;
    - `::test_registry_missing_or_corrupted_exits_1`, `::test_no_model_exits_1`, `::test_already_evaluated_exits_0`
      (décision 2) ;
    - `::test_rerun_changes_nothing` ;
    - `::test_retention_deletes_dirs_marks_deleted` (registre écrit avant la suppression des dossiers) ;
    - `::test_writes_nothing_in_data`.
  - Fichiers : `src/tradinghelper/cli.py` (`promote`), `src/tradinghelper/models/registry.py` (`write_registry`,
    `delete_models`), `tests/test_cli_promote.py`.
  - Fini quand : tests verts ; `uv run th promote --help` documente l'option ; qualité verte.

## Critères globaux, extensibilité et performance

- [ ] **T28** Le pipeline apprend et ne s'illusionne pas — R1, R4, R5
  - Tests : `tests/models/test_learning.py` :
    - `::test_pipeline_learns_deterministic_label` (`label_fn` : `y = 1[ret_5 > 0]` de la même ligne ; AUC OOS > 0,95) ;
    - `::test_random_walk_auc_near_half_and_not_promoted` (fixture figée 5 tickers + benchmark × 12 ans, seed 7 ;
      `n_predictions >= 10 000` ; AUC ∈ [0,45 ; 0,55] ; `th train`, `th backtest random --n 20`, `th promote` en
      bout de chaîne → non promu ; le message d'échec affiche les trois conditions).
  - Fichiers : `tests/models/test_learning.py`, `tests/market_fixtures.py` (`random_walk_market`).
  - Fini quand : tests verts ; durée mesurée et notée dans le commit (marqueur `slow` si > 60 s, politique du plan) ;
    qualité verte.

- [ ] **T29** [P] Ajout d'une famille sans toucher au moteur — R14
  - Tests : `tests/models/test_train.py::test_dummy_family_trains_and_promotes` (famille factice de T10 injectée dans
    `FAMILIES` par monkeypatch + entrée de config → `th train` et `th promote` réussissent) ;
    `tests/test_repo_hygiene.py::test_backtest_does_not_import_models`,
    `::test_ml_classifier_has_no_family_specific_code` (aucune référence à `lightgbm` ni à `lgbm` dans
    `strategies/ml_classifier.py`).
  - Fichiers : `tests/models/test_train.py`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T30** Budgets de performance — R17
  - Tests : `tests/backtest/test_performance.py::test_ml_classifier_run_under_5s` (21 symboles × 2 520 séances,
    modèle chargé, cache construit hors chronométrage), `::test_fit_segment_under_30s` (20 tickers × 5 ans,
    hyperparamètres par défaut) ; sautés sous couverture comme les budgets existants.
  - Fichiers : `tests/backtest/test_performance.py`.
  - Fini quand : `uv run pytest tests/backtest/test_performance.py --no-cov` vert en local et dans l'étape CI
    « Performance » ; durées mesurées notées dans le commit ; qualité verte.

- [ ] **T31** [P] Hygiène : pureté des modules `models/` — R16, P9
  - Tests : `tests/test_repo_hygiene.py` :
    - `::test_f04_module_is_pure[models/dataset.py|models/evaluate.py|models/promote.py]` (imports autorisés listés) ;
    - `::test_train_module_does_no_io` (comme `test_reference_module_does_no_io`) ;
    - `::test_numpy_random_confined_to_random_trader` (existant, couvre `models/`) ;
    - `::test_provider_imports_confined[pandas]` (inchangé : aucun module `models/` n'importe pandas).
  - Fichiers : `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T32** Documentation — R15, R16
  - Tests : `tests/test_repo_hygiene.py::test_claude_md_documents_f06[th train|th promote|TH_MODELS_DIR|models/lgbm.py|seed]`,
    `::test_architecture_documents_f06_files[dataset.py|evaluate.py|family.py|lgbm.py|promote.py|train.py|oos_equity.json]`,
    `::test_docs_list_backtest_modules` (mis à jour si la ligne des modules purs change).
  - Fichiers : `README.md` (commandes `th train`, `th promote`, cycle candidat → champion), `CLAUDE.md` (commandes,
    modules purs `models/`, confinement de `lightgbm`, exception `seed` LightGBM, `TH_MODELS_DIR`),
    `specs/02-architecture.md` (fichiers de `models/`, `BuildContext`), `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T_final** Vérification : tous les critères d'acceptation de la spec (→ `/spec-verify F06`)
  - Fini quand : chaque case de la spec est cochée avec sa preuve (test ou commande) ;
    `uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90` vert ; un
    `th train` puis `th promote` sur les données réelles du dépôt mesure la durée (< 60 min, R17) et la taille de
    `model.txt` (< 2 Mo, R10) ; statut de la spec et de la roadmap mis à jour.

## Couverture des exigences
| Exigence | Tâches |
|---|---|
| R1 | T21, T22, T24, T28 |
| R2 | T1, T5, T6, T7, T14 |
| R3 | T7, T11, T14 |
| R4 | T8, T9, T21, T28 |
| R5 | T25, T28 |
| R6 | T3, T4, T17, T20, T22, T23 |
| R7 | T27 |
| R8 | T3, T26, T27 |
| R9 | T23 |
| R10 | T23, T26, T27 |
| R11 | T13 |
| R12 | T1, T12, T15, T17, T18 |
| R13 | T12, T16 |
| R14 | T2, T10, T29 |
| R15 | T24, T27, T32 |
| R16 | T2, T4, T11, T20, T24, T31, T32 |
| R17 | T30 |
| R18 | T1, T19 |
| Critères 1 et 2 | T28 |
| Contrat §5 | T3, T4 |
