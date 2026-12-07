# F10 — Orchestration GitHub Actions

- **Statut** : ✔️ Done (M1, 2026-12-02 : 11/11 critères prouvés ; R3, R5, R9 modifiés le 2026-12-02, Q15) — M3 : ✔️ Done (2026-12-07 : critère M3 prouvé en réel, M1 sans régression)
- **Milestone** : M1 (exigences et critères `[M1]` : daily sans signaux, deploy, backfill) puis M3 (`[M3]` : étapes signal/paper du daily, weekly-train)
- **Dépend de** : F00, F01, F02, F08 (M1) ; F05, F06, F07 pour les éléments `[M3]`
- **Contrats** : `03-data-contracts.md` §6 (lecture du rapport de run), §7 (`git_sha` du manifest)
- **Principes clés** : P5 (journalisation des réécritures), P6 (frugalité, aucun secret), P7 (rapport même en échec)
- **Référence** : `02-architecture.md` § « Pièges GitHub connus »

## Objectif
Faire tourner le pipeline sans intervention : chaque soir de bourse, ingérer, valider, commiter les données et publier le
dashboard ; à la demande, rattraper un historique ; en M3, produire signaux, portefeuilles fictifs et modèles.

## User stories
- En tant qu'owner, chaque soir de bourse, les données sont commitées et le dashboard public est à jour sans que j'intervienne.
- En tant qu'owner, si une étape échoue, le workflow est rouge, rien de corrompu n'est publié et le rapport de run est téléchargeable.
- En tant qu'owner, je relance un backfill d'un ou plusieurs symboles depuis l'interface Actions.

## Définitions
- **`S`** : dernière séance clôturée, définie par F01.
- **`T0`** : horodatage UTC pris au début du job `pipeline`, transmis aux commandes qui en ont besoin.
- **SHA poussé** : SHA du commit créé et poussé par le job `pipeline`, exposé en *output* du job (vide s'il n'y a pas eu de commit).
- **Régime normal** : run du daily en mode incrémental (F01 R3), sans réécriture d'historique ni relance de la source,
  sur l'univers de `config/universe.yaml` (≈ 20 tickers). Sa durée est celle du workflow complet (`pipeline` + `deploy`)
  affichée par GitHub.

## Workflows

### `daily.yml` `[M1]`, complété en `[M3]`
- Déclencheurs : `schedule: '30 22 * * 1-5'`, `workflow_dispatch`.
- `concurrency: { group: data-writer, cancel-in-progress: false }` au niveau du workflow.
- Job `pipeline` (`contents: write`) : checkout → setup uv (cache) → `th ingest` → `th validate` →
  `[M3]` `th paper` (portefeuilles et signaux, F07 R1) → commit & push (R3, R4) → output `pushed_sha`.
- Job `deploy` (`contents: read`, `pages: write`, `id-token: write`) : `needs: pipeline`, appelle
  `./.github/workflows/deploy-pages.yml` avec `ref: <pushed_sha>`, sous la condition de R9.

