# Tâches — F07 Signaux quotidiens & portefeuilles fictifs

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> Toutes les tâches tournent sous `--disable-socket` ; aucune ne fait d'appel réseau.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest`
> sortent en 0.
> Un commit par tâche (`feat(F07): T6 engine decision observer (R9)`), sur la branche `feat/F07-signals-paper` (qui
> porte la spec approuvée et le plan).
> Les tests qui utilisent une stratégie ML chargent un champion de test entraîné avec des hyperparamètres réduits
> (`num_boost_round` ≤ 50, `num_threads` = 1), via `tests/model_fixtures.py` (`trained_registry`).

## Décision et contrats

- [x] **T1** ADR 0005 : signaux dérivés de la décision du moteur — R9
  - Tests : aucun (document).
  - Fichiers : `specs/adr/0005-signaux-derives-de-la-decision-du-moteur.md` (template `specs/_templates/adr.md`).
  - Fini quand : l'ADR est au statut « Acceptée » et contient :
    - le contexte : deux commandes donnaient deux décisions pour une même séance, et `th signal` voyait les poids de
      `S−1` (P2) ;
    - les options : deux commandes, extension de `TargetWeights`, `decide` rejoué hors du moteur, observateur +
      `SignalAnnotator` (retenu) ;
    - la décision : observateur `on_decision` de `engine.run` (F04 A7), protocole facultatif `SignalAnnotator`
      (F06 A1), une seule commande `th paper` ;
    - les conséquences : toute nouvelle stratégie ML implémente `SignalAnnotator`, l'observateur ne modifie jamais
      l'état.

- [x] **T2** Contrat §4 (`Signal`, `SignalsFile`) et confiance facultative des marqueurs — R10, R11, R17
  - Tests : `tests/test_schemas.py` :
    - `::test_signals_file_contract_example_valid` (deux exemples du contrat §4 : signal ML et HOLD de baseline avec
      des `null`), `::test_signals_contract_example_valid_json_schema` ;
    - `::test_signals_file_rules[...]`, complété de : `confidence` absente → refusé (présente, `null` admis) ;
      `horizon_days` absent → refusé ; `model_id` hors motif → refusé ; `(strategy_id, symbol)` non trié ou en double
      → refusé ; `::test_signal_model_id_defaults_to_null` ;
    - `::test_m1_signal_fixtures_still_valid` (les fichiers de `tests/fixtures/export/` sans `model_id` restent
      valides) ;
    - `::test_export_marker_confidence_nullable` ;
    - `::test_generated_schemas_match_committed` (existant) ;
    - `tests/export/test_build.py::test_marker_null_confidence` (signal BUY de baseline à confiance `null` →
      marqueur avec `confidence: null`, aucune valeur inventée).
  - Fichiers : `src/tradinghelper/schemas.py` (`Signal`, `SignalsFile`, `ExportMarker.confidence: UnitFloat | None`,
    `ModelId` déplacé avant `Signal`), `src/tradinghelper/export/build.py`, `schemas/signals.schema.json`,
    `schemas/export_ticker.schema.json`, `schemas/export_overview.schema.json` (`uv run th schemas`),
    `dashboard/src/types/{signals,export_ticker,export_overview}.ts` (`npm run gen:types`), `tests/test_schemas.py`,
    `tests/export/test_build.py` (entrées de `_signals_file` triées).
  - Fini quand : tests verts ; `npm run gen:types` puis `git status --porcelain -- dashboard/src/types` vide après le
    commit ; `npm run typecheck` et `npm test` verts ; qualité verte.
  - Note : la partie Python de T3 a été déplacée ici. Avec une confiance de signal facultative, `export/build.py` ne
    passait plus `mypy --strict` sans le marqueur facultatif.

