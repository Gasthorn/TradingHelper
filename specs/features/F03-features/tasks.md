# Tâches — F03 Feature engineering & labels

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> Toutes les tâches tournent sous `--disable-socket` ; aucune ne fait d'appel réseau.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest`
> sortent en 0 (le `pytest` de la CI, avec `--cov-fail-under=90` sur `backtest/` et `strategies/`, compris).
> Un commit par tâche (`feat(F03): T2 ema with leading NaN skip (R1)`), sur une branche `feat/F03-features` partie de
> `main` après la fusion de la PR #18.
> Les tests existants de F08 (`tests/features/test_indicators.py` : `sma`, `bollinger`, `rsi_wilder`) ne sont jamais
> modifiés, seulement étendus par de nouveaux tests ou de nouveaux paramètres.

## Références et indicateurs

- [x] **T1** Générateur de références sans numpy (partie indicateurs) — R1
  - Tests : `tests/features/test_make_reference.py::test_reference_fixtures_up_to_date` (lance le générateur en mode
    `--check` dans un sous-processus, code de sortie 0) ; `::test_generator_imports_no_numpy` (analyse AST : ni
    `numpy` ni `pandas`).
  - Fichiers :
    - `tests/features/make_reference.py` : série figée de 60 barres OHLC écrite en littéral, calculs en
      `fractions.Fraction`, racines par `decimal` à 40 chiffres, valeurs arrondies à 12 décimales, `null` pendant le
      warm-up ;
    - `tests/fixtures/features/indicators_reference.json` : `ema10`, `ema12`, `ema26`, `macd_line`, `macd_signal`,
      `macd_hist`, `atr14`, `rolling_max5`, `rolling_std5_ddof0`, `rolling_std5_ddof1`, avec un champ `method`.
  - Fini quand : `uv run python tests/features/make_reference.py --check` sort en 0 ; une modification manuelle de la
    fixture le fait sortir en 1 (vérifié par un test) ; qualité verte.

- [x] **T2** `ema` — R1, R3
  - Tests : `tests/features/test_indicators.py` :
    - `::test_ema_reference_values` (1e-9, fixture T1) ;
    - `::test_ema_warmup` (`NaN` pour `t < n-1`, valeur `n-1` = moyenne simple) ;
    - `::test_ema_skips_leading_nan` (première valeur à « premier index fini + n - 1 ») ;
    - `::test_ema_nan_after_start_raises` ;
    - `::test_ema_invalid_window_raises[0|-1]` ;
    - `::test_ema_input_not_modified` ;
    - `ema` ajouté à `test_no_lookahead` et à `test_warmup_lengths`.
  - Fichiers : `src/tradinghelper/features/indicators.py`.
  - Fini quand : tests verts, tests F08 inchangés et verts, `test_indicators_module_is_pure` vert ; qualité verte.

- [x] **T3** `macd` — R1, R3
  - Tests : `test_indicators.py` :
    - `::test_macd_reference_values` (ligne, signal, histogramme, 1e-9) ;
    - `::test_macd_warmup` (ligne à partir de 25, signal et histogramme à partir de 33) ;
    - `::test_macd_hist_is_line_minus_signal` ;
    - `::test_macd_fast_ge_slow_raises` ;
    - trois sorties ajoutées à `test_no_lookahead` et à `test_warmup_lengths`.
  - Fichiers : `indicators.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T4** [P] `atr_wilder` — R1, R3
  - Tests : `test_indicators.py` :
    - `::test_atr_reference_values` (1e-9) ;
    - `::test_atr_warmup` (`NaN` pour `t < n`, valeur `n` = moyenne de `TR_1..TR_n`) ;
    - `::test_atr_true_range_uses_previous_close` (gap haussier : `|h - c_{t-1}|` domine) ;
    - `::test_atr_length_mismatch_raises` ;
    - `::test_atr_inputs_not_modified` ;
    - ajout à `test_no_lookahead` (trois séries tronquées ensemble).
  - Fichiers : `indicators.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T5** [P] `rolling_max` et `rolling_std` — R1, R3
  - Tests : `test_indicators.py` :
    - `::test_rolling_max_reference_values` ;
    - `::test_rolling_std_reference_values[0|1]` (1e-9) ;
    - `::test_rolling_std_n_le_ddof_raises` ;
    - `::test_rolling_std_nan_window_is_nan` (`NaN` en 0 → première valeur à `n`, comme `vol_20`) ;
    - `::test_rolling_invalid_window_raises` ;
    - ajout à `test_no_lookahead` et à `test_warmup_lengths`.
  - Fichiers : `indicators.py`.
  - Fini quand : tests verts ; qualité verte.

## Prix ajustés et hygiène