### `backfill.yml` `[M1]`
- `workflow_dispatch` avec inputs `symbols` (chaîne, facultative : vide = tout l'univers et le benchmark), `full`
  (booléen, défaut `false`), `start` (chaîne `YYYY-MM-DD`, facultative).
- Même `concurrency` que le daily. → `th ingest [--symbols …] [--full] [--start …]` → `th validate` → commit & push
  (`--kind backfill`) → deploy (mêmes règles que le daily).
- Les inputs sont transmis par `env:` (R14) ; leur validation (symbole inconnu, `--start` sans `--full`, date invalide ou
  future) est celle de F01 R13 : code 2, aucun appel réseau, donc arrêt immédiat selon R7.

### `deploy-pages.yml` (réutilisable) `[M1]`
- Déclencheurs : `workflow_call` (input `ref`), `push` sur `main` touchant les chemins de R10, `workflow_dispatch`.
- `concurrency: { group: pages, cancel-in-progress: false }` — jamais `data-writer` (R2).
- `permissions: { contents: read, pages: write, id-token: write }`.
- Checkout de `ref` (défaut : `github.sha`) → `th export` avec `TH_GIT_SHA` = SHA extrait → `npm ci` →
  `npm run build` avec `TH_DASHBOARD_BASE=/<nom du dépôt>/` (F00 R14, F09 R10) → `npm run check:dist` →
  `actions/upload-pages-artifact` (`dashboard/dist`) → `actions/deploy-pages` (environnement `github-pages`).

### `weekly-train.yml` `[M3]`
- Déclencheurs : `schedule: '0 12 * * 6'` (samedi midi UTC, après le daily du vendredi malgré les retards du cron, Q19),
  `workflow_dispatch` (input `family`, facultatif).
- Même `concurrency` que le daily. `timeout-minutes: 120` sur le job `pipeline` (P6).
- `th train [--family F]` (sans `family` : chaque famille ML active de `config/strategies.yaml`) →
  `th backtest random --n 100` → `th promote [--family F]` (même valeur que pour `th train`, Q18) → commit
  (`--kind model`, chemins `models/registry/` et `data/backtests/`, F05 R13–R14) → deploy.

### `ci.yml`
- Créé par F00 (R15–R17). F10 n'y ajoute rien : le test e2e smoke du dashboard appartient à F09 (R25).

## Exigences

### Permissions et concurrence
- **R1** `[M1]` Chaque workflow DOIT déclarer `permissions` au niveau du workflow **et** de chaque job, selon ce tableau
  (aucune autre permission) :

  | Workflow / job | Permissions |
  |---|---|
  | `daily` / `pipeline`, `backfill` / `pipeline`, `weekly-train` / `pipeline` | `contents: write` |
  | job `deploy` appelant `deploy-pages.yml` (dans `daily`, `backfill`, `weekly-train`) | `contents: read`, `pages: write`, `id-token: write` |
  | `deploy-pages` | `contents: read`, `pages: write`, `id-token: write` |
  | niveau workflow de `daily`, `backfill`, `weekly-train` | `contents: read` |

  Le job appelant d'un workflow réutilisable DOIT accorder lui-même les permissions du workflow appelé (elles ne peuvent
  pas dépasser celles de l'appelant).
- **R2** `[M1]` `daily`, `backfill` et `weekly-train` DOIVENT partager le groupe `concurrency` `data-writer` avec
  `cancel-in-progress: false`. `deploy-pages` DOIT utiliser le groupe `pages` avec `cancel-in-progress: false` et NE DOIT
  PAS utiliser `data-writer` (un workflow appelé dans le même groupe que son appelant se bloque ou s'annule).

### Commit et push
- **R3** `[M1]` Le commit DOIT être fait par `github-actions[bot]`
  (`41898282+github-actions[bot]@users.noreply.github.com`), seulement si `git status --porcelain -- <chemins>` n'est
  pas vide (fichiers modifiés **ou non suivis**) **et**, pour `daily` et `backfill`, si une exécution `th ingest`
  démarrée à `T0` ou après figure dans un rapport de run (F01 R15 : un fichier de prix a changé ou un ticker a échoué).
  Sans elle, rien n'est commité, même si `th validate` a ajouté une entrée au rapport existant (F02 R7 : jour férié,
  2e run de la séance) ; cette entrée reste dans l'artefact du run. `[M3]` Une exécution `paper` démarrée à `T0` ou
  après (F07 R14 : un fichier a été écrit ou une stratégie a échoué) déclenche aussi le commit (amendement du 2026-12-06). Le commit n'ajoute que ces chemins : `data/` pour `daily` et `backfill`,
  `models/registry/` et le chemin F05 pour `weekly-train`. Il NE DOIT jamais inclure `dashboard/public/data/`.
- **R4** `[M1]` Le push DOIT faire `git pull --rebase` avant, avec 3 tentatives au plus. Il DOIT être exécuté seulement
  si `github.ref == 'refs/heads/main'` ; sur une autre branche, le job s'arrête avant le commit sans échouer.
- **R5** `[M1]` Le message de commit DOIT être produit par `th commit-message --kind {daily|backfill|model} --since T0`
  (sans appel réseau, testé par pytest), qui affiche sur stdout :
  - `daily` : `data: daily update {D}` ; `backfill` : `data: backfill {D}` ; `model` : `model: weekly training {D}` ;
  - suivi de ` (history rewrite: A, B)` QUAND au moins une entrée `ingest` démarrée à `T0` ou après contient un ticker
    avec `history_rewritten: true` (symboles triés, dédoublonnés). C'est la journalisation explicite exigée par P5 (F01 R4).

  `D` = `session_date` des rapports `data/runs/*.json` ayant une entrée `ingest` (`[M3]` ou `paper`) démarrée à `T0` ou
  après (la plus récente) ; à défaut, `S` calculée à l'exécution. Seules les entrées démarrées à `T0` ou après sont prises en compte,
  pour ne pas reprendre les réécritures d'un run antérieur de la même séance.

  QUAND `--kind` vaut `daily` ou `backfill` et qu'aucune entrée `ingest` n'a démarré à `T0` ou après, la commande DOIT
  afficher une ligne vide (« rien à publier », code 0) ; `commit-and-push.sh` DOIT traiter un message vide comme
  « rien à commiter » (R3), sans commit et avec `pushed_sha` vide.

### Échecs et rapport
- **R6** `[M1]` QUAND une étape échoue, le workflow DOIT quand même téléverser `data/runs/` comme artefact
  (`if: always()`, `if-no-files-found: ignore`) et finir en échec (notification GitHub standard). `[M3]` Pour
  `weekly-train`, qui n'écrit pas `data/runs/`, l'artefact contient `models/registry/` et `data/backtests/` (Q17).
- **R7** `[M1]` Comportement selon les codes de sortie :
  - `th ingest` code **2** (config/arguments) → arrêt immédiat : pas de validate, commit ni deploy ;
  - `th ingest` code **1** (tous les tickers tentés en échec, P7) → `th validate` est exécuté ; s'il sort en 0, le
    rapport est commité et déployé (pour que la page Health montre la panne), puis le job **finit en échec** ;
  - `th ingest` code **0** avec des tickers `failed` (échec partiel) → le workflow reste vert ; l'échec est visible dans
    le rapport et la page Health ;
  - `th validate` code **1** ou **2** (F02 R6) → les étapes suivantes, le commit et le déploiement NE DOIVENT PAS être exécutés ;
  - `[M3]` `th paper` est exécuté après un `th validate` en code 0, y compris après un `th ingest` en code 1 (il ne fait
    alors rien de nouveau, F07 Q11) ;
  - `[M3]` `th paper` code **2** (config) → ni commit ni déploiement ; code **1** (données invalides ou au moins une
    stratégie en échec, F07 R2, R13) → ce qui a été écrit (autres stratégies, rapport) est commité et déployé, puis le
    job **finit en échec** (P7, comme `th ingest` en code 1) ;
  - `[M3]` `weekly-train` : `th train`, `th backtest random` ou `th promote` en code non nul → arrêt immédiat, ni
    commit ni déploiement, job en échec (pas de commit partiel, Q17). Un candidat non promu (`th promote` en code 0)
    est commité.

### Déploiement
- **R8** `[M1]` Le déploiement DOIT publier exactement le SHA poussé : `deploy-pages` fait le checkout de l'input `ref`
  et exporte `TH_GIT_SHA` égal au SHA extrait, de sorte que `manifest.json` porte ce SHA (F08 R11). `GITHUB_SHA`,
  qui désigne le commit déclencheur d'un run `schedule` et non le commit de données, n'est pas utilisé pour cela.
- **R9** `[M1]` Le job `deploy` de `daily`, `backfill` et `weekly-train` DOIT s'exécuter SSI un commit a été poussé
  (`pushed_sha` non vide) **ou** le run est un `workflow_dispatch` sur `main` ; dans ce dernier cas sans commit,
  `ref` = SHA courant de `main`. Un `workflow_dispatch` sur une autre branche ne déploie jamais (R4). Un run planifié
  sans nouvelle donnée (jour férié, 2e run de la séance) ne commite rien (R3) et ne déploie donc pas.
- **R10** `[M1]` `deploy-pages` DOIT se déclencher sur un `push` vers `main` touchant `dashboard/**`, `src/**`,
  `config/**`, `data/**`, `models/**`, `pyproject.toml` ou `uv.lock` (les pushes du bot ne déclenchent rien :
  `GITHUB_TOKEN`, d'où l'appel explicite par R9).

### Divers
- **R11** `[M1]` Les actions tierces DOIVENT être épinglées par SHA de commit.
- **R12** `[M1]` Le daily DOIT durer < 15 min en régime normal. Chaque job DOIT déclarer `timeout-minutes` :
  30 pour le job `pipeline` de `daily` et `backfill` (P6), 120 pour celui de `weekly-train` (P6), 15 pour `deploy-pages`.
- **R13** `[M1]` Le README DOIT documenter, dans une section « Mise en service » :
  - le réglage manuel Pages → Source « GitHub Actions » (sans lui, le premier déploiement échoue) ;
  - que le réglage Actions → « Workflow permissions » peut rester sur « Read repository contents » : les écritures sont
    accordées par les clés `permissions` des workflows (R1) ;
  - qu'une protection de `main` ne doit pas empêcher `github-actions[bot]` de pousser ;
  - la relance manuelle (`workflow_dispatch`) du daily, du backfill et de `deploy-pages`, et les limites de R15.
- **R14** `[M1]` Aucune étape `run:` NE DOIT interpoler directement une valeur fournie par l'utilisateur
  (`${{ inputs.* }}`, `${{ github.event.inputs.* }}`) : ces valeurs DOIVENT passer par `env:` et être citées
  (`"$VAR"`) dans le script, pour empêcher l'injection de commandes.
- **R15** `[M1]` Les limites suivantes de GitHub Actions sont acceptées et DOIVENT être documentées (README) :
  - un groupe `concurrency` ne garde qu'**un** run en attente : un 3e run annule celui qui attend (un daily annulé est
    rattrapé par le suivant, F01 R3 ; un backfill annulé est à relancer) ;
  - les runs `schedule` peuvent être retardés ou sautés : `S` (F01) gère le passage de minuit, et le run suivant
    rattrape les séances manquées ;
  - un commit poussé dont le déploiement échoue laisse le site sur l'export précédent jusqu'au prochain déploiement
    (R9) ou à une relance manuelle de `deploy-pages` ;
  - les notifications d'échec d'un run `schedule` vont à la dernière personne ayant modifié le cron.

