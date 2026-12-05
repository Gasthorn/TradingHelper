# Tâches — F05 Stratégies baselines

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> Toutes les tâches tournent sous `--disable-socket` ; aucune ne fait d'appel réseau.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest`
> sortent en 0.
> Un commit par tâche (`feat(F05): T9 random trader draws (R7)`), sur la branche `feat/F05-baselines` (qui porte déjà la
> spec approuvée et le plan).

## Décision, configuration et contrat

- [x] **T1** ADR 0003 : backtests de référence commités — R14
  - Tests : aucun (document).
  - Fichiers : `specs/adr/0003-backtests-de-reference-commites.md` (template `specs/_templates/adr.md`).
  - Fini quand : l'ADR est au statut « Acceptée » et contient :
    - le contexte : P5 exclut les données dérivées, alors que F06, F08 et F10 ont besoin de la distribution ;
    - les options : recalcul à chaque déploiement, artefact de workflow, fichier commité (retenu) ;
    - la décision : `data/backtests/baselines.json`, réécrit par `weekly-train`, avec `git_sha` et `data_hash` ;
    - les conséquences : diff hebdomadaire d'environ 50 Ko, période vérifiée par F06, fichier régénérable à
      l'identique.

- [x] **T2** [P] Clé `train_years` — R4
  - Tests : `tests/test_config.py::test_train_years_default_5` (clé absente → 5),
    `::test_train_years_rejects[0|-1|1.5|true]`, `::test_repo_backtest_yaml_loads` (existant, fichier du dépôt avec la
    clé).
  - Fichiers : `src/tradinghelper/config.py` (`BacktestConfig.train_years`, docstring « F05 R4 »),
    `config/backtest.yaml` (clé commentée).
  - Fini quand : tests verts ; qualité verte.