- [x] **T6** `adjusted_bars` — R2, R3
  - Tests : `tests/features/test_adjusted.py` :
    - `::test_factor_applied_to_ohlc` (dividende : `adj_close ≠ close`, `a_open = open × adj_close / close`) ;
    - `::test_close_is_adj_close_and_volume_as_stored` ;
    - `::test_truncated_at_until_inclusive` ;
    - `::test_until_not_a_session` (barres `<= until`) ;
    - `::test_accepts_view_and_market_data` (mêmes tableaux) ;
    - `::test_unknown_symbol_raises_key_error` ;
    - `::test_empty_before_first_bar`.
  - Fichiers : `src/tradinghelper/features/adjusted.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T7** [P] Hygiène des modules `features/` — R8
  - Tests : `tests/test_repo_hygiene.py` :
    - `PROVIDER_MODULES` : pandas autorisé dans `data/source.py`, `features/builder.py` et `features/labels.py` (la
      structure passe d'un module unique à un ensemble de modules autorisés) ;
    - `::test_features_adjusted_is_pure` (imports limités à `__future__`, `typing`, `dataclasses`, `datetime`,
      `numpy`, `tradinghelper.data.market`) ;
    - `::test_features_modules_do_no_io[builder|labels|adjusted]` (ni `os`, `pathlib`, `io`, `shutil`, `tempfile`,
      `tradinghelper.data.storage`, ni appel à `open`). Les modules encore absents sont ignorés tant que leur tâche
      n'est pas faite (`pytest.skip` si le fichier n'existe pas).
  - Fichiers : `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts (skip explicite pour `builder` et `labels`) ; un import de `pathlib` ajouté
    temporairement à `adjusted.py` fait échouer le test ; qualité verte.

## Matrice de features

