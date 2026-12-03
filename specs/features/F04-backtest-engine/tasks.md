# Tâches — F04 Moteur de backtest & métriques

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> Toutes les tâches tournent sous `--disable-socket` ; aucune ne fait d'appel réseau.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest`
> sortent en 0.
> Un commit par tâche (`feat(F04): T3 PortfolioFile contract (R15)`), sur une branche `feat/F04-backtest-engine`
> partie de `main` après la fusion de la PR #14.

## Décision et configuration

- [x] **T1** ADR 0002 : actions sur titres dans le moteur — R12, R14
  - Tests : aucun (document).
  - Fichiers : `specs/adr/0002-actions-sur-titres-moteur.md` (template `specs/_templates/adr.md`).
  - Fini quand : l'ADR est au statut « Acceptée » et contient :
    - le contexte (prix §2 ajustés des splits seulement, réécriture d'historique par F01 R4) ;
    - les options : prix entièrement ajustés, table d'actions sur titres ingérée depuis yfinance, option retenue ;
    - la décision : dividendes dérivés de `adj_close / close`, splits détectés par `last_close` avec le seuil de 1 % ;
    - les conséquences : bruit d'arrondi des cours faibles, split inférieur à 1 % confondu avec une révision.

- [x] **T2** [P] Clés `min_rebalance` et `risk_free_rate` — R17
  - Tests : `tests/test_config.py::test_backtest_new_keys_defaults` (clés absentes → 0.02 et 0.0),
    `::test_min_rebalance_bounds[1.0|-0.1]` (refusés), `::test_risk_free_rate_finite[nan|inf]` (refusés),
    `::test_repo_backtest_yaml_loads` (fichier du dépôt avec les nouvelles clés).
  - Fichiers : `src/tradinghelper/config.py` (`BacktestConfig` ; docstring « sémantique : F04 R9, R17 »),
    `config/backtest.yaml` (clés commentées).
  - Fini quand : tests verts ; qualité verte.

- [x] **T3** Contrat `PortfolioFile` (§3) et schémas générés — R15
  - Tests : `tests/test_schemas.py` :
    - `::test_portfolio_contract_example_valid` (exemple du §3) ;
    - `::test_portfolio_rules[...]`, paramétré sur :
      - `qty` négative ou fractionnaire, `cash < 0` → refusés ;
      - `equity_curve` dont une ligne n'a pas 3 éléments → refusé ;
      - `realized_pnl` renseigné sur un `BUY` → refusé ;
      - `from_model_id` renseigné hors `model_switch` → refusé ;
      - `type` d'événement inconnu → refusé ;
      - `schema_version: 2` → refusé ;
    - `::test_portfolio_model_registered` (`SCHEMA_MODELS["portfolio"]`) ;
    - `::test_generated_schemas_match_committed` (existant).
  - Fichiers : `src/tradinghelper/schemas.py` (`PortfolioPosition`, `PortfolioTrade`, `PendingOrderModel`,
    `PortfolioEvent`, `PortfolioFile`, `SCHEMA_MODELS`), `schemas/portfolio.schema.json` (`uv run th schemas`),
    `dashboard/src/types/portfolio.ts` (`npm run gen:types`), liste des schémas attendus dans `tests/test_schemas.py`.
  - Fini quand :
    - tests verts ;
    - `cd dashboard && npm run gen:types && git status --porcelain -- src/types` est vide après le commit ;
    - `npm run typecheck` vert ;
    - qualité verte.

## Données de marché

- [x] **T4** `MarketData` : construction et colonnes — R1
  - Tests : `tests/data/test_market.py` :
    - `::test_from_prices_columns_and_dates` ;
    - `::test_columns_read_only` (`ValueError` à l'écriture) ;
    - `::test_symbols_universe_benchmark_sorted` ;
    - `::test_last_date_is_max` ;
    - `::test_tradable_is_universe_and_benchmark` ;
    - `::test_bar_by_date_and_index` (`bar` renvoie `None` sans barre ce jour) ;
    - `::test_unknown_symbol_raises`.
  - Fichiers : `src/tradinghelper/data/market.py` (`Column`, `PriceHistory`, `MarketData.from_prices`, accesseurs,
    `LookAheadError`, `MarketDataError`), `tests/market_fixtures.py` (constructeurs synthétiques : prix plats, trous,
    dividende, split, en s'appuyant sur `tests/synthetic.py`).
  - Fini quand : tests verts ; `test_repo_hygiene.py::test_f04_module_is_pure[data/market.py]` est vert (aucun import de `pathlib`,
    `os`, `storage`, `pandas` ; pas d'`open`).

- [x] **T5** `MarketDataView` et `truncated` — R1, R4
  - Tests : `tests/data/test_market.py` :
    - `::test_view_bounds_inclusive[until|since]` ;
    - `::test_view_shares_memory` (`np.shares_memory`) ;
    - `::test_view_is_price_history` (protocole) ;
    - `::test_view_lookahead[bar_after_until|bar_at_len|bar_at_far|bar_before_since]` (`LookAheadError`) ;
    - `::test_view_negative_index_stays_in_view` (index négatif compté depuis la fin de la vue, jamais au-delà
      de `until` ; trop négatif → `IndexError`) ;
    - `::test_view_columns_end_at_until` ;
    - `::test_view_until_not_a_session` ;
    - `::test_truncated_is_physical_copy` (`not np.shares_memory`, `.base` ne contient aucune barre future) ;
    - `::test_view_creation_constant_time` (création sur 100 et 10 000 barres, rapport des durées < 5).
  - Fichiers : `src/tradinghelper/data/market.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T6** Extraire `quality.check_file` — R2
  - Tests : `tests/data/test_quality.py::test_check_file_matches_validate_file[...]` (mêmes violations que
    `validate_file` sur chaque fixture de `tests/fixtures/validate/` et sur un fichier conforme) ; **tous les tests F02
    existants inchangés**.
  - Fichiers : `src/tradinghelper/data/quality.py` (`check_file`, `_check_header` et `_errors` déplacés),
    `src/tradinghelper/data/validate.py` (délègue).
  - Fini quand : la suite complète `tests/data/` et `tests/test_cli_validate.py` est verte sans modification des tests
    F02 ; `test_quality_module_is_pure` vert ; qualité verte.

- [x] **T7** `storage.load_market_data` — R2
  - Tests : `tests/data/test_storage.py` :
    - `::test_load_market_data_ok` (univers + benchmark, données égales aux fichiers) ;
    - `::test_blocking_violation_raises_listing_all` (deux fichiers fautifs → deux entrées, aucune donnée renvoyée) ;
    - `::test_after_last_session_uses_given_s` ;
    - `::test_missing_universe_file_listed` ;
    - `::test_missing_benchmark_raises` ;
    - `::test_extra_symbols_loaded_and_not_tradable` ;
    - `::test_missing_extra_symbol_listed`.
  - Fichiers : `src/tradinghelper/data/storage.py`.
  - Fini quand : tests verts ; qualité verte.

## Stratégie

- [x] **T8** [P] `TargetWeights` et `validate_weights` — R5
  - Tests : `tests/strategies/test_base.py` :
    - `::test_invalid_weights[negative|nan|inf|sum_gt_1|unknown_symbol]` (`InvalidTargetWeights`) ;
    - `::test_sum_equal_one_plus_tolerance_accepted` (`1 + 1e-10`) ;
    - `::test_weights_immutable` (copie défensive : modifier le dict source ne change rien) ;
    - `::test_reasons_optional`.
  - Fichiers : `src/tradinghelper/strategies/__init__.py`, `src/tradinghelper/strategies/base.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T9** `DecisionContext` et protocole `Strategy` — R3, R4
  - Tests : `tests/strategies/test_base.py` :
    - `::test_context_has_exactly_six_attributes` (`dataclasses.fields`, `__slots__`, pas de `__dict__`) ;
    - `::test_context_exposes_no_labels_nor_full_data` (aucun attribut de type `MarketData` ni nommé `label*` /
      `dir_*` ; `data` est une `MarketDataView`) ;
    - `::test_context_frozen` ;
    - `::test_minimal_strategy_satisfies_protocol` (vérification mypy via `assert_type` dans le test).
  - Fichiers : `src/tradinghelper/strategies/base.py`.
  - Fini quand : tests verts ; qualité verte.

## Briques du moteur

- [x] **T10** `costs.py` : prix d'exécution, frais, réduction des achats — R9
  - Tests : `tests/backtest/test_costs.py` :
    - `::test_execution_price_slippage[buy|sell]` (arrondi à 4 décimales) ;
    - `::test_fees_rounding` (commission fixe + proportionnelle, au centime) ;
    - `::test_fit_buys_all_fit_unchanged` ;
    - `::test_fit_buys_prorata_then_alphabetical` (cas calculé à la main) ;
    - `::test_fit_buys_zero_qty_dropped` ;
    - `::test_fit_buys_never_negative_cash` (hypothesis).
  - Fichiers : `src/tradinghelper/backtest/__init__.py`, `src/tradinghelper/backtest/costs.py`.
  - Fini quand : tests verts ; `test_repo_hygiene.py::test_f04_module_is_pure[backtest/costs.py]` vert ; qualité verte.

- [x] **T11** Seuil de couverture en CI — R22
  - Tests : `tests/test_repo_hygiene.py::test_ci_python_job_runs_quality_gates` (attend
    `uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90`),
    `::test_direct_dependencies_declared` (existant, `pytest-cov` dans `dev`).
  - Fichiers : `pyproject.toml`, `uv.lock` (`uv add --dev pytest-cov`), `.github/workflows/ci.yml` (étape Tests),
    `CLAUDE.md` et `README.md` (commande de tests avec couverture).
  - Fini quand :
    - `uv lock --check` vert ;
    - la commande de couverture sort en 0 en local (backtest/ et strategies/ ≥ 90 % à ce stade) ;
    - qualité verte.

- [x] **T12** `PortfolioState` et conversion vers `PortfolioFile` — R15, R16, R13
  - Tests : `tests/backtest/test_state.py` :
    - `::test_initial_state` (`as_of` à `None`, cash = capital, `seed` recopié, courbes vides) ;
    - `::test_roundtrip_exact` (hypothesis : `from_file(to_file(s)) == s`, y compris via `model_dump_json` puis
      `model_validate_json`) ;
    - `::test_file_validates_json_schema` (`jsonschema` Draft 2020-12 sur `schemas/portfolio.schema.json`) ;
    - `::test_positions_sorted_by_symbol` ;
    - `::test_state_immutable`.
  - Fichiers : `src/tradinghelper/backtest/state.py`.
  - Fini quand : tests verts ; qualité verte.

## Moteur

- [x] **T13** Boucle de séances, valorisation, `None` — R6, R7, R5
  - Tests : `tests/backtest/test_engine.py` :
    - `::test_first_session_equity_is_capital` ;
    - `::test_equity_curve_has_cash_column` ;
    - `::test_holidays_not_simulated` ;
    - `::test_end_clipped_to_last_date` ;
    - `::test_start_after_end_raises` ;
    - `::test_no_session_raises` ;
    - `::test_out_of_calendar_range_raises` ;
    - `::test_none_keeps_positions_despite_drift` (stratégie qui renvoie toujours `None`, aucun trade) ;
    - `::test_missing_bar_valued_at_last_close` ;
    - `::test_decide_receives_view_bounded_to_t` (stratégie qui enregistre `ctx.data.until`).
  - Fichiers : `src/tradinghelper/backtest/engine.py` (`run`, `EngineError`, alignement des matrices `open`, clôture de
    référence).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T14** Décision → ordres en attente — R8, R5
  - Tests : `tests/backtest/test_engine.py` :
    - `::test_target_qty_floor_on_close_t` ;
    - `::test_last_decision_left_pending` ;
    - `::test_min_rebalance_skips_small_change` (écart de 1 %) ;
    - `::test_min_rebalance_never_blocks_entry_or_exit` ;
    - `::test_symbol_without_reference_close_ignored` (IPO tardive) ;
    - `::test_held_non_tradable_liquidated` ;
    - `::test_held_absent_from_market_data_raises` ;
    - `::test_reason_default_rebalance_or_given` ;
    - `::test_invalid_weights_propagate` (`InvalidTargetWeights`).
  - Fichiers : `src/tradinghelper/backtest/engine.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T15** Exécution à l'ouverture, `avg_cost`, `realized_pnl` — R9, R10, R11
  - Tests : `tests/backtest/test_engine.py` :
    - `::test_order_decided_t_executed_open_t_plus_1` (prix `round(open × (1 ± s), 4)`, frais R9) ;
    - `::test_sells_before_buys` (la vente finance l'achat) ;
    - `::test_buys_reduced_when_cash_short` (via `fit_buys_to_cash`) ;
    - `::test_zero_qty_order_not_charged` ;
    - `::test_order_cancelled_without_open` (événement `order_cancelled`, pas de report) ;
    - `::test_sell_capped_to_held` ;
    - `::test_avg_cost_and_realized_pnl_sequence` (achat, achat, vente partielle, vente totale) ;
    - `::test_buy_and_hold_no_dividend_exact` (critère Buy & Hold, 1e-9).
  - Fichiers : `src/tradinghelper/backtest/engine.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T16** Dividendes — R12
  - Tests : `tests/backtest/test_engine.py` :
    - `::test_dividend_credited_on_ex_date` (montant calculé à la main, événement `dividend`, crédité avant
      l'exécution) ;
    - `::test_dividend_only_for_positions_held_at_previous_close` ;
    - `::test_rounding_noise_is_not_dividend` (variation de `f` < `5e-4`) ;
    - `::test_zero_amount_dividend_ignored` (pas de crédit ni d'événement) ;
    - `::test_dividend_uses_previous_symbol_row_across_gap`.
  - Fichiers : `src/tradinghelper/backtest/engine.py` (matrice des dividendes, `DIVIDEND_MIN_RATIO`).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T17** Invariants et déterminisme — R7, R11, R16
  - Tests : `tests/backtest/test_engine_properties.py` :
    - `::test_invariants_hold_every_session` (hypothesis : poids aléatoires seedés, trous, prix, frais ; à chaque séance
      `cash + Σ qty × c == E` à 1e-6, `cash == equity_curve[-1][2]`, `cash >= 0`, `qty` entiers `>= 0`) ;
    - `::test_two_runs_equal` ;
    - `::test_seed_copied_from_strategy`.

    Ajouter aussi `tests/test_repo_hygiene.py::test_backtest_never_imports_random` (ni `random` ni
    `numpy.random` dans `backtest/`).
  - Fichiers : tests seulement (correctifs éventuels dans `engine.py`).
  - Fini quand : tests verts sur au moins 200 exemples hypothesis ; qualité verte.

- [ ] **T18** Reprise incrémentale — R13, R15
  - Tests : `tests/backtest/test_resume.py` :
    - `::test_resume_equals_single_run[cut_points]` (au moins 5 coupures, dont une avec `pending_orders` non vides et
      une juste avant un dividende ; état passé par `to_file` puis JSON, puis `from_file`) ;
    - `::test_end_equals_as_of_returns_same` ;
    - `::test_end_before_as_of_raises` ;
    - `::test_start_with_state_raises` ;
    - `::test_input_state_not_mutated` ;
    - `::test_initial_state_starts_at_inception` (`state=PortfolioState.initial(...)`, `start=None`).
  - Fichiers : `src/tradinghelper/backtest/engine.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T19** Splits et révisions à la reprise — R14
  - Tests : `tests/backtest/test_resume.py` :
    - `::test_split_4_for_1` (`qty × 4`, `avg_cost / 4`, événement `split`, equity inchangée à 1e-6) ;
    - `::test_reverse_split_cash_in_lieu` (1:3, reliquat crédité sans frais) ;
    - `::test_small_revision_is_not_split` (0,5 %) ;
    - `::test_pending_orders_scaled_by_split` ;
    - `::test_missing_as_of_bar_raises` ;
    - `::test_history_not_rewritten` (`equity_curve` et `trades` passés inchangés).
  - Fichiers : `src/tradinghelper/backtest/engine.py` (`SPLIT_REVISION_TOLERANCE`), `tests/market_fixtures.py`
    (réécriture d'historique simulant F01 R4).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T20** Harnais anti-look-ahead — R3, R4
  - Tests : `tests/backtest/test_look_ahead.py` :
    - `::test_spy_strategy_raises[by_date|by_index]` ;
    - `::test_fit_spy_never_sees_beyond_until` ;
    - `::test_harness_passes_on_honest_strategy` ;
    - `::test_harness_fails_on_leaky_strategy` (fuite par `ndarray.base` → `AssertionError` du harnais).
  - Fichiers : `tests/support/__init__.py`, `tests/support/look_ahead.py` (`SpyStrategy`, `LeakyStrategy`,
    `assert_no_look_ahead(factory, market_data, dates)`, docstring indiquant l'usage par F05 et F06).
  - Fini quand : tests verts ; qualité verte.

## Métriques

- [ ] **T21** [P] Rendements, volatilité, Sharpe, Sortino, CAGR — R18, R19
  - Tests : `tests/backtest/test_metrics.py` :
    - `::test_reference_fixture[total_return|cagr|volatility|sharpe|sortino]` (valeurs exactes en `fractions`, 1e-9,
      avec `rf ≠ 0`) ;
    - `::test_degenerate[single_point|flat]` → `None`.
  - Fichiers : `src/tradinghelper/backtest/metrics.py` (`Metrics`, `compute`), `tests/fixtures/metrics/` si
    nécessaire.
  - Fini quand : tests verts ; `test_repo_hygiene.py::test_f04_module_is_pure[backtest/metrics.py]` vert ; qualité verte.

- [ ] **T22** Drawdown, Calmar, hit rate, turnover, exposition — R18, R19
  - Tests : `tests/backtest/test_metrics.py` :
    - `::test_reference_fixture[max_drawdown|max_drawdown_duration|calmar|hit_rate|turnover|exposure]` ;
    - `::test_drawdown_duration_until_recovery_or_end` ;
    - `::test_degenerate[no_sell|no_drawdown]` → `None`.
  - Fichiers : `src/tradinghelper/backtest/metrics.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T23** Bêta, alpha, excès vs Buy & Hold, jamais `NaN` — R18, R19
  - Tests : `tests/backtest/test_metrics.py` :
    - `::test_reference_fixture[beta|alpha|excess_vs_buy_hold]` ;
    - `::test_beta_alpha_on_common_dates` (benchmark avec dates manquantes) ;
    - `::test_degenerate[no_reference|flat_benchmark]` → `None` ;
    - `::test_never_nan` (hypothesis : courbes, trades, benchmark arbitraires → aucun `NaN` ni infini).
  - Fichiers : `src/tradinghelper/backtest/metrics.py`.
  - Fini quand : tests verts ; qualité verte.

## Walk-forward

- [ ] **T24** Arithmétique de dates et découpage en segments — R20
  - Tests : `tests/backtest/test_walk_forward.py` :
    - `::test_add_months_end_of_month` (31/01 + 1 mois, 29/02 + 12 mois) ;
    - `::test_segments_contiguous_cover_period` (8 ans, `train_years=5`, `test_months=3`) ;
    - `::test_first_segment_after_train_years` ;
    - `::test_last_segment_truncated` ;
    - `::test_step_ne_test_raises`.
  - Fichiers : `src/tradinghelper/backtest/walk_forward.py` (`add_months`, `add_years`, `Segment`, fonction de
    découpage).
  - Fini quand : tests verts ; qualité verte.

- [ ] **T25** `walk_forward.run` : ré-entraînement et run continu — R20, R3
  - Tests : `tests/backtest/test_walk_forward.py` :
    - `::test_fit_view_bounded_both_sides` (stratégie espionne : jamais de barre `> until` ni `< train_start`) ;
    - `::test_new_strategy_per_segment` ;
    - `::test_equals_manual_chained_runs` ;
    - `::test_result_lists_segments`.
  - Fichiers : `src/tradinghelper/backtest/walk_forward.py` (`run`, `WalkForwardResult`).
  - Fini quand : tests verts ; qualité verte.

## Performance et documentation

- [ ] **T26** Budget de performance — R21
  - Tests : `tests/backtest/test_performance.py::test_run_21_symbols_2520_sessions_under_2s` (données synthétiques
    seedées, stratégie à poids aléatoires seedés qui rééquilibre chaque séance ; mesure de `run` seul).
  - Fichiers : test ; optimisation éventuelle de `engine.py` (profilage avec `cProfile`, pas de nouvelle dépendance).
  - Fini quand : le test est vert en local, avec une durée mesurée inférieure à 1 s visée (affichée dans le message
    d'assertion), et vert en CI.

- [ ] **T27** Documentation et hygiène — R16, R22
  - Tests : `tests/test_repo_hygiene.py::test_docs_list_backtest_modules` (`CLAUDE.md` et `02-architecture.md` citent
    `data/market.py`, `backtest/costs.py`, `backtest/metrics.py` parmi les modules purs et le harnais
    `tests/support/look_ahead.py`).
  - Fichiers : `CLAUDE.md` (modules purs, harnais anti-look-ahead obligatoire pour toute stratégie, commande de tests
    avec couverture), `specs/02-architecture.md` (arborescence `backtest/`, `strategies/base.py`), `README.md`
    (section moteur de backtest : API, pas de CLI avant F05).
  - Fini quand : tests verts ; la couverture de `backtest/` et `strategies/` est ≥ 90 % ; qualité verte.

- [ ] **T_final** Vérification : tous les critères d'acceptation de la spec (→ `/spec-verify F04`)
  - Fini quand : chaque critère est coché avec sa preuve (test ou commande), la CI de la PR est verte et le statut passe
    à ✔️ Done dans la spec et dans `roadmap.md`.

## Couverture exigences → tâches
| Exigence | Tâches |
|---|---|
| R1 `MarketData`, vue sans copie | T4, T5 |
| R2 Chargement, règles bloquantes F02, `missing` | T6, T7 |
| R3 Protocole `Strategy`, `fit` sur une vue | T9, T20, T25 |
| R4 `DecisionContext`, `LookAheadError` | T5, T9, T20 |
| R5 `TargetWeights`, `None` | T8, T13, T14 |
| R6 Boucle et ordre des étapes | T13 |
| R7 Valorisation, invariant | T13, T17 |
| R8 Calcul des ordres | T14 |
| R9 Exécution, slippage, frais, réduction | T10, T15 |
| R10 `avg_cost`, `realized_pnl` | T15 |
| R11 Jamais de cash ou de quantité négatifs | T15, T17 |
| R12 Dividendes | T1, T16 |
| R13 Reprise incrémentale | T12, T18 |
| R14 Splits et révisions | T1, T19 |
| R15 `PortfolioState` ↔ `PortfolioFile` | T3, T12, T18 |
| R16 Déterminisme, `seed` | T12, T17, T27 |
| R17 Configuration | T2 |
| R18 Métriques | T21, T22, T23 |
| R19 `None` si indéfini | T21, T22, T23 |
| R20 Walk-forward | T24, T25 |
| R21 Performance | T26 |
| R22 Couverture | T11, T27 |

22/22 exigences couvertes.

## Couverture critères d'acceptation → tâches
| Critère (spec) | Tâches |
|---|---|
| `load_market_data` : violation, fichier absent, benchmark absent, vue sans copie | T5, T7 |
| `SpyStrategy` → `LookAheadError` ; espion de `fit` | T20 |
| Harnais `assert_no_look_ahead` (honnête / fautive) | T20 |
| `DecisionContext` sans labels ni données complètes | T9 |
| `TargetWeights` invalides ; `None` sans ordre | T8, T13 |
| Exécution à `open_{t+1}`, ordres en attente, `start > end` | T13, T14, T15 |
| Invariants (hypothesis) | T17 |
| Seuil `min_rebalance` | T14 |
| Réduction des achats, ordre à 0, `order_cancelled` | T10, T15 |
| Dernier `close`, liquidation, symbole absent | T13, T14 |
| `avg_cost` et `realized_pnl` | T15 |
| Buy & Hold exact sans dividende | T15 |
| Dividende, bruit d'arrondi | T16 |
| Reprise == run continu, bornes, état non modifié | T18 |
| Split 4:1, split inverse, révision | T19 |
| `PortfolioFile` et JSON Schema ; aller-retour | T3, T12 |
| Déterminisme, `seed` | T17 |
| `BacktestConfig` | T2 |
| Métriques sur fixture de référence, cas dégénérés | T21, T22, T23 |
| Walk-forward | T24, T25 |
| Performance < 2 s | T26 |
| Couverture ≥ 90 % en CI | T11, T27 |

21/21 critères couverts.