- [x] **T3** Déplacer `Metrics` dans `schemas.py` (préparation du contrat §8) — R14
  - Tests : `tests/backtest/test_metrics.py::test_metrics_is_schemas_model` (`metrics.Metrics is schemas.Metrics`) ;
    tous les tests F04 existants inchangés et verts ; `tests/test_repo_hygiene.py::test_f04_module_is_pure` avec
    `tradinghelper.schemas` ajouté aux imports autorisés de `backtest/metrics.py`.
  - Fichiers : `src/tradinghelper/schemas.py` (`Metrics`, champs et contraintes identiques),
    `src/tradinghelper/backtest/metrics.py` (import et ré-export), `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; `uv run th schemas` ne change pas `schemas/portfolio.schema.json` ; qualité verte.

- [x] **T4** Contrat `BaselinesFile` (§8) et schémas générés — R14
  - Tests : `tests/test_schemas.py` :
    - `::test_baselines_file_valid_instance` (instance construite, aller-retour `model_dump(mode="json")`) ;
    - `::test_baselines_rules[...]`, paramétré sur :
      - longueur d'une liste de `random.metrics` différente de celle de `seeds` → refusé ;
      - `period` avec `start > end` → refusé ;
      - `data_hash` sans préfixe `sha256:` ou de longueur incorrecte → refusé ;
      - métrique inconnue dans `random.metrics` → refusé ;
      - `NaN` dans une métrique → refusé ;
      - `schema_version: 2` → refusé ;
    - `::test_baselines_model_registered` (`SCHEMA_MODELS["baselines"]`) ;
    - `::test_baselines_file_validates_json_schema` (`jsonschema`, Draft 2020-12) ;
    - `::test_generated_schemas_match_committed` (existant, liste des schémas attendus complétée).
  - Fichiers : `src/tradinghelper/schemas.py` (`MetricName`, `PercentileSummary`, `SimulationConfig`, `BaselineRun`,
    `RandomDistribution`, `BaselinesFile`, `SCHEMA_MODELS`), `schemas/baselines.schema.json` (`uv run th schemas`),
    `dashboard/src/types/baselines.ts` (`npm run gen:types`), `tests/test_schemas.py`.
  - Fini quand :
    - tests verts ;
    - `cd dashboard && npm run gen:types && git status --porcelain -- src/types` est vide après le commit ;
    - `npm run typecheck` vert ;
    - qualité verte.

## Classement

- [x] **T5** `random_percentile` et `HIGHER_IS_BETTER` — R17
  - Tests : `tests/backtest/test_ranking.py` :
    - `::test_above_all_is_1`, `::test_below_all_is_0`, `::test_ties_half_weight` ;
    - `::test_lower_is_better_inverted` ;
    - `::test_none_values_ignored`, `::test_none_or_empty_returns_none` ;
    - `::test_result_in_unit_interval` (hypothesis) ;
    - `::test_direction_table_matches_spec` (11 métriques ; `turnover`, `exposure`, `beta` absentes).
    `tests/test_repo_hygiene.py::test_f04_module_is_pure[backtest/ranking.py]` (imports autorisés : `__future__`,
    `typing`, `collections`, `math`, `numpy`, `tradinghelper.schemas`).
  - Fichiers : `src/tradinghelper/backtest/ranking.py`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T6** [P] `percentile_summary` — R14
  - Tests : `test_ranking.py::test_percentile_summary_equals_numpy` (`numpy.percentile`, `method="linear"`, P5 à P95),
    `::test_percentile_summary_ignores_none`, `::test_percentile_summary_all_none` (5 valeurs `None`),
    `::test_percentile_summary_single_value`.
  - Fichiers : `src/tradinghelper/backtest/ranking.py`.
  - Fini quand : tests verts ; qualité verte.

## Stratégies

- [x] **T7** Fonctions communes et harnais étendu — R9, R12
  - Tests :
    - `tests/strategies/test_common.py` :
      - `::test_candidates_exclude_benchmark_sorted` ;
      - `::test_held_only_positive_candidates` (quantité 0 et symbole hors univers exclus) ;
      - `::test_quoted_requires_bar_at_date` ;
      - `::test_equal_weights_sum_to_one_sorted` ;
      - `::test_equal_weights_empty` ;
    - `tests/backtest/test_look_ahead.py::test_harness_accepts_positions` (une stratégie honnête qui dépend des
      positions passe ; une stratégie fautive échoue encore) et tests existants inchangés.
  - Fichiers : `src/tradinghelper/strategies/_common.py`, `tests/support/look_ahead.py` (paramètre facultatif
    `positions`, défaut vide).
  - Fini quand : tests verts ; qualité verte.

- [x] **T8** `BuyHold` et `BuyHoldBenchmark` — R5, R6
  - Tests : `tests/strategies/test_buy_hold.py` (contextes construits, sans moteur) :
    - `::test_empty_portfolio_equal_weights_on_quoted`, `::test_none_once_invested`,
      `::test_no_quoted_candidate_returns_none`, `::test_benchmark_excluded`, `::test_reason_buy_hold` ;
    - `::test_spy_full_weight_when_empty`, `::test_spy_none_when_benchmark_not_quoted`,
      `::test_spy_none_when_any_position_held`.
  - Fichiers : `src/tradinghelper/strategies/buy_hold.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T9** Tirages de `RandomTrader` — R7
  - Tests : `tests/strategies/test_random_trader.py` :
    - `::test_draws_depend_only_on_seed_and_date` ;
    - `::test_call_order_irrelevant` (dates mélangées, instance neuve à chaque appel) ;
    - `::test_two_draws_consumed_per_candidate` (barre d'un candidat supprimée → tirages des suivants inchangés) ;
    - `::test_draws_match_reference_values` (`seed=42`, une date, valeurs figées) ;
    - `::test_trade_and_side_frequencies` (10 000 tirages : `p_trade` et 50/50 à ±3σ).
  - Fichiers : `src/tradinghelper/strategies/random_trader.py` (`RandomTrader.draws`).
  - Fini quand : tests verts ; qualité verte.

- [x] **T10** Décision de `RandomTrader` — R8
  - Tests : `test_random_trader.py::test_unchanged_set_returns_none`, `::test_buy_held_or_sell_unheld_no_effect`,
    `::test_unquoted_draw_ignored`, `::test_empty_set_all_cash`, `::test_equal_weights_on_new_set`,
    `::test_reason_random` (tirages contrôlés par la recherche d'une date qui donne le cas voulu, ou par une
    sous-classe de test qui fixe `draws`).
  - Fichiers : `src/tradinghelper/strategies/random_trader.py` (`RandomTrader.decide`).
  - Fini quand : tests verts ; qualité verte.

- [x] **T11** `SmaCross` — R10
  - Tests : `tests/strategies/test_sma_cross.py` :
    - `::test_no_weight_before_200th_bar` ;
    - `::test_golden_and_death_cross_dates` (fixture construite, dates calculées à la main) ;
    - `::test_equality_not_eligible` ;
    - `::test_unchanged_set_returns_none` ;
    - `::test_uses_close_not_adj_close` (fixture avec dividende : `adj_close ≠ close`, décision inchangée) ;
    - `::test_tail_sma_equals_full_series_sma` (égalité exacte avec `indicators.sma` sur la série complète) ;
    - `::test_unquoted_held_keeps_status` ;
    - `::test_reason_sma`.
  - Fichiers : `src/tradinghelper/strategies/sma_cross.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T12** Registre, `build` et validation des paramètres — R1, R2
  - Tests : `tests/strategies/test_registry.py` :
    - `::test_registry_has_four_baseline_types`, `::test_registry_is_read_only` ;
    - `::test_build_returns_configured_id[buy_hold|buy_hold_spy|random_trader|sma_cross]` ;
    - `::test_unknown_type_raises` ;
    - `::test_invalid_params_raise[unexpected_param|seed_missing|seed_negative|seed_bool|seed_str|p_trade_zero|p_trade_gt_1|id_mismatch]`
      (message contenant `id` et champ) ;
    - `::test_seed_copied_to_strategy` (`random_s7.seed == 7`, `None` pour les autres) ;
    - `::test_baselines_satisfy_strategy_protocol`, `::test_fit_is_noop`.
  - Fichiers : `src/tradinghelper/strategies/registry.py`, `src/tradinghelper/strategies/__init__.py` (ré-exports).
  - Fini quand : tests verts ; qualité verte.

- [x] **T13** [P] Config par défaut des baselines — R3
  - Tests : `test_registry.py::test_default_config_has_four_active_baselines`,
    `::test_default_config_entries_build` (`load_config()` du dépôt, puis `build` de chaque entrée).
  - Fichiers : `config/strategies.yaml` (4 entrées commentées : `buy_hold`, `buy_hold_spy`, `random_s42`,
    `sma_cross`).
  - Fini quand : tests verts ; `uv run th --help` toujours en code 0 ; qualité verte.

- [x] **T14** Anti-look-ahead de chaque type du registre — R12
  - Tests : `tests/strategies/test_baselines_look_ahead.py::test_registry_type_has_no_look_ahead[<type>-empty|held]`
    (dates échantillonnées dont la 200ᵉ barre ; seeds 0 et 42 pour `random_trader` ; portefeuille vide et détenu).
  - Fichiers : test seulement (la boucle porte sur `REGISTRY`, donc tout type ajouté par F06 sera couvert).
  - Fini quand : tests verts ; une baseline volontairement fautive (fuite par `ndarray.base`, test local temporaire)
    fait échouer le test, puis cette fuite est retirée ; qualité verte.

- [x] **T15** Baselines dans le moteur : comportement et reprise — R5, R6, R9, R10
  - Tests :
    - `tests/strategies/test_buy_hold.py` (avec `engine.run`) :
      - `::test_missing_first_day_ticker_never_bought` ;
      - `::test_none_once_invested_despite_drift` ;
      - `::test_dividend_kept_in_cash` ;
      - `::test_no_other_baseline_holds_benchmark` (4 baselines sur la fixture) ;
    - `tests/strategies/test_sma_cross.py::test_first_position_at_201st_open` ;
    - `tests/strategies/test_baselines_resume.py` :
      - `::test_resume_equals_single_run[<type>-<coupure>]` (aller-retour JSON `to_file`/`from_file`, une coupure
        avec ordres en attente) ;
      - `::test_same_decision_fresh_instance[<type>]` ;
      - `::test_random_s42_twice_same_curve`.
  - Fichiers : `tests/market_fixtures.py` (fixture avec un ticker sans barre au premier jour et un dividende).
  - Fini quand : tests verts ; qualité verte.

- [x] **T16** Budget de performance des baselines — R11
  - Tests : `tests/backtest/test_performance.py::test_baseline_run_under_2s[buy_hold|buy_hold_spy|random_s42|sma_cross]`
    (21 symboles × 2 520 séances, même fixture que F04 R21).
  - Fichiers : `tests/backtest/test_performance.py` ; optimisation dans `strategies/` si nécessaire (fenêtre de queue
    de `sma_cross`).
  - Fini quand : tests verts, durée mesurée et notée dans le message de commit ; qualité verte.

## Backtest de référence

- [x] **T17** Première séance de test partagée avec le walk-forward — R13
  - Tests : `tests/backtest/test_walk_forward.py::test_first_test_session_is_first_segment_start`,
    `::test_first_test_session_without_session_raises`, `::test_first_data_date_includes_benchmark` ; tests
    walk-forward existants inchangés.
  - Fichiers : `src/tradinghelper/backtest/walk_forward.py` (`first_data_date` public, `first_test_session`,
    `split_segments` qui les réutilise sans changement de comportement).
  - Fini quand : tests verts ; qualité verte.

- [x] **T18** [P] Chemin et empreinte des données — R14
  - Tests : `tests/data/test_storage.py::test_baselines_path`, `::test_prices_data_hash_reference_value` (valeur
    calculée à la main sur deux petits fichiers), `::test_prices_data_hash_changes_with_bytes`,
    `::test_prices_data_hash_order_independent_of_input`.
  - Fichiers : `src/tradinghelper/data/storage.py` (`baselines_path`, `prices_data_hash`).
  - Fini quand : tests verts ; qualité verte.

- [x] **T19** `run_reference` — R13, R14
  - Tests : `tests/backtest/test_reference.py` :
    - `::test_runs_buy_hold_active_baselines_and_seeds` ;
    - `::test_buy_hold_always_present_and_deduplicated` (absent de la config, ou présent) ;
    - `::test_reference_curve_is_buy_hold` (`excess_vs_buy_hold` de `buy_hold` = 0) ;
    - `::test_default_period_matches_walk_forward_first_segment`, `::test_explicit_period_respected` ;
    - `::test_benchmark_series_is_adj_close` ;
    - `::test_file_contents` (période simulée, config, seeds `0..4`, 5 valeurs par métrique, `random_s42` présent,
      baselines triées par `strategy_id`) ;
    - `::test_percentiles_equal_numpy` ;
    - `::test_run_exception_propagates`.
    `tests/test_repo_hygiene.py::test_reference_module_does_no_io`.
  - Fichiers : `src/tradinghelper/backtest/reference.py` (`ReferenceError`, `default_period`, `benchmark_series`,
    `run_reference`), `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T20** Test de cohérence random / Buy & Hold — R13
  - Tests : `tests/backtest/test_reference_coherence.py::test_median_random_cagr_close_to_buy_hold` (5 tickers × 10 ans,
    marche géométrique seedée, même dérive ; frais, slippage et `min_rebalance` nuls ; seeds 0..99 ;
    `|médiane − buy_hold| < 3 pts`).
  - Fichiers : `tests/market_fixtures.py` (`gbm_market`). Si la durée mesurée dépasse 60 s (décision 4 du plan) :
    marqueur `slow` déclaré dans `pyproject.toml`, exclu par défaut (`addopts`), et étape CI qui l'exécute dans
    `.github/workflows/ci.yml`, vérifiée par `tests/test_repo_hygiene.py::test_ci_runs_slow_tests`.
  - Fini quand : test vert ; durée mesurée notée dans le message de commit ; qualité verte.

- [x] **T21** Commande `th backtest random` : chemin nominal — R13, R14, R16
  - Tests : `tests/test_cli_backtest.py` (`TH_DATA_DIR` sur fixtures, `cli._now` et `cli._git_sha` injectés) :
    - `::test_random_writes_baselines_file` (code 0, fichier valide par son modèle et son JSON Schema, résumé stdout) ;
    - `::test_options_n_p_trade_start_end` ;
    - `::test_two_runs_identical_bytes` ;
    - `::test_help_lists_random`.
  - Fichiers : `src/tradinghelper/cli.py` (sous-application `backtest`, commande `random`).
  - Fini quand : tests verts ; `uv run th backtest random --help` en code 0 ; qualité verte.

- [x] **T22** Commande `th backtest random` : erreurs et absence d'effets de bord — R15, R2
  - Tests : `test_cli_backtest.py` :
    - `::test_corrupted_price_file_exits_1_file_unchanged` ;
    - `::test_failing_run_exits_1_no_partial_file` (stratégie injectée qui lève) ;
    - `::test_invalid_args_exit_2[n_0|p_trade_0|p_trade_gt_1|start_after_end|bad_date|no_session]` ;
    - `::test_invalid_strategy_config_exits_2` ;
    - `::test_writes_nothing_else` (empreintes de `data/` avant et après, hors `backtests/`).
  - Fichiers : `src/tradinghelper/cli.py`.
  - Fini quand : tests verts ; qualité verte.

## Documentation et hygiène

- [ ] **T23** Documentation et hygiène — R7, R12, R13
  - Tests : `tests/test_repo_hygiene.py` :
    - `::test_numpy_random_confined_to_random_trader` (aucun autre module de `src/` n'importe `numpy.random` ni
      `random`) ;
    - `::test_docs_list_backtest_modules` (mis à jour : `backtest/ranking.py` cité parmi les modules purs) ;
    - `::test_readme_documents_available_commands` (existant ; `th backtest random` présent).
  - Fichiers :
    - `README.md` : section `th backtest random` (options, codes de sortie, fichier produit, sensibilité des
      trajectoires aléatoires à l'univers) ;
    - `CLAUDE.md` : commande `uv run th backtest random`, `backtest/ranking.py` pur, `backtest/reference.py` ;
    - `specs/02-architecture.md` : arborescence `strategies/` (`registry.py`, `_common.py`) et `backtest/`
      (`ranking.py`, `reference.py`).
  - Fini quand : tests verts ; la couverture de `backtest/` et `strategies/` est ≥ 90 %
    (`uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90`) ; qualité verte.

- [ ] **T_final** Vérification : tous les critères d'acceptation de la spec (→ `/spec-verify F05`)

## Couverture exigences → tâches
| Exigence | Tâches |
|---|---|
| R1 Registre, protocole | T12 |
| R2 Validation des paramètres, code 2 | T12, T22 |
| R3 Config par défaut | T13 |
| R4 `train_years` | T2 |
| R5 `buy_hold` | T8, T15 |
| R6 `buy_hold_spy` | T8, T15 |
| R7 Tirages du random trader | T9, T23 |
| R8 Décision du random trader | T10 |
| R9 Sans état, reprise | T7, T15 |
| R10 `sma_cross` | T11, T15 |
| R11 Performance | T16 |
| R12 Anti-look-ahead | T7, T14, T23 |
| R13 `th backtest random`, période | T17, T19, T20, T21, T23 |
| R14 Fichier `baselines.json` | T1, T3, T4, T6, T18, T19, T21 |
| R15 Codes de sortie, pas d'effet de bord | T22 |
| R16 Déterminisme octet pour octet | T21 |
| R17 `random_percentile` | T5 |

17/17 exigences couvertes.

## Couverture critères d'acceptation → tâches
| Critère (spec) | Tâches |
|---|---|
| Registre, `build`, erreurs de config, code 2 | T12, T22 |
| `config/strategies.yaml` : 4 baselines actives qui se construisent | T13 |
| `train_years` : défaut 5, refus de 0 | T2 |
| Anti-look-ahead de chaque type | T7, T14 |
| `buy_hold` : ticker manquant, `None` après dérive, dividende en cash | T8, T15 |
| `buy_hold_spy` : seul détenteur du benchmark | T8, T15 |
| `random_trader` : indépendance de l'ordre, trous, `None` | T9, T10 |
| `random_s42` identique deux fois ; reprise == run en une fois | T15 |
| `sma_cross` : 200ᵉ/201ᵉ barre, croisements, égalité, `close` | T11, T15 |
| Performance < 2 s par baseline | T16 |
| Cohérence médiane random / Buy & Hold | T20 |
| `th backtest random --n 5` : fichier, schéma, contenu, période | T4, T19, T21 |
| Fichier corrompu, run en échec, arguments invalides, aucun autre fichier écrit | T22 |
| Deux exécutions → octets identiques | T21 |
| `random_percentile` sur cas construits | T5 |
| Couverture ≥ 90 % en CI | T23 |

16/16 critères couverts.