- [x] **T8** `symbol_features` : rendements, ratios SMA/EMA, RSI — R2, R3
  - Tests : `tests/features/test_builder.py` :
    - `::test_returns_and_logreturns` (valeurs construites à la main sur 25 clôtures) ;
    - `::test_close_sma_ratio_reuses_sma` et `::test_close_ema_ratio` (égalité avec le calcul direct) ;
    - `::test_rsi_14_is_rsi_wilder_on_adjusted_close` ;
    - `::test_first_defined_index[ret_*|logret_*|close_sma_*|close_ema_*|rsi_14]` (`NaN` avant, fini à l'index).
  - Fichiers : `src/tradinghelper/features/builder.py` (`symbol_features`, première moitié des colonnes).
  - Fini quand : tests verts ; qualité verte.

- [x] **T9** `symbol_features` : MACD, Bollinger, ATR, volatilité, volume, drawdown — R2, R3
  - Tests : `test_builder.py` :
    - `::test_macd_columns_divided_by_close` ;
    - `::test_bollinger_pctb_and_width` ;
    - `::test_flat_series_bollinger` (série plate de valeurs 0,1 et 123,4567 : `bb_pctb_20 == 0.5`,
      `bb_width_20 == 0`, aucune valeur infinie ; amendement A1) ;
    - `::test_atr_14_relative` ;
    - `::test_vol_20_annualized_ddof1` ;
    - `::test_volume_rel_20_includes_t` ;
    - `::test_volume_rel_20_nan_when_window_all_zero` ;
    - `::test_drawdown_252` ;
    - `::test_first_defined_index[macd|macd_signal|macd_hist|bb_*|atr_14|vol_20|volume_rel_20|drawdown_252]` ;
    - `::test_symbol_features_no_infinite_values` (aucune valeur `±inf` sur une série synthétique avec volumes nuls).
  - Fichiers : `builder.py` (`symbol_features` complet, `BB_FLAT_TOLERANCE`).
  - Fini quand : `symbol_features` renvoie les 24 colonnes propres au symbole ; tests verts ; qualité verte.

- [x] **T10** `benchmark_features`, `FEATURE_COLUMNS`, `FEATURE_SET_VERSION` — R2
  - Tests : `test_builder.py` :
    - `::test_columns_exact_order` (28 noms, ordre de R2, `symbol_features` + `BENCHMARK_COLUMNS` = `FEATURE_COLUMNS`) ;
    - `::test_benchmark_features_definitions` (`spy_ret_*`, `spy_vol_20` égaux aux colonnes de même définition) ;
    - `::test_feature_set_version_is_1`.
  - Fichiers : `builder.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T11** Fixture de référence de la matrice — R2
  - Tests : `test_builder.py` :
    - `::test_matrix_reference_values` (chaque colonne aux index `[premier défini, +1, 260, 299]`, 1e-6) ;
    - `::test_scale_invariance` (tous les prix × 7,3 → features identiques à 1e-12) ;
    - `test_make_reference.py::test_reference_fixtures_up_to_date` couvre la nouvelle fixture.
  - Fichiers :
    - `tests/features/make_reference.py` (partie matrice : un symbole de 300 séances avec un dividende et un volume
      nul, benchmark de 300 séances, calcul exact de chaque colonne de R2) ;
    - `tests/fixtures/features/matrix_reference.json`.
  - Fini quand : `make_reference.py --check` sort en 0 ; tests verts ; qualité verte.

- [x] **T12** `build` : assemblage — R4
  - Tests : `test_builder.py` :
    - `::test_index_sorted_unique_and_typed` (`MultiIndex` `("date", "symbol")`, `datetime.date`, colonnes
      `FEATURE_COLUMNS` en `float64`) ;
    - `::test_until_inclusive_and_non_session` ;
    - `::test_until_row_present_for_up_to_date_symbol` ;
    - `::test_no_row_before_index_251` ;
    - `::test_benchmark_not_a_row` ;
    - `::test_spy_columns_match_direct_computation` ;
    - `::test_date_without_benchmark_bar_dropped` ;
    - `::test_zero_volume_window_drops_row` (ligne supprimée, sans remplissage) ;
    - `::test_rows_before_t_independent_of_until`.
  - Fichiers : `builder.py` (`build` : troncature, jointure `spy_*` par `searchsorted`, masque fini, `np.lexsort`,
    construction unique du `DataFrame`).
  - Fini quand : tests verts ; `test_features_modules_do_no_io[builder]` n'est plus ignoré et passe ; qualité verte.

- [x] **T13** `build` : cas limites — R4
  - Tests : `test_builder.py` :
    - `::test_short_history_empty_frame[100 séances|until antérieur aux données]` (0 ligne, mêmes colonnes, dtypes et
      noms d'index) ;
    - `::test_new_symbol_without_enough_history_has_no_rows` (les autres symboles restent) ;
    - `::test_stale_symbol_has_no_until_row` ;
    - `::test_gap_spanned_by_rows` (Q7 : fenêtres en lignes du symbole, aucune réindexation) ;
    - `::test_missing_benchmark_raises` (`PriceHistory` factice sans benchmark → `FeatureError`) ;
    - `::test_accepts_view_and_market_data` (`build(md.view(T), T) == build(md, T)`).
  - Fichiers : `builder.py` (`FeatureError`, sortie vide typée).
  - Fini quand : tests verts ; qualité verte.

- [x] **T14** [P] Déterminisme de `build` — R5
  - Tests : `test_builder.py` :
    - `::test_deterministic` (deux appels → `DataFrame.equals`, valeurs, ordre des lignes et des colonnes) ;
    - `::test_symbol_order_independent` (prix insérés dans un autre ordre → `DataFrame.equals`).
  - Fichiers : `builder.py` (si besoin : itération triée explicite).
  - Fini quand : tests verts ; qualité verte.

## Labels

- [x] **T15** `direction` et `label_name` — R6
  - Tests : `tests/features/test_labels.py` :
    - `::test_up_down_equal_threshold` (1.0 / 0.0 / 0.0) ;
    - `::test_h3_threshold_001` ;
    - `::test_nan_exactly_last_h_plus_1_before_until` (et jamais ailleurs) ;
    - `::test_bounded_by_until_even_with_later_data` ;
    - `::test_uses_adjusted_open` (dividende entre `t+1` et `t+1+h`) ;
    - `::test_gap_counts_rows` ;
    - `::test_benchmark_excluded` ;
    - `::test_index_includes_warmup_rows` (toutes les barres `<= until` de l'univers) ;
    - `::test_name_dir_h` ;
    - `::test_invalid_params_raise[h=0|threshold=nan|threshold=inf]` ;
    - `::test_empty_series_typed` (`until` antérieur aux données).
  - Fichiers : `src/tradinghelper/features/labels.py`.
  - Fini quand : tests verts ; `test_features_modules_do_no_io[labels]` n'est plus ignoré et passe ; qualité verte.

## Propriétés, persistance et performance

- [x] **T16** Tests de propriété anti-look-ahead de `build` et `direction` — R3, R4, R6
  - Tests : `tests/features/test_builder_properties.py` :
    - `::test_build_no_look_ahead` ;
    - `::test_direction_no_look_ahead`.

    Paramètres : hypothesis, 1 à 3 symboles + benchmark, 260 à 600 séances communes (`synthetic_market`), `t` et
    `k ∈ [1, 50]` tirés (`t + k` borné par la fin des données). La comparaison porte sur `f(md, until=d_t)` et
    `f(md.truncated(d_{t+k}), until=d_t)` avec `DataFrame.equals` / `Series.equals` (amendement A2). `max_examples=40`,
    `deadline=None`.
  - Fichiers : `tests/features/test_builder_properties.py`.
  - Fini quand : tests verts ; une mutation temporaire qui lit au-delà de `until` (features calculées sur tout
    l'historique avec une fenêtre centrée dans `drawdown_252` puis lignes coupées à `until` ; label calculé sur tout
    l'historique) les fait échouer (vérifié à la main, consigné dans le message de commit) ; qualité verte.
    Une fenêtre centrée seule, après troncature à `until`, ne lit rien au-delà de `until` : elle n'est pas du ressort
    de ce test mais de `test_builder.py::test_rows_before_t_independent_of_until` et des références (constaté en T16).

- [ ] **T17** Aucune écriture et budget de performance — R8
  - Tests :
    - `test_builder.py::test_no_file_written` (`monkeypatch.chdir(tmp_path)`, `build` puis `direction`, répertoire
      toujours vide) ;
    - `tests/features/test_performance.py::test_build_and_direction_under_budget` (21 symboles × 4 300 séances
      synthétiques ; mesure de `build` + `direction` seuls, hors génération ; moins de 30 s ; durée affichée en cas
      d'échec).
  - Fichiers : `tests/features/test_performance.py`.
  - Fini quand : tests verts en local, mesure notée dans le message de commit (visée : moins de 3 s) ; qualité verte.

## Documentation

- [ ] **T18** Documentation et rattachement de R7 — R7, R8
  - Tests : `tests/strategies/test_base.py::test_context_exposes_no_labels_nor_full_data` (existant, F04 ; vérifié
    vert, non modifié).
  - Fichiers :
    - `CLAUDE.md` : commande `uv run python tests/features/make_reference.py [--check]`, `features/adjusted.py` cité
      parmi les modules purs ;
    - `specs/02-architecture.md` : arborescence `features/ indicators.py, adjusted.py, builder.py, labels.py` ;
    - docstrings de module de `builder.py` et `labels.py` (R3, R7 : labels réservés à `fit`).
  - Fini quand : documents à jour ; test R7 vert ; qualité verte.

- [ ] **T_final** Vérification : tous les critères d'acceptation de la spec (→ `/spec-verify F03`)
  - Fini quand : chaque critère est coché avec sa preuve (test ou commande), la CI de la PR est verte et le statut passe
    à ✔️ Done dans la spec et dans `roadmap.md`.

## Couverture exigences → tâches
| Exigence | Tâches |
|---|---|
| R1 Nouveaux indicateurs, `sma` / `bollinger` / `rsi_wilder` inchangés | T1, T2, T3, T4, T5 |
| R2 Colonnes, définitions, prix ajustés, `FEATURE_COLUMNS`, `FEATURE_SET_VERSION`, amendement A1 | T6, T8, T9, T10, T11 |
| R3 Barres `<= t` uniquement, pas de normalisation globale | T2, T3, T4, T5, T6, T8, T9, T12, T16 |
| R4 `build` : index, `until`, benchmark, masque, sortie vide, erreur | T12, T13, T16 |
| R5 Déterminisme | T14 |
| R6 `direction` : ouvertures ajustées, `NaN` de fin, borné par `until` | T15, T16 |
| R7 Labels hors de `DecisionContext` | T18 |
| R8 Rien sur disque, moins de 30 s | T7, T17, T18 |

8/8 exigences couvertes.

## Couverture critères d'acceptation → tâches
| Critère (spec) | Tâches |
|---|---|
| Propriété hypothesis `build` / `direction` avec `truncated` | T16 |
| Nouveaux indicateurs contre la fixture sans numpy à 1e-9 ; warm-up | T1, T2, T3, T4, T5 |
| Tests F08 `sma`, `bollinger`, `rsi_wilder` inchangés | T2–T5 (« fini quand »), T_final |
| Chaque colonne de R2 sur fixture de référence (dividende), 1e-6 | T8, T9, T11 |
| Série plate (Bollinger, A1), volumes nuls → ligne supprimée | T9, T12 |
| Colonnes `spy_*`, date sans benchmark, benchmark hors lignes, benchmark absent → erreur | T10, T12, T13 |
| Index, colonnes, ligne `until`, symbole en retard, aucune ligne avant 251 | T12, T13 |
| Historique court ou `until` antérieur → `DataFrame` vide typé | T13 |
| Deux appels → `DataFrame.equals` | T14 |
| Labels sur exemples, `NaN` sur les `h+1` dernières séances | T15 |
| `DecisionContext` sans labels | T18 |
| Aucun fichier créé | T17 |
| Performance < 30 s en CI | T17 |

13/13 critères couverts.