## Critères d'acceptation

### M1
- [x] Test sur `.github/workflows/*.yml` (PyYAML) : permissions du tableau R1 au niveau workflow et job, groupes
  `concurrency` de R2, aucune action tierce non épinglée par un SHA de 40 caractères, `timeout-minutes` de R12 sur
  chaque job, aucun `${{ inputs.* }}` ni `${{ github.event.inputs.* }}` dans un `run:`. (R1, R2, R11, R12, R14) — Preuve : `tests/test_workflows.py` (82 tests : `test_workflow_level_permissions`, `test_deploy_pages_job_permissions`, `test_pipeline_job_permissions`, `test_caller_job_grants_pages_permissions`, `test_data_writers_share_group`, `test_deploy_pages_uses_own_group`, `test_actions_pinned_by_sha`, `test_job_timeouts`, `test_no_user_input_interpolated_in_run`, `test_backfill_input_is_never_executed`).
- [x] `th commit-message` : sans réécriture → `data: daily update 2026-11-23` ; avec réécritures AAPL et MSFT dans une
  entrée postérieure à `T0` → `… (history rewrite: AAPL, MSFT)` ; réécriture dans une entrée antérieure à `T0` ignorée ;
  `--kind backfill` et `--kind model` ; aucune entrée `ingest` à partir de `T0` → ligne vide pour `daily` et
  `backfill`, `model: weekly training S` pour `model`. (R5) — Preuve : `tests/orchestration/test_commit_message.py` (`test_daily_without_rewrite`, `test_rewrite_symbols_sorted_deduplicated`, `test_entries_before_since_ignored`, `test_backfill_and_model_prefixes`, `test_nothing_to_publish_without_recent_ingest`, `test_model_falls_back_to_session`), `tests/test_cli_commit_message.py` (26 tests au total).