- [x] **T3** Marqueurs à confiance `null` : fixture et dashboard M1 — R17
  - Tests (écrits d'abord) :
    - `dashboard/src/lib/markers.test.ts` : un marqueur à confiance `null` est filtré et trié comme les autres ;
    - `dashboard/e2e/ticker.spec.ts` : fixture `m1-signals`, symbole autre qu'AAPL, détail « confiance — » ; les
      attentes sur AAPL (`data-markers="2"`) sont inchangées ;
    - `tests/export/test_dashboard.py` : la fixture `m1-signals` valide ses schémas.
  - Fichiers : `tests/dashboard_fixtures.py` et sa source `tests/fixtures/export/…` (signal `sma_cross` BUY à
    confiance `null`), `dashboard/tests/fixtures/m1-signals/` (régénérés), `dashboard/src/lib/markers.test.ts`,
    `dashboard/e2e/ticker.spec.ts`.
  - Fini quand : tests verts ; `uv run python tests/dashboard_fixtures.py --check` sort en 0 ; `cd dashboard && npm test
    && npm run test:e2e` verts, sans erreur console ; qualité verte.

- [x] **T4** Contrat §6 : section `paper` du rapport de run — R14
  - Tests :
    - `tests/test_schemas.py::test_contract_paper_example_is_valid` (exemple du contrat §6),
      `::test_contract_paper_example_valid_json_schema`, `::test_paper_run_market_data_error_has_no_signal_date`
      (décision 2 du plan), `::test_paper_run_all_ok_exit_0` ;
    - `::test_paper_run_rules[...]`, paramétré sur : `status` inconnu ; `exit_code: 2` ; `exit_code` incohérent avec
      les échecs ou l'absence de `signal_date` ; signaux écrits sans `signal_date` ; `strategies` non trié ou en
      double ; `error` sans échec ou échec sans `error` ; `sessions` négatif ou incohérent avec le statut ;
      `pending_inception` avec `as_of` ; `model_id` hors motif ; fin avant début ; clé inconnue ;
    - `tests/data/test_storage.py::test_append_paper_section_creates_report`, `::test_append_paper_keeps_ingest_and_validate`,
      `::test_append_paper_refuses_other_session`.
  - Fichiers : `src/tradinghelper/schemas.py` (`ModelId` déplacé avant `RunReport`, `PaperStatus`,
    `PaperStrategyResult`, `PaperRun`, `RunReport.paper`), `src/tradinghelper/data/storage.py`
    (`ReportSection`, `ReportEntry`, `_SECTION_ENTRY["paper"]`), `schemas/run_report.schema.json`,
    `dashboard/src/types/run_report.ts`, `tests/test_schemas.py`, `tests/data/test_storage.py`.
  - Fini quand : tests verts ; schémas et types à jour ; qualité verte.

- [x] **T5** Clé `inception` de `StrategyEntry` — R3
  - Tests : `tests/test_config.py::test_strategy_inception_optional_date` (absente → `None` ; date YAML → `date`, pour
    une baseline sans `params`) ; `::test_strategy_inception_must_be_yaml_date[chaine_iso|texte|entier|booleen]`
    (`ConfigError` nommant fichier et champ `strategies[0].inception`) ; `::test_shipped_strategies_config_loads`
    (existant, inchangé).
  - Fichiers : `src/tradinghelper/config.py` (`inception: date | None`, strict : date YAML non quotée seulement),
    `config/strategies.yaml` (commentaire documentant `inception`, aucune valeur), `tests/test_config.py`.
  - Fini quand : tests verts ; qualité verte.

## Moteur et stratégies

- [x] **T6** Observateur de décision de `engine.run` (F04 A7) — R9
  - Tests : `tests/backtest/test_engine.py` :
    - `::test_observer_called_each_session` (une fois par séance simulée, dans l'ordre, même contexte que `decide`),
      `::test_observer_called_for_resumed_sessions_only`, `::test_observer_not_called_when_already_up_to_date` ;
    - `::test_observer_receives_result_and_orders` (`TargetWeights` ou `None` ; ordres de la dernière séance égaux aux
      `pending_orders` de l'état final ; `()` quand `decide` renvoie `None`), `::test_observer_sees_orders_of_each_session`
      (ordres décidés à `t`, exécutés à `t+1`) ;
    - `::test_observer_does_not_change_result` et
      `tests/backtest/test_engine_properties.py::test_observer_does_not_change_result` (propriété hypothesis, marché
      aléatoire du test d'invariants) ;
    - `::test_observer_exception_propagates`.
  - Fichiers : `src/tradinghelper/backtest/engine.py` (`DecisionObserver`, paramètre `on_decision`),
    `tests/backtest/test_engine.py`, `tests/backtest/test_engine_properties.py`.
  - Fini quand : tests verts ; couverture de `backtest/` ≥ 90 % ; qualité verte.

- [x] **T7** Protocole `SignalAnnotator` et `MlClassifier.annotate` (F06 A1) — R9, R10
  - Tests : `tests/strategies/test_ml_classifier.py` :
    - `::test_annotate_same_p_as_decide` (pour chaque candidat, `confidence == max(p, 1 − p)` avec le `p` de la
      `reason` des poids cibles, à 4 décimales) ;
    - `::test_annotate_explanation_top5` (5 contributions, ordre de F06 R13) ;
    - `::test_annotate_only_candidates_with_features` (ticker en warm-up absent) ;
    - `::test_model_id_and_horizon` (mode production : `model_id` du champion ; sans champion : `None` et `annotate`
      vide ; `horizon_days == params.h`) ;
    - `::test_ml_classifier_is_signal_annotator`, `::test_baselines_are_not_signal_annotators` (`isinstance`).
  - Fichiers : `src/tradinghelper/strategies/base.py` (`SignalAnnotation`, `SignalAnnotator`),
    `src/tradinghelper/strategies/ml_classifier.py` (paramètre `model_id`, propriétés `model_id` et `horizon_days`,
    `annotate`), `src/tradinghelper/strategies/registry.py` (`model_id=card.model_id`),
    `src/tradinghelper/strategies/__init__.py`, `tests/strategies/test_ml_classifier.py`.
  - Fini quand : tests verts ; couverture de `strategies/` ≥ 90 % ; qualité verte.

- [x] **T8** [P] `annotate` sans look-ahead — R9 (P1)
  - Tests : `tests/strategies/test_baselines_look_ahead.py::test_annotate_no_look_ahead` (à chaque date échantillonnée,
    `annotate` sur le cache des données complètes == sur le cache de `market_data.truncated(t)`).
  - Fichiers : `tests/strategies/test_baselines_look_ahead.py`.
  - Fini quand : test vert ; il échoue sur une variante fautive qui lit la ligne `t+1` (vérifié une fois, non
    commitée) ; qualité verte.

## Stockage

- [x] **T9** Portefeuilles : chemins, lecture, sérialisation canonique — R7
  - Tests : `tests/data/test_storage.py` :
    - `::test_dumps_portfolio_canonical` (clés dans l'ordre §3, indentation 2, LF, saut final, un élément de
      `positions`, `equity_curve`, `trades`, `pending_orders`, `events` par ligne, flottants en représentation la plus
      courte) ;
    - `::test_portfolio_round_trip` (`read_portfolio(write(dumps_portfolio(s))) == s`, cas avec événements
      `model_switch`, `split`, `dividend`) ;
    - `::test_read_portfolio_missing_none`, `::test_read_portfolio_invalid_raises` (`PortfolioFileError`) ;
    - `::test_write_text_if_changed` (octets identiques → `False`, `mtime` inchangé ; différents → écriture atomique,
      `True`).
  - Fichiers : `src/tradinghelper/data/storage.py` (`portfolios_dir`, `portfolio_path`, `read_portfolio`,
    `PortfolioFileError`, `dumps_portfolio`, `write_text_if_changed`), `tests/data/test_storage.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T10** [P] Signaux : chemins, lecture, sérialisation canonique — R11, R12
  - Tests : `tests/data/test_storage.py::test_dumps_signals_canonical` (un signal par ligne, ordre des clés du contrat
    §4), `::test_signals_round_trip`, `::test_signals_paths` (`data/signals/{D}.json`, `latest.json` exclu de
    `dated_files`), `::test_read_signals_invalid_raises`.
  - Fichiers : `src/tradinghelper/data/storage.py` (`signals_dir`, `signals_path`, `latest_signals_path`,
    `read_signals`, `dumps_signals`), `tests/data/test_storage.py`.
  - Fini quand : tests verts ; qualité verte.

## Signaux (module pur)

- [x] **T11** `signals_for` : action et poids cible — R10
  - Tests : `tests/portfolio/test_signals.py` :
    - `::test_action_from_orders[...]`, une table : ordre BUY → BUY ; ordre SELL → SELL ; poids cible différent mais
      sous `min_rebalance` (aucun ordre) → HOLD ; `decide` à `None` → tout HOLD ; symbole sans barre à `D` → HOLD ;
    - `::test_target_weight_rules` (poids cible ; 0 si absent des poids ; 0 pour un symbole liquidé non négociable ;
      poids courant si `decide` vaut `None` ; borné à `[0, 1]`).
  - Fichiers : `src/tradinghelper/portfolio/__init__.py`, `src/tradinghelper/portfolio/signals.py`
    (`DecisionSnapshot`, `signals_for`), `tests/portfolio/__init__.py`, `tests/portfolio/test_signals.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T12** `signals_for` : symboles et champs facultatifs — R10
  - Tests : `tests/portfolio/test_signals.py` :
    - `::test_signal_symbols` (univers ∪ positions après `D` ∪ ordres de `D` : benchmark pour `buy_hold_spy`, symbole
      retiré de l'univers en liquidation ; résultat trié par symbole) ;
    - `::test_baseline_nulls` (`confidence`, `explanation`, `horizon_days`, `model_id` à `null`) ;
    - `::test_ml_fields` (avec annotation : `confidence`, 5 contributions, `horizon_days`, `model_id` ; sans ligne de
      features : `confidence` et `explanation` à `null`, `horizon_days` et `model_id` renseignés ; sans champion :
      `model_id` à `null`).
  - Fichiers : `src/tradinghelper/portfolio/signals.py`, `tests/portfolio/test_signals.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T13** Fusion et fichier `latest` — R11, R12
  - Tests : `tests/portfolio/test_signals.py` :
    - `::test_merge_new_file` (aucun fichier existant → fichier trié par `strategy_id` puis `symbol`) ;
    - `::test_merge_replaces_by_strategy` (les entrées des stratégies avancées sont remplacées, les autres conservées) ;
    - `::test_merge_unchanged_returns_none` (même contenu, `generated_at` différent → `None`) ;
    - `::test_latest_source_most_recent` (date la plus récente ; jamais une date antérieure ; liste vide → `None`).
  - Fichiers : `src/tradinghelper/portfolio/signals.py` (`merge_signals`, `latest_source`),
    `tests/portfolio/test_signals.py`.
  - Fini quand : tests verts ; qualité verte.

## Avancée d'un portefeuille (sans E/S)

- [ ] **T14** Création et `inception` — R3
  - Tests : `tests/portfolio/test_paper.py` :
    - `::test_check_inception[...]` (absente → `D` ; future et séance → acceptée ; passée → `StrategyConfigError` ;
      samedi → `StrategyConfigError`) ;
    - `::test_create_with_inception_d_simulates_d` (statut `created`, `inception = D`, `initial_capital` de la config,
      `seed` de la stratégie, `equity_curve == [(D, capital, capital)]`, ordres en attente décidés à `D`) ;
    - `::test_future_inception_pending` (statut `pending_inception`, `as_of: null`, moteur non appelé, aucun
      instantané) ;
    - `::test_file_wins_over_config` (fichier existant : `inception` et `initial_capital` de la config ignorés).
  - Fichiers : `src/tradinghelper/portfolio/paper.py` (`StrategyRun`, `check_inception`, `advance`),
    `tests/portfolio/conftest.py` (marché synthétique tronquable, fabriques d'entrées), `tests/portfolio/test_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T15** Reprise et décision capturée à `D` — R4, R9
  - Tests : `tests/portfolio/test_paper.py` :
    - `::test_order_decided_t_traded_t_plus_1` (`pending_orders` à `as_of = t`, puis trade à `t+1` au prix
      `round(open × (1 ± s), 4)`) ;
    - `::test_as_of_equals_d_unchanged` (statut `unchanged`, `changed = False`, pas d'instantané) ;
    - `::test_data_rolled_back_fails` (`D < as_of` → `failed`, état `None`) ;
    - `::test_snapshot_only_for_d` (rattrapage de 3 séances : un seul instantané, daté de `D`) ;
    - `::test_decide_not_called_outside_engine` (stratégie espionne : `decide` appelé exactement une fois par séance
      simulée ; `annotate` une seule fois, à `D`).
  - Fichiers : `src/tradinghelper/portfolio/paper.py` (`first_session`, observateur), `tests/portfolio/test_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T16** Événement `model_switch` — R6
  - Tests : `tests/portfolio/test_paper.py` (stratégie ML de test dont on fixe `model_id`) :
    - `::test_no_champion_no_event` (HOLD partout, cash, aucun événement) ;
    - `::test_first_champion_from_null` ;
    - `::test_two_promotions_one_event` (dernier modèle utilisé `A`, champion courant `C` → un seul événement `A → C`) ;
    - `::test_switch_dated_first_simulated_session_before_dividend` (rattrapage : daté de la première séance simulée,
      placé avant un dividende de la même séance) ;
    - `::test_rerun_no_duplicate` (`as_of == D` → aucun événement) ;
    - `::test_champion_missing_fails` (dernier modèle connu, champion `None` → `failed`) ;
    - `::test_last_model_used` (aucun événement → `None` ; dernier `to_model_id` sinon).
  - Fichiers : `src/tradinghelper/portfolio/paper.py` (`last_model_used`, insertion avant `engine.run`),
    `tests/portfolio/test_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T17** [P] Isolation des erreurs d'une stratégie — R13
  - Tests : `tests/portfolio/test_paper.py::test_engine_error_marks_failed[...]` (`EngineError`,
    `InvalidTargetWeights`, symbole détenu absent des données → statut `failed`, `error` = type et message, état
    `None`, état reçu inchangé) ; `::test_held_symbols` (positions et ordres en attente de plusieurs états, union).
  - Fichiers : `src/tradinghelper/portfolio/paper.py` (`held_symbols`, capture des erreurs),
    `tests/portfolio/test_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T18** Incrémental == backtest et rattrapage — R5, R15
  - Tests : `tests/portfolio/test_paper.py` :
    - `::test_incremental_equals_backtest[buy_hold|buy_hold_spy|random_s42|sma_cross|lgbm_dir5]` : 10 appels
      successifs d'`advance` sur des données tronquées progressivement (fixture avec un jour férié, un ticker sans
      barre à une séance et un dividende ; ML à champion fixe), chaque état passant par
      `dumps_portfolio`/`read_portfolio`, puis comparaison à `engine.run` d'une seule traite depuis `inception` ;
    - `::test_catch_up_three_sessions_no_past_change` (3 séances simulées, préfixes de `equity_curve`, `trades` et
      `events` identiques à l'état précédent) ;
    - `::test_reactivated_strategy_resumes` (reprise depuis `as_of`, mêmes résultats qu'un rattrapage).
  - Fichiers : `tests/portfolio/test_paper.py`, `tests/portfolio/conftest.py`.
  - Fini quand : tests verts ; qualité verte.

## Commande `th paper`

- [ ] **T19** Chargement, construction et codes 2 — R1, R2, R3, R8
  - Tests : `tests/test_cli_paper.py` (`TH_DATA_DIR`, `TH_MODELS_DIR`, horloge injectée) :
    - `::test_config_error_exit_2_writes_nothing` (paramètre invalide → `StrategyConfigError`) ;
    - `::test_past_or_non_session_inception_exit_2` (aucun fichier écrit, rapport compris) ;
    - `::test_held_symbol_outside_universe_is_loaded` (`extra_symbols` transmis à `load_market_data`) ;
    - `::test_only_active_entries_processed` ;
    - `::test_cache_built_only_with_ml` (sans entrée ML active, `BuildContext.for_data` n'est pas appelé).
  - Fichiers : `src/tradinghelper/cli.py` (commande `paper` : étapes 1 à 5 du plan), `tests/test_cli_paper.py`.
  - Fini quand : tests verts ; `uv run th paper --help` décrit la commande ; qualité verte.

- [ ] **T20** Écritures : signaux, `latest`, portefeuilles, idempotence — R1, R7, R8, R11, R12
  - Tests : `tests/test_cli_paper.py` :
    - `::test_first_run_creates_portfolios_and_signals` (un portefeuille par stratégie active ; `{D}.json` valide le
      schéma §4) ;
    - `::test_latest_equals_dated_file`, `::test_latest_never_regresses` ;
    - `::test_rerun_same_day_rewrites_nothing` (horloge différente : SHA-256 et `mtime` inchangés pour tous les
      fichiers) ;
    - `::test_writes_signals_before_portfolios` (échec simulé à l'écriture d'un portefeuille, puis relance : signaux
      inchangés, portefeuilles écrits) ;
    - `::test_inactive_strategy_untouched_no_signals`, `::test_removed_strategy_file_untouched`.
  - Fichiers : `src/tradinghelper/cli.py` (étapes 6 et 7), `tests/test_cli_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T21** Rapport de run, isolation et code 1 — R2, R13, R14
  - Tests : `tests/test_cli_paper.py` :
    - `::test_report_paper_section` (statuts, `sessions`, `as_of`, `model_id`, `signal_date`, `signals_written`) ;
    - `::test_holiday_no_report` (aucun fichier modifié, code 0) ;
    - `::test_market_data_error_exit_1_writes_no_data` (code 1, entrée `paper` avec `signal_date: null`, aucun
      portefeuille ni signal écrit) ;
    - `::test_model_load_error_isolated` (champion à `feature_set_version` différent : baselines écrites, portefeuille
      ML inchangé, code 1, motif sur stderr) ;
    - `::test_unreadable_portfolio_isolated` (fichier hors contrat : stratégie en échec, fichier inchangé, code 1).
  - Fichiers : `src/tradinghelper/cli.py` (étapes 8 et 9, codes de sortie), `tests/test_cli_paper.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T22** De bout en bout : changement de champion et déterminisme — R6, R10, R15
  - Tests : `tests/test_cli_paper.py` :
    - `::test_model_switch_end_to_end` (registre sans champion, puis champion `A`, puis `B` et `C` promus entre deux
      exécutions : événements `null → A`, puis `A → C` ; `strategy_id` inchangé ; signaux ML portant le `model_id`) ;
    - `::test_baseline_signals_match_pending_orders` (pour chaque baseline, BUY/SELL ⇔ ordres décidés à `D`) ;
    - `::test_two_runs_identical_bytes` (horloge et `git_sha` figés, deux répertoires : fichiers identiques, SHA-256).
  - Fichiers : `tests/test_cli_paper.py`.
  - Fini quand : tests verts ; qualité verte.

## Critères globaux

- [ ] **T23** Performance — R16
  - Tests : `tests/backtest/test_performance.py::test_paper_command_under_60s` (données synthétiques 21 symboles ×
    4 300 séances, 6 stratégies dont une ML à champion de test, une séance à simuler ; étape CI « Performance »,
    `--no-cov`).
  - Fichiers : `tests/backtest/test_performance.py`.
  - Fini quand : test vert en local et en CI sur `ubuntu-latest` ; durée relevée dans le message de commit.

- [ ] **T24** Pureté, couverture et hygiène — R9, R15 (P9)
  - Tests : `tests/test_repo_hygiene.py` :
    - `::test_f04_module_is_pure[portfolio/signals.py]` (imports autorisés listés) ;
    - `::test_paper_module_does_no_io` (comme `test_reference_module_does_no_io`) ;
    - `::test_numpy_random_confined_to_random_trader` (existant, couvre `portfolio/`) ;
    - `::test_ci_coverage_includes_portfolio` (`ci.yml` et CLAUDE.md contiennent `--cov=tradinghelper.portfolio`).
  - Fichiers : `tests/test_repo_hygiene.py`, `.github/workflows/ci.yml` (seuil de 90 % étendu à
    `tradinghelper.portfolio`).
  - Fini quand : tests verts ; `uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies
    --cov=tradinghelper.portfolio --cov-fail-under=90` vert ; CI verte ; qualité verte.

- [ ] **T25** Documentation — R1, R2, R5
  - Tests : `tests/test_repo_hygiene.py::test_claude_md_documents_f07[th paper|portfolio/signals.py|portfolio/paper.py|--cov=tradinghelper.portfolio]`,
    `::test_architecture_documents_f07_files[signals.py|paper.py|SignalAnnotator|on_decision]`.
  - Fichiers :
    - `README.md` : commande `th paper`, `inception`, rattrapage avec le champion courant (limite de R5), réinitialiser
      un portefeuille ;
    - `CLAUDE.md` : commande, modules purs et sans E/S, commande de couverture ;
    - `specs/02-architecture.md` : fichiers de `portfolio/` ;
    - `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [ ] **T_final** Vérification : tous les critères d'acceptation de la spec (→ `/spec-verify F07`)
  - Fini quand :
    - chaque case de la spec est cochée avec sa preuve (test ou commande) ;
    - `uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov=tradinghelper.portfolio
      --cov-fail-under=90` est vert ;
    - un `th paper` sur les données réelles du dépôt, avec `TH_DATA_DIR` dans un dossier temporaire et le registre
      réel, mesure la durée (< 2 min, R16), et une relance immédiate ne modifie aucun fichier ;
    - le statut de la spec et de la roadmap est mis à jour.

## Couverture des exigences
| Exigence | Tâches |
|---|---|
| R1 | T19, T20, T25 |
| R2 | T19, T21, T25 |
| R3 | T5, T14, T19 |
| R4 | T15 |
| R5 | T18, T25 |
| R6 | T16, T22 |
| R7 | T9, T20 |
| R8 | T19, T20 |
| R9 | T1, T6, T7, T8, T15, T24 |
| R10 | T2, T7, T11, T12, T22 |
| R11 | T2, T10, T13, T20 |
| R12 | T10, T13, T20 |
| R13 | T17, T21 |
| R14 | T4, T21 |
| R15 | T18, T22, T24 |
| R16 | T23 |
| R17 | T2, T3 |
| F04 A7 / F06 A1 | T6 / T7, T8 |
| Contrats §4, §6, §7 | T2, T4, T3 |
