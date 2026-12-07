# Tâches — F10 Orchestration GitHub Actions (M1, puis M3)

> Généré par `/spec-tasks`. Chaque tâche est petite (≤ ~1 h), testable, et référence ses exigences.
> Ordre = ordre d'exécution. `[P]` = parallélisable avec la précédente.
> **Portée** : T1–T16 et le premier T_final couvrent M1 (livré le 2026-12-02). Les tâches M3 (T17–T26) sont dans la
> section finale « M3 », découpées le 2026-12-07 depuis la section « Plan M3 » de `plan.md`.
> Toutes les tâches tournent sous `--disable-socket`. Seules T7 (récupération des SHA d'actions, `gh api`) et T13
> (runs réels sur GitHub) utilisent le réseau, hors `pytest`.
> « Qualité verte » = `uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest` sortent en 0.

## `git_sha` du manifest (modification de F08 R11)

- [x] **T1** `resolve_git_sha` : `TH_GIT_SHA` > `git rev-parse HEAD` > `GITHUB_SHA` > `None` — R8
  - Tests : `tests/export/test_dashboard.py::test_git_sha_th_git_sha_first` (les trois sources présentes),
    `::test_git_sha_repo_head_before_github_sha` (dépôt git temporaire + `GITHUB_SHA` différent → HEAD),
    `::test_git_sha_github_sha_fallback_outside_git` (`GIT_CEILING_DIRECTORIES`), `::test_git_sha_invalid_env_ignored`
    (adapté : `TH_GIT_SHA` et `GITHUB_SHA` invalides ignorés) ; `test_git_sha_from_env` remplacé par les précédents.
  - Fichiers : `src/tradinghelper/export/dashboard.py` (`resolve_git_sha`, docstring), `tests/export/test_dashboard.py`.
  - Fini quand : tests verts ; les autres tests `git_sha` (`test_cli_export.py`) inchangés et verts ; qualité verte.

## Message de commit (`th commit-message`)

- [x] **T2** `storage.read_run_reports` — R5
  - Tests : `tests/data/test_storage.py::test_read_run_reports_all_valid` (deux rapports, ordre des noms),
    `::test_read_run_reports_missing_dir_is_empty`, `::test_read_run_reports_invalid_raises` (JSON invalide, puis
    rapport hors contrat → `RunReportError` citant le fichier), `::test_read_run_reports_ignores_non_dated_files`
    (`notes.txt`, `.x.json.tmp`).
  - Fichiers : `src/tradinghelper/data/storage.py`, `tests/data/test_storage.py`.
  - Fini quand : tests verts ; la lecture des rapports par l'export (F08) n'a pas changé de comportement
    (`tests/export/` vert) ; qualité verte.

- [x] **T3** `build_commit_message` (pur) — R5
  - Tests : `tests/orchestration/test_commit_message.py::test_daily_without_rewrite`
    (`data: daily update 2026-11-23`), `::test_rewrite_symbols_sorted_deduplicated` (MSFT, AAPL, AAPL sur deux entrées
    → `(history rewrite: AAPL, MSFT)`), `::test_entries_before_since_ignored`, `::test_entry_at_since_included`
    (borne `>=`), `::test_backfill_and_model_prefixes`, `::test_fallback_session_without_recent_entry`,
    `::test_session_of_most_recent_entry` (deux rapports récents de séances différentes) ;
    `tests/test_repo_hygiene.py::test_commit_message_module_is_pure` (ni `os`, ni `pathlib`, ni `subprocess`,
    ni `tradinghelper.data.storage`, aucun `open`).
  - Fichiers : `src/tradinghelper/orchestration/__init__.py`, `src/tradinghelper/orchestration/commit_message.py`,
    `tests/orchestration/__init__.py` si nécessaire, `tests/orchestration/test_commit_message.py`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T4** Commande `th commit-message --kind … --since …` — R5
  - Tests : `tests/test_cli_commit_message.py::test_prints_message_from_reports` (fixtures sous `TH_DATA_DIR`, une ligne
    sur stdout), `::test_no_runs_dir_uses_current_session` (horloge injectée via `cli._now`),
    `::test_invalid_report_exits_1` (fichier cité sur stderr), `::test_invalid_since_exits_2[sans-fuseau|mal-forme]`,
    `::test_unknown_kind_exits_2`, `::test_runs_without_config` (`TH_CONFIG_DIR` invalide → code 0).
  - Fichiers : `src/tradinghelper/cli.py` (commande, `CONFIG_EXEMPT_COMMANDS`), `tests/test_cli_commit_message.py`.
  - Fini quand : tests verts ; `uv run th commit-message --help` affiche les deux options ; qualité verte.

## Script de commit et push

- [x] **T5** `commit-and-push.sh` : commit conditionnel, chemins limités, identité du bot — R3
  - Préalable : `.gitattributes` : `*.sh text eol=lf` ; test `tests/test_repo_hygiene.py::test_gitattributes_forces_lf`
    étendu à `sh`.
  - Tests (helper qui crée un dépôt distant `git init --bare` + un clone dans `tmp_path`, `skipif` sans `bash`) :
    `tests/test_commit_and_push.py::test_untracked_file_is_committed` (nouveau `data/runs/2026-11-23.json`),
    `::test_no_change_no_commit_empty_pushed_sha`, `::test_only_given_paths_are_committed` (un fichier modifié hors
    `data/` reste non commité), `::test_author_is_github_actions_bot` (nom et e-mail exacts),
    `::test_outputs_written_to_github_output` (`pushed_sha` et `head_sha` dans le fichier pointé par `GITHUB_OUTPUT`).
  - Fichiers : `scripts/ci/commit-and-push.sh`, `.gitattributes`, `tests/test_commit_and_push.py`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts sous Git Bash en local ; `git ls-files --eol scripts/ci/commit-and-push.sh` montre `i/lf` ;
    qualité verte.

- [x] **T6** `commit-and-push.sh` : `pull --rebase` + push, 3 tentatives — R4
  - Tests : `test_commit_and_push.py::test_rebases_over_concurrent_push` (un autre clone pousse un commit sur un autre
    fichier entre-temps → historique linéaire, les deux commits présents sur le distant),
    `::test_fails_after_three_attempts` (distant rendu inaccessible ou hook `pre-receive` qui refuse ; `TH_PUSH_SLEEP=0`
    ; code ≠ 0, 3 tentatives tracées sur stderr), `::test_rebase_conflict_is_aborted` (conflit sur le même fichier → aucun
    rebase en cours après l'échec).
  - Fichiers : `scripts/ci/commit-and-push.sh`, `tests/test_commit_and_push.py`.
  - Fini quand : tests verts ; qualité verte.

## Workflows

- [x] **T7** `deploy-pages.yml` — R1, R2, R8, R10, R11, R12
  - Préalable : SHA des actions `actions/upload-pages-artifact` et `actions/deploy-pages` récupérés depuis leurs
    releases officielles (`gh api`), commentaire `# vX.Y.Z` ; `checkout`, `setup-uv`, `setup-node` aux mêmes SHA que `ci.yml`.
  - Tests : `tests/test_workflows.py` (helpers de lecture YAML mutualisés, clé `on` corrigée comme dans
    `test_repo_hygiene.py`) : `::test_workflow_level_permissions[deploy-pages]`, `::test_deploy_pages_uses_own_group`,
    `::test_deploy_pages_push_paths`, `::test_deploy_checks_out_ref_and_sets_th_git_sha`,
    `::test_deploy_pages_builds_with_base_and_checks_dist` (`TH_DASHBOARD_BASE` via `github.event.repository.name`,
    `npm run check:dist`, artefact `dashboard/dist`), `::test_actions_pinned_by_sha[deploy-pages]`,
    `::test_job_timeouts[deploy-pages]` (15).
  - Fichiers : `.github/workflows/deploy-pages.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T8** `daily.yml` : job `pipeline` — R1, R2, R4, R5, R6, R7, R11, R12
  - Tests : `test_workflows.py::test_workflow_level_permissions[daily]`, `::test_job_permissions_match_table[daily]`,
    `::test_data_writers_share_group[daily]`, `::test_daily_triggers` (cron `30 22 * * 1-5`, `workflow_dispatch`),
    `::test_pipeline_step_order[daily]` (ingest → validate → commit), `::test_ingest_exit_2_stops_and_1_continues`
    (script de l'étape : `set +e`, output `exit_code`, seul le code 1 est absorbé), `::test_validate_step_not_continue_on_error`,
    `::test_commit_step_only_on_main`, `::test_commit_uses_commit_message_and_data_path` (`--kind daily --since`, chemin
    `data/` seul, jamais `dashboard/public/data`), `::test_report_artifact_always_uploaded[daily]`,
    `::test_actions_pinned_by_sha[daily]`, `::test_job_timeouts[daily]` (pipeline 30).
  - Fichiers : `.github/workflows/daily.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T9** `daily.yml` : jobs `deploy` et `conclude` — R1, R7, R9
  - Tests : `test_workflows.py::test_caller_job_grants_pages_permissions[daily]`, `::test_deploy_condition[daily]`
    (`pushed_sha` non vide, ou `workflow_dispatch` sur `refs/heads/main`), `::test_deploy_ref_is_pushed_or_head_sha`,
    `::test_conclude_runs_always`, `::test_conclude_fails_on_ingest_exit_1`,
    `::test_conclude_fails_when_pipeline_or_deploy_failed`, `::test_job_timeouts[daily]` (conclude).
  - Fichiers : `.github/workflows/daily.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T10** `backfill.yml` — R1, R2, R5, R7, R9, R11, R12, R14
  - Tests : paramètres `backfill` ajoutés aux tests de T8 et T9 (permissions, groupe, ordre, artefact, deploy,
    conclude, timeouts, SHA) ; `::test_backfill_inputs` (`symbols` chaîne facultative, `full` booléen défaut `false`,
    `start` chaîne facultative), `::test_commit_uses_commit_message_and_data_path[backfill]` (`--kind backfill`),
    `::test_no_user_input_interpolated_in_run[daily|backfill|deploy-pages]` (aucun `${{ inputs.` ni
    `${{ github.event.inputs.` dans un `run:` ; inputs passés par `env:`).
  - Fichiers : `.github/workflows/backfill.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

## Documentation

- [x] **T11** README « Mise en service » et limites de GitHub Actions — R13, R15
  - Tests : `tests/test_repo_hygiene.py::test_readme_has_mise_en_service_section` (Pages « GitHub Actions »,
    « Read repository contents », protection de `main` et `github-actions[bot]`, relance manuelle des trois workflows),
    `::test_readme_documents_actions_limits` (un seul run en attente par groupe, retards du cron, déploiement en échec,
    notifications) ; `::test_readme_mentions_dashboard_url_and_github_settings` adapté (plus de « Read and write
    permissions » ni de « active après F10 »).
  - Fichiers : `README.md` (section « Réglages manuels du dépôt GitHub » remplacée par « Mise en service »),
    `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T12** [P] Documentation des commandes et de l'arborescence — R5
  - Tests : `tests/test_repo_hygiene.py::test_readme_documents_commit_message` (commande dans le tableau des commandes
    `th`), `::test_docs_list_orchestration_modules` (`CLAUDE.md` : `orchestration/commit_message.py` parmi les modules
    purs, `uv run th commit-message` ; `02-architecture.md` : `orchestration/`, `scripts/ci/`).
  - Fichiers : `README.md`, `CLAUDE.md`, `specs/02-architecture.md`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

## Correctif Q15 : pas de commit sans ingestion (2026-12-02)

- [x] **T14** `th commit-message` : ligne vide sans entrée `ingest` depuis `T0` (`daily`, `backfill`) — R5
  - Tests : `tests/orchestration/test_commit_message.py::test_nothing_to_publish_without_recent_ingest[daily|backfill]`
    (aucun rapport ; rapport avec seulement une entrée `validate` ; entrée `ingest` antérieure à `T0`),
    `::test_model_falls_back_to_session` (remplace `test_fallback_session_without_recent_entry`) ;
    `tests/test_cli_commit_message.py::test_validate_only_report_prints_empty_line` (stdout `"
"`, code 0),
    `::test_no_runs_dir_uses_current_session` adapté (`--kind model`).
  - Fichiers : `src/tradinghelper/orchestration/commit_message.py`, `src/tradinghelper/cli.py` (docstring),
    `tests/orchestration/test_commit_message.py`, `tests/test_cli_commit_message.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T15** `commit-and-push.sh` : message vide → aucun commit — R3, R9
  - Tests : `tests/test_commit_and_push.py::test_empty_message_commits_nothing` (rapport de run modifié dans `data/`,
    message `""` → code 0, distant inchangé, `pushed_sha` vide, `head_sha` = HEAD).
  - Fichiers : `scripts/ci/commit-and-push.sh`, `tests/test_commit_and_push.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T16** README : jour férié et relance sans commit — R3, R15
  - Tests : `tests/test_repo_hygiene.py::test_readme_documents_actions_limits` étendu (« aucun commit » pour un jour
    férié ou une relance de la séance).
  - Fichiers : `README.md`, `tests/test_repo_hygiene.py`.
  - Fini quand : tests verts ; qualité verte.

## Vérification réelle

- [x] **T13** Runs réels sur GitHub (après fusion de la PR dans `main`, réseau) — R1, R2, R6–R9, R12, R14
  - Préalable : Pages réglé sur « GitHub Actions » ; « Workflow permissions » laissé sur « Read repository contents ».
  - Étapes et preuves (liens des runs notés dans la vérification) :
    1. `workflow_dispatch` du daily sur `main` : vert, commit `data: daily update S` ou absence de commit selon les
       données, deploy exécuté ; `manifest.json` publié avec `data_as_of = S` et `git_sha` = SHA du commit poussé (ou de
       `main` sans commit) (R1, R8, R9).
    2. Deux `workflow_dispatch` du daily lancés ensemble : exécutés l'un après l'autre, aucun conflit de push (R2).
    3. `workflow_dispatch` du daily sur une branche de test : arrêt avant le commit, pas de deploy, run vert (R4, R9).
    4. Backfill `start` sans `full` → rouge sur le code 2, aucun commit ; backfill `symbols: AAPL`, `full: true` →
       commit `data: backfill … (history rewrite: AAPL)` et deploy (R5, R7, R14).
    5. Branche de test jetable avec un fichier de prix corrompu (jamais sur `main` : `data/raw/` ne se modifie pas à la
       main), `workflow_dispatch` du daily sur cette branche : run rouge, arrêt à `th validate`, artefact `data/runs/`
       présent, aucun commit, aucun deploy ; branche supprimée ensuite (R6, R7). La spec dit « sur `main` » : l'arrêt
       a lieu avant l'étape de commit, la branche de test suffit à le prouver (à noter dans la vérification).
    6. Durées des 5 premiers daily planifiés en régime normal relevées (< 15 min) (R12).
  - Fichiers : aucun (preuves dans la vérification) ; éventuellement `specs/features/F10-orchestration/spec.md` si un
    écart oblige à proposer une modification de spec.
  - Fini quand : chaque étape a un lien de run et son résultat attendu.
  - Résultats du 2026-11-25 (réglage « Workflow permissions » passé sur « Read repository contents » avant les runs) :
    1. ✅ [45669168355](https://github.com/Gasthorn/TradingHelper/actions/runs/45669168355) : commit `0586a75`
       `data: daily update 2026-11-24` par `github-actions[bot]`, deploy ; `manifest.json` publié : `data_as_of`
       2026-11-24, `git_sha` `0586a75…` ; 1 min 14 s.
    2. ❌ [45669437545](https://github.com/Gasthorn/TradingHelper/actions/runs/45669437545) puis
       [45669443008](https://github.com/Gasthorn/TradingHelper/actions/runs/45669443008) : exécutés l'un après
       l'autre, mais le second, parti du SHA de son déclenchement (`0586a75`) et non de la pointe poussée par le
       premier (`e868138`), entre en conflit sur `data/runs/2026-11-24.json` (3 tentatives, rien poussé, run rouge).
       Correctif : checkout de `github.ref` dans les jobs `pipeline` (`test_pipeline_checks_out_branch_tip`, PR #9).
       ✅ Refait après fusion : [45671867859](https://github.com/Gasthorn/TradingHelper/actions/runs/45671867859) et
       [45671872427](https://github.com/Gasthorn/TradingHelper/actions/runs/45671872427), tous deux déclenchés sur
       `bd2aeba` : exécutés l'un après l'autre (pipeline 18:07:28→18:07:49 puis 18:08:41→18:08:56), le second parti de
       `4c4b2a1` poussé par le premier ; commits `4c4b2a1` puis `d876598`, chacun poussé à la 1re tentative ; deux
       deploys verts ; `manifest.json` publié au SHA `d876598…`.
    3. ✅ [45669886773](https://github.com/Gasthorn/TradingHelper/actions/runs/45669886773) : branche de test, commit
       sauté, deploy sauté, run vert.
    4. ✅ [45670168209](https://github.com/Gasthorn/TradingHelper/actions/runs/45670168209) : `start` sans `full` →
       « --start n'a de sens qu'avec --full », rouge, aucun commit ;
       [45670325252](https://github.com/Gasthorn/TradingHelper/actions/runs/45670325252) : commit `2120e06`
       `data: backfill 2026-11-24 (history rewrite: AAPL)`, deploy, manifest au SHA `2120e06…`.
    5. ✅ [45670036615](https://github.com/Gasthorn/TradingHelper/actions/runs/45670036615) : `AAPL 2026-11-20
       ohlc_inconsistent`, run rouge, deploy sauté, artefact `run-report-45670036615` ; branche supprimée.
    6. Daily planifiés (tous verts, retards de GitHub de 5 h 30 à 12 h 30) :
       [45754174663](https://github.com/Gasthorn/TradingHelper/actions/runs/45754174663) 1 min 11 s,
       [45939918065](https://github.com/Gasthorn/TradingHelper/actions/runs/45939918065) 1 min 02 s (Thanksgiving :
       commit `b509c3f` de la seule entrée `validate`, contre R9 → correctif Q15, T14–T16),
       [46105960208](https://github.com/Gasthorn/TradingHelper/actions/runs/46105960208) 1 min 03 s,
       [46633103493](https://github.com/Gasthorn/TradingHelper/actions/runs/46633103493) 2 min 27 s ;
       [46934401331](https://github.com/Gasthorn/TradingHelper/actions/runs/46934401331) 25 s : cron du 2026-12-01
       démarré le 2026-12-02 à 17 h 44 UTC (19 h de retard, limite R15), après les runs manuels de l'étape 7 → aucune
       ingestion, « rien à publier, pas de commit », deploy sauté (R9 pour un run planifié sans nouvelle donnée).
       5 daily planifiés, tous verts, tous < 15 min (R12).
    7. ✅ Après fusion de T14–T16 (PR #11) :
       [46933905703](https://github.com/Gasthorn/TradingHelper/actions/runs/46933905703) rattrape la séance du
       2026-12-01 (21 mis à jour) → commit `f884771` `data: daily update 2026-12-01 (history rewrite: KO)`, deploy,
       1 min 19 s ; puis [46934014742](https://github.com/Gasthorn/TradingHelper/actions/runs/46934014742) pour la même
       séance (21 inchangés, `th validate` ajoute son entrée au rapport) → « Aucune ingestion depuis le début du run :
       rien à publier, pas de commit », `main` inchangé (`f884771`), run vert ; deploy exécuté car lancement manuel sur
       `main` (R9).

- [x] **T_final** Vérification : tous les critères d'acceptation M1 de la spec, et le critère ajouté à F08 (`git_sha`)
  (→ `/spec-verify F10`)

## Couverture des exigences

| Exigence | Tâches |
|---|---|
| R1 | T7, T8, T9, T10, T13 |
| R2 | T7, T8, T10, T13 |
| R3 | T5, T15, T16 |
| R4 | T6, T8, T13 |
| R5 | T2, T3, T4, T8, T10, T12, T13, T14 |
| R6 | T8, T13 |
| R7 | T8, T9, T10, T13 |
| R8 | T1, T7, T13 |
| R9 | T9, T10, T13, T15 |
| R10 | T7 |
| R11 | T7, T8, T10 |
| R12 | T7, T8, T10, T13 |
| R13 | T11 |
| R14 | T10, T13 |
| R15 | T11, T16 |

Toutes les exigences `[M1]` (R1–R15) sont couvertes. Non découpé : éléments `[M3]` (étapes signal/paper du daily,
`weekly-train.yml`).

---

# M3 — étape `th paper` du daily, `weekly-train.yml`

> Découpé le 2026-12-07 depuis la section « Plan M3 » de `plan.md` (décisions Q17–Q20 de la spec).
> Toutes les tâches tournent sous `--disable-socket`, sauf T26 (runs réels sur GitHub, réseau, hors `pytest`).
> Les tests de structure des workflows distinguent deux listes dans `tests/test_workflows.py` : `DATA_WRITERS`
> (`daily`, `backfill` : étapes d'ingestion) et `WRITERS` = `DATA_WRITERS` + `weekly-train` (règles communes :
> permissions, concurrence, commit, déploiement, `conclude`).

## Message de commit et script de push

- [x] **T17** `build_commit_message` : une exécution `paper` déclenche la publication — R3, R5
  - Tests (d'abord) : `tests/orchestration/test_commit_message.py::test_paper_entry_triggers_publication[daily|backfill]`
    (aucune `ingest` depuis `T0`, une `paper` démarrée après `T0` → message `… {D}` non vide),
    `::test_session_from_most_recent_ingest_or_paper` (une `ingest` d'une séance, une `paper` plus récente d'une autre :
    `D` = séance de la `paper`), `::test_rewrite_suffix_ignores_paper_entries` (le suffixe ne lit que les `ingest`),
    `::test_paper_entry_before_since_ignored` (`paper` antérieure à `T0` seule → `""`) ;
    `::test_nothing_to_publish_without_recent_ingest` et `::test_model_falls_back_to_session` inchangés et verts.
  - Fichiers : `src/tradinghelper/orchestration/commit_message.py` (entrées retenues = `ingest` + `paper`, docstring,
    commentaire de `NEEDS_INGEST` renommé si besoin), `tests/orchestration/test_commit_message.py`.
  - Fini quand : tests verts ; `test_commit_message_module_is_pure` vert ; qualité verte.

- [x] **T18** `th commit-message` sur un rapport à section `paper` seule — R5
  - Tests (d'abord) : `tests/test_cli_commit_message.py::test_paper_only_report_prints_message` (rapport
    `data/runs/{S}.json` avec seulement une entrée `paper` après `--since` → `data: daily update S`, code 0),
    `::test_paper_entry_before_since_prints_empty_line`.
  - Fichiers : `tests/test_cli_commit_message.py` ; `src/tradinghelper/cli.py` seulement si un test l'exige (aucun
    changement attendu : la commande délègue à `build_commit_message`).
  - Fini quand : tests verts ; qualité verte.

- [x] **T19** [P] `commit-and-push.sh` : les suppressions sont commitées — R3
  - Tests (d'abord) : `tests/test_commit_and_push.py::test_deleted_files_are_committed` (un dossier
    `models/registry/old/` suivi puis supprimé, chemin `models/registry/` passé au script → commit qui supprime les
    fichiers, distant à jour ; cas de la rétention F06 R10).
  - Fichiers : `tests/test_commit_and_push.py` ; `scripts/ci/commit-and-push.sh` seulement si le test échoue
    (`git add -A -- <chemins>` devrait déjà suffire).
  - Fini quand : test vert (ou skip sans bash) ; qualité verte.

- [x] **T20** [P] `model.txt` en fins de ligne LF — R3 (fichiers commités par le weekly ; P4)
  - Tests (d'abord) : `tests/test_repo_hygiene.py::test_model_txt_forced_lf`
    (`git check-attr eol -- models/registry/x/model.txt` → `eol: lf`).
  - Fichiers : `.gitattributes` (`models/**/*.txt text eol=lf`, avec un commentaire : comparaison octet pour octet par
    `write_model`, F06), `tests/test_repo_hygiene.py`.
  - Fini quand : test vert ; `git ls-files --eol` inchangé pour les fichiers existants ; qualité verte.

## `daily.yml` : étape `th paper` et job `conclude` commun

- [x] **T21** Étape `paper` du daily (2 arrête, 1 continue) — R7
  - Tests (d'abord) : `tests/test_workflows.py::test_paper_exit_2_stops_and_1_continues` (script de l'étape exécuté
    sous `bash -eo pipefail` avec un faux `uv`, paramétré `(0, 0)`, `(1, 0)`, `(2, 2)`, output `exit_code=<code>` ;
    helper commun avec `_run_ingest_step`), `::test_paper_step_after_validate_before_commit` (ordre des étapes de
    `daily/pipeline` : ingest → validate → paper → commit), `::test_paper_step_runs_without_condition` (ni `if` ni
    `continue-on-error` : exécutée seulement si `validate` a réussi, donc aussi après un `th ingest` en code 1),
    `::test_pipeline_outputs[daily]` étendu (`paper_exit_code: ${{ steps.paper.outputs.exit_code }}`),
    `::test_backfill_has_no_paper_step`.
  - Fichiers : `.github/workflows/daily.yml` (étape `paper`, output de job, commentaire d'en-tête « M1 + M3 », retrait
    du commentaire `# [M3] …`), `tests/test_workflows.py`.
  - Fini quand : tests verts ; tous les tests M1 de `test_workflows.py` restent verts ; qualité verte.

- [x] **T22** Job `conclude` commun (`PAPER_EXIT_CODE`) dans `daily` et `backfill` — R7
  - Tests (d'abord) : `tests/test_workflows.py::test_conclude_runs_always[daily|backfill]` étendu (`env` contient
    `PAPER_EXIT_CODE: ${{ needs.pipeline.outputs.paper_exit_code }}`), `::test_conclude_outcome` étendu
    (`PAPER_EXIT_CODE` = `1` → échec avec pipeline et deploy en succès ; `""` ou `0` → ignoré ; combinaisons avec
    `INGEST_EXIT_CODE` vide), `::test_conclude_identical_across_workflows` (texte du `run:` et `env` de `conclude`
    identiques dans tous les `WRITERS` présents).
  - Fichiers : `.github/workflows/daily.yml`, `.github/workflows/backfill.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

## `weekly-train.yml`

- [x] **T23** Squelette de `weekly-train.yml` : déclencheurs, permissions, concurrence, jobs `deploy` et `conclude` —
  R1, R2, R4, R9, R11, R12
  - Tests (d'abord) : `tests/test_workflows.py::test_weekly_triggers` (`schedule` `0 12 * * 6` seul ;
    `workflow_dispatch` avec l'input `family` : `type: string`, `required: false`, `default: ""`) ; ajout de
    `weekly-train` aux tests paramétrés communs (`WRITERS`) : `::test_workflow_level_permissions`,
    `::test_pipeline_job_permissions`, `::test_caller_job_grants_pages_permissions`, `::test_data_writers_share_group`,
    `::test_job_timeouts` (`pipeline` 120, `conclude` 5), `::test_actions_pinned_by_sha`,
    `::test_jobs_run_on_ubuntu_latest`, `::test_pipeline_checks_out_branch_tip`, `::test_deploy_condition`,
    `::test_deploy_ref_is_pushed_or_head_sha`, `::test_conclude_runs_always`, `::test_conclude_identical_across_workflows`,
    `::test_conclude_outcome` ; `::test_weekly_pipeline_outputs` (`pushed_sha`, `head_sha` seulement).
  - Fichiers : `.github/workflows/weekly-train.yml` (checkout, setup-uv, `uv sync --locked`, `t0`, jobs `deploy` et
    `conclude` ; mêmes SHA d'actions que le daily), `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

- [x] **T24** Étapes du weekly : `th train` → `th backtest random` → `th promote` → commit, artefact — R3, R5, R6, R7,
  R14
  - Tests (d'abord) : `tests/test_workflows.py::test_weekly_step_order` (t0 → train → backtest → promote → commit →
    artefact), `::test_weekly_steps_fail_fast` (aucune étape `train`/`backtest`/`promote` avec `if`,
    `continue-on-error` ou `set +e` : un échec arrête le job, aucun commit partiel, Q17),
    `::test_weekly_backtest_runs_100_traders` (`uv run th backtest random --n 100`, sans `--family`),
    `::test_weekly_family_arguments` (scripts des étapes `train` et `promote` exécutés avec un faux `uv` :
    `TH_IN_FAMILY=""` → aucune option ; `lgbm_dir5` → `--family lgbm_dir5` ; Q18),
    `::test_weekly_family_input_is_never_executed` (valeur `$(touch pwned)` → passée telle quelle, aucun fichier créé),
    `::test_no_user_input_interpolated_in_run[weekly-train]`, `::test_commit_step_only_on_main[weekly-train]`,
    `::test_weekly_commit_uses_model_kind_and_paths` (`th commit-message --kind model --since "$T0"`, chemins
    `models/registry/ data/backtests/`, jamais `dashboard`), `::test_weekly_artifact_always_uploaded` (`if: always()`,
    chemins `models/registry/` et `data/backtests/`, `if-no-files-found: ignore`, 30 jours ; Q17).
  - Fichiers : `.github/workflows/weekly-train.yml`, `tests/test_workflows.py`.
  - Fini quand : tests verts ; qualité verte.

## Documentation

- [x] **T25** README, `CLAUDE.md`, architecture — R13, R15
  - Tests (d'abord) : `tests/test_repo_hygiene.py::test_readme_documents_weekly_train` (tableau des workflows :
    `weekly-train`, « samedi » et « 12 h UTC », enchaînement `th train` → `th backtest random` → `th promote` ;
    `th paper` dans la ligne du daily ; relance manuelle du weekly avec `family` ; paragraphe « premier champion » :
    sans promotion, le portefeuille `lgbm_dir5` reste en cash) ; `::test_readme_documents_actions_limits` étendu (un
    weekly en attente peut être annulé par un 3e run `data-writer`).
  - Fichiers : `README.md` (section « Mise en service »), `CLAUDE.md` (mention de `weekly-train` dans la ligne des
    workflows si utile), `specs/02-architecture.md` (vérifier que le schéma et l'arborescence citent `weekly-train.yml`
    et l'horaire Q19).
  - Fini quand : tests verts ; relecture : aucun `th signal` restant dans README, CLAUDE.md, architecture ; qualité verte.

## Vérification réelle et clôture

- [x] **T26** Runs réels sur GitHub (après fusion de la PR dans `main`, réseau) — R1–R3, R5–R9, R12
  1. `workflow_dispatch` de `weekly-train` sur `main`, sans `family` → commit `model: weekly training S` contenant
     `models/registry/` (registre + dossier du candidat) et `data/backtests/baselines.json`, deploy vert, run vert ;
     durées relevées (`th train` < 60 min, F06 R17 ; job < 120 min, R12) ; `manifest.json` publié porte le SHA de ce
     commit (R8) ; issue de la promotion notée (champion ou non).
  2. `workflow_dispatch` du daily sur `main` (ou premier daily planifié après la fusion) → commit `data: daily update S`
     contenant `data/portfolios/*.json` (5 portefeuilles créés) et `data/signals/{D}.json` + `latest.json`, section
     `paper` dans `data/runs/{S}.json`, deploy vert, durée < 15 min (R12).
  3. 2e `workflow_dispatch` du daily pour la même séance → `th paper` sans changement, « rien à publier », aucun
     commit, run vert (R3, R5).
  4. `workflow_dispatch` du backfill (`symbols: AAPL`, sans `full`) → run vert avec le `conclude` commun
     (`PAPER_EXIT_CODE` vide), aucun commit (R7).
  - Fini quand : liens des runs et SHA des commits consignés ici, comme pour T13.
  - Résultats (2026-12-07, après fusion de la PR #29, `main` = `c78cc44`) :
    1. ✅ [47732863453](https://github.com/Gasthorn/TradingHelper/actions/runs/47732863453) (`weekly-train`,
       `workflow_dispatch` sans `family`) : vert ; commit `adc54cb` `model: weekly training 2026-12-04` par
       `github-actions[bot]` (`models/registry/registry.json`, dossier `lgbm_dir5_20261204_55c0e9/` : `model.txt`,
       `model_card.json`, `oos_equity.json` ; `data/backtests/baselines.json`) ; deploy vert ; `manifest.json` publié
       avec `git_sha` = `adc54cb3…` (R8). Durées : job `pipeline` 1 min 04 (`th train` 17 s pour 48 segments OOS
       2015-01-05 → 2026-12-04, `th backtest random --n 100` 29 s, `th promote` 1 s), run complet 2 min 03
       (R12 : < 120 min). Promotion : **non promu**
       (`excess_vs_buy_hold` : CAGR OOS 19,13 % contre 28,95 % pour `buy_hold`, AUC 0,498 ; percentile random 0,990)
       → aucun champion, `lgbm_dir5` en cash, comme prévu (P3, README « Premier champion »).
    2. ✅ [47732881508](https://github.com/Gasthorn/TradingHelper/actions/runs/47732881508) (daily, lancé pendant le
       weekly, mis en attente par `data-writer` puis exécuté à sa suite, R2) : `th ingest` 21 inchangés (aucune entrée
       `ingest`), `th paper` code 0 → commit `c1d790e` `data: daily update 2026-12-04` déclenché par la seule entrée
       `paper` (R3, R5, T17) : 5 portefeuilles `created` au 2026-12-04 (`buy_hold`, `buy_hold_spy`, `lgbm_dir5`,
       `random_s42`, `sma_cross`), `data/signals/2026-12-04.json` + `latest.json` (101 signaux), section `paper` de
       `data/runs/2026-12-04.json` ; deploy vert ; run 1 min 10 (R12 : < 15 min).
    3. ✅ [47733302910](https://github.com/Gasthorn/TradingHelper/actions/runs/47733302910) (2e daily de la séance) :
       « Signaux du 2026-12-04 : inchangés », aucune entrée `paper` ni `ingest` → « rien à publier, pas de commit »,
       `main` inchangé (`c1d790e`) ; deploy exécuté car lancement manuel sur `main` (R9) ; run vert.
    4. ✅ [47733321233](https://github.com/Gasthorn/TradingHelper/actions/runs/47733321233) (backfill
       `symbols: AAPL`, sans `full`) : 1 inchangé, aucun commit, `conclude` commun vert avec `PAPER_EXIT_CODE` vide
       (output non déclarée → `""`) ; de même `INGEST_EXIT_CODE` vide dans le weekly (étape 1) (R7, Q20).
    Remarque : le message de `commit-and-push.sh` sans commit (« Aucune ingestion depuis le début du run ») ne
    mentionne pas `th paper` ; libellé seulement, comportement conforme.

- [x] **T_final M3** Vérification : critère M3 de la spec (« Un `workflow_dispatch` de `weekly-train` commite le
  registre et déploie ») et non-régression des critères M1 (→ `/spec-verify F10`)

## Couverture des exigences (M3)

| Exigence | Tâches M3 | Remarque |
|---|---|---|
| R1 | T23, T26 | permissions de `weekly-train` |
| R2 | T23, T26 | `data-writer` partagé par le weekly |
| R3 | T17, T19, T20, T24, T26 | `paper` déclenche le commit ; chemins et suppressions du weekly |
| R4 | T23, T24 | pointe de branche, commit sur `main` seulement |
| R5 | T17, T18, T24, T26 | `D` tiré de `ingest` ou `paper` ; `--kind model` |
| R6 | T24, T26 | artefact du weekly (Q17) |
| R7 | T21, T22, T24, T26 | `th paper` 2/1/0 ; `conclude` commun ; weekly sans commit partiel |
| R8 | T26 | inchangé en M3 : vérifié sur le déploiement du weekly |
| R9 | T23, T26 | condition de `deploy` du weekly |
| R10 | — | inchangée en M3 (couverte en M1 par T7) |
| R11 | T23 | SHA épinglés dans le weekly |
| R12 | T23, T26 | `timeout-minutes` 120 ; durées réelles |
| R13 | T25 | README « Mise en service » |
| R14 | T24 | input `family` par `env:` |
| R15 | T25 | limites (weekly en attente annulable) |

Toutes les exigences touchées par M3 sont couvertes ; R10 n'a aucun élément `[M3]`. Le critère d'acceptation M3 est
prouvé par T26 (étape 1) puis T_final M3.