- [x] Rapport existant avec une entrée `validate` ajoutée mais aucune entrée `ingest` à partir de `T0` (jour férié,
  2e run) → `th commit-message` affiche une ligne vide et `commit-and-push.sh` ne commite rien (`pushed_sha` vide),
  bien que `git status` voie le rapport modifié ; en réel, un 2e `workflow_dispatch` du daily pour la même séance ne
  crée aucun commit. (R3, R5, R9) — Preuve : `test_validate_only_report_prints_empty_line`, `test_commit_and_push.py::test_empty_message_commits_nothing` ; réel : [46934014742](https://github.com/Gasthorn/TradingHelper/actions/runs/46934014742) (2e run manuel de la séance du 2026-12-01, « rien à publier », `main` inchangé) et [46934401331](https://github.com/Gasthorn/TradingHelper/actions/runs/46934401331) (run planifié sans nouvelle donnée : aucun commit, deploy sauté).
- [x] Un nouveau fichier non suivi sous `data/` (ex. `data/runs/{S}.json`) est commité ; aucun diff → aucun commit,
  `pushed_sha` vide, pas de deploy. (R3, R9) — Preuve : `test_commit_and_push.py::test_untracked_file_is_committed`, `::test_no_change_no_commit_empty_pushed_sha`, `test_workflows.py::test_deploy_condition` ; réel : [46934401331](https://github.com/Gasthorn/TradingHelper/actions/runs/46934401331) (deploy sauté sans commit).
- [x] Un `workflow_dispatch` du daily sur `main` réussit de bout en bout ; un `workflow_dispatch` sur une autre branche
  s'arrête avant le commit, sans échec. (R4, R9) — Preuve : réel : [45669168355](https://github.com/Gasthorn/TradingHelper/actions/runs/45669168355) (vert, commit `0586a75`, deploy), [45669886773](https://github.com/Gasthorn/TradingHelper/actions/runs/45669886773) (branche de test : commit et deploy sautés, vert) ; `test_commit_step_only_on_main`.
- [x] Deux runs `data-writer` lancés simultanément s'exécutent l'un après l'autre sans conflit ; le deploy appelé ne se
  bloque pas. (R2) — Preuve : réel après correctif (PR #9) : [45671867859](https://github.com/Gasthorn/TradingHelper/actions/runs/45671867859) puis [45671872427](https://github.com/Gasthorn/TradingHelper/actions/runs/45671872427), déclenchés sur `bd2aeba`, exécutés l'un après l'autre, commits `4c4b2a1` puis `d876598` poussés à la 1re tentative, deux deploys verts ; `test_pipeline_checks_out_branch_tip`, `test_commit_and_push.py::test_rebases_over_concurrent_push`.
- [x] Fixture de prix corrompue sur `main` puis daily : job rouge, artefact `data/runs/` présent, aucun commit, aucun
  deploy. (R6, R7) — Preuve : réel : [45670036615](https://github.com/Gasthorn/TradingHelper/actions/runs/45670036615), sur une branche jetable (pas `main` : `data/raw/` ne se modifie pas à la main ; l'arrêt a lieu avant l'étape de commit) : `AAPL 2026-11-20 ohlc_inconsistent`, run rouge, deploy sauté, artefact `run-report-45670036615` ; `test_ingest_exit_2_stops_and_1_continues`, `test_conclude_outcome`.
- [x] Après un daily, `https://<owner>.github.io/TradingHelper/data/manifest.json` contient `data_as_of = S` et
  `git_sha` = SHA du commit `data:` poussé. (R8) — Preuve : réel : après [46933905703](https://github.com/Gasthorn/TradingHelper/actions/runs/46933905703), `manifest.json` publié : `data_as_of` 2026-12-01, `git_sha` `f8847716…` = commit `f884771` (vérifié le 2026-12-02) ; de même `0586a75` (run [45669168355](https://github.com/Gasthorn/TradingHelper/actions/runs/45669168355)) et `2120e06` (backfill) ; `test_git_sha_*` (8 tests).
- [x] Les 5 premiers daily réels en régime normal durent chacun < 15 min (durées relevées dans la vérification). (R12) — Preuve : [45754174663](https://github.com/Gasthorn/TradingHelper/actions/runs/45754174663) 1 min 11 s, [45939918065](https://github.com/Gasthorn/TradingHelper/actions/runs/45939918065) 1 min 02 s, [46105960208](https://github.com/Gasthorn/TradingHelper/actions/runs/46105960208) 1 min 03 s, [46633103493](https://github.com/Gasthorn/TradingHelper/actions/runs/46633103493) 2 min 27 s, [46934401331](https://github.com/Gasthorn/TradingHelper/actions/runs/46934401331) 25 s (retards de GitHub de 5 h 30 à 19 h, R15) ; `test_job_timeouts`.
- [x] `workflow_dispatch` du backfill avec `start` et sans `full` → job en échec sur le code 2 de `th ingest`, aucun
  commit ; avec `symbols: AAPL`, `full: true` → commit `data: backfill … (history rewrite: AAPL)` et deploy. (R5, R7, R14) — Preuve : réel : [45670168209](https://github.com/Gasthorn/TradingHelper/actions/runs/45670168209) (« --start n'a de sens qu'avec --full », rouge, aucun commit), [45670325252](https://github.com/Gasthorn/TradingHelper/actions/runs/45670325252) (commit `2120e06` `data: backfill 2026-11-24 (history rewrite: AAPL)`, deploy) ; `test_backfill_ingest_arguments`.
- [x] Les daily et deploy réussissent avec le réglage « Read repository contents » ; le README contient la section
  « Mise en service » avec les points de R13 et R15 (grep). (R1, R13, R15) — Preuve : réglage passé en lecture seule le 2026-11-25 (`gh api …/actions/permissions/workflow` → `"default_workflow_permissions":"read"`), tous les runs réels ci-dessus verts dans ce réglage ; `test_readme_has_mise_en_service_section`, `test_readme_documents_actions_limits`, `test_readme_mentions_dashboard_url_and_github_settings`.

### M3
- [x] Un `workflow_dispatch` de `weekly-train` commite le registre et déploie. (Workflows) — Preuve : réel : [47732863453](https://github.com/Gasthorn/TradingHelper/actions/runs/47732863453) (2026-12-07, `main`, sans `family`) : vert, commit `adc54cb` `model: weekly training 2026-12-04` par `github-actions[bot]` (`models/registry/registry.json`, `lgbm_dir5_20261204_55c0e9/`, `data/backtests/baselines.json`), deploy vert, `manifest.json` publié avec `git_sha` `adc54cb3…` ; run 2 min 03. Suite du M3 (T26) : daily [47732881508](https://github.com/Gasthorn/TradingHelper/actions/runs/47732881508) → commit `c1d790e` (5 portefeuilles, signaux du 2026-12-04, déclenché par la seule entrée `paper`), relance sans commit [47733302910](https://github.com/Gasthorn/TradingHelper/actions/runs/47733302910), backfill vert avec le `conclude` commun [47733321233](https://github.com/Gasthorn/TradingHelper/actions/runs/47733321233) ; structure : `tests/test_workflows.py` (141 tests), `tests/orchestration/test_commit_message.py`, `tests/test_cli_commit_message.py`, `tests/test_commit_and_push.py::test_deleted_files_are_committed`, `tests/test_repo_hygiene.py::test_readme_documents_weekly_train`, `::test_model_txt_forced_lf`.

## Hors périmètre
- Test e2e smoke du dashboard : porté par F09 (R25), y compris son ajout à `ci.yml`.
- Une section `run-report` du rapport de run : chaque commande écrit déjà sa section, avec ses durées (contrat §6).

## Dépendances introduites
Aucune (PyYAML, déjà présent, sert au test des workflows).

## Pré-requis sur d'autres specs
- **F08 R11** : ordre de résolution de `git_sha` modifié (`TH_GIT_SHA` > `git rev-parse HEAD` > `GITHUB_SHA` > `null`) ;
  l'implémentation de ce changement est une tâche de F10.

## Décisions (validées le 2026-11-25)
- **Q1** Exigences et critères étiquetés `[M1]`/`[M3]` (comme F08). Le backfill passe en M1 (il ne dépend que de F01).
- **Q2** Pas de commande `th run-report` : chaque commande écrit sa section du rapport (contrat §6).
- **Q3** Ingestion entièrement en échec (code 1) : le rapport est commité et déployé, puis le job échoue (P7) (R7).
- **Q4** Échec partiel (code 0 avec tickers `failed`) : workflow vert, échec visible dans Health (R7).
- **Q5** Pas de déploiement sans nouveau commit, sauf `workflow_dispatch` (R9).
- **Q6** `git_sha` : checkout du SHA poussé + variable `TH_GIT_SHA`, et modification de F08 R11 (R8).
- **Q7** Logique testable en Python : `th commit-message` ; les workflows ne contiennent que de l'enchaînement (R5).
- **Q8** Le test e2e Playwright reste à F09 (R25) ; F10 ne modifie pas `ci.yml`.
- **Q9** `deploy-pages` se déclenche sur les pushes humains touchant dashboard, code, config, données ou modèles (R10).
- **Q10** Weekly : sans input `family`, toutes les familles ML actives ; commit de `models/registry/**` et du fichier de
  distribution des random traders (emplacement fixé par F05 R13–R14).

- **Q11** Inputs utilisateur passés par `env:` ; validation des arguments du backfill déléguée à F01 R13 (R14).
- **Q12** Régime normal défini (Définitions) ; `timeout-minutes` 30 / 120 / 15 alignés sur P6 (R12).
- **Q13** Le réglage dépôt « Read and write permissions » n'est plus exigé : les clés `permissions` suffisent et
  gardent le défaut en lecture seule (R1, R13).
- **Q14** File d'attente `concurrency`, retards du cron, déploiement en échec et notifications : limites acceptées et
  documentées, sans mécanisme supplémentaire (R15).

### Décision du 2026-12-02 (vérification T13)
- **Q15** Le run planifié de Thanksgiving a commité et déployé l'entrée ajoutée par `th validate` au rapport existant
  (commit `b509c3f`), contrairement à R9. Correction dans F10 seule (F02 inchangée) : `daily` et `backfill` ne commitent
  que si une exécution `th ingest` a écrit dans le rapport depuis `T0` ; sinon `th commit-message` affiche une ligne vide
  et `commit-and-push.sh` ne commite rien (R3, R5, R9).

### Amendement du 2026-12-06 (revue F07)
- **Q16** `th signal` et `th paper` fusionnés en une commande `th paper` (F07 Q1, P2) : le daily M3 n'a qu'une étape ;
  une exécution `paper` déclenche le commit comme une exécution `ingest` (R3, R5) ; codes de sortie de `th paper`
  traités en R7.

### Décisions du 2026-12-07 (plan M3)
- **Q17** Weekly : artefact `models/registry/` + `data/backtests/` (R6) ; une commande en échec arrête tout, sans
  commit partiel ni déploiement (R7).
- **Q18** `--family` est passé à `th train` et à `th promote` ; `th backtest random` ne prend pas de famille.
- **Q19** Horaire du weekly : `0 12 * * 6` (samedi midi UTC) au lieu de `0 3 * * 6`, pour passer après le daily du
  vendredi malgré les retards du cron observés (R15).
- **Q20** Le script du job `conclude` est commun aux trois workflows (copies identiques vérifiées par un test) ; pas
  d'ADR pour M3.

## Questions ouvertes
Aucune.
