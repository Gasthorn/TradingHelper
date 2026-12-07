# CLAUDE.md — TradingHelper

Outil d'aide au trading 100 % GitHub : Actions (ingestion yFinance, entraînement, paper trading) + Pages (dashboard).
Le projet est développé en **Spec-Driven Development (SDD)**. Lis ce fichier en entier avant toute tâche.

## Documents de référence (à lire selon la tâche)
- `specs/00-constitution.md` — principes non négociables. **Toujours** les respecter.
- `specs/01-vision.md` — périmètre v1 / hors périmètre.
- `specs/02-architecture.md` — stack, arborescence, abstraction `Strategy`, pièges GitHub.
- `specs/03-data-contracts.md` — formats JSON. Toute modif de contrat = modif de `schemas.py` + `th schemas` + `schema_version`.
- `specs/features/Fxx-*/spec.md` — exigences (R1…) et critères d'acceptation de chaque feature.
- `specs/roadmap.md` — ordre des features et statut.

## Workflow SDD (obligatoire)
1. **Spec** (`spec.md`) — le QUOI/POURQUOI. Rédigée/validée par l'humain. Ne jamais coder sans spec au statut ✅ Approved.
2. **Plan** (`plan.md`) — le COMMENT : fichiers touchés, signatures, choix techniques, risques. → `/spec-plan Fxx`
3. **Tasks** (`tasks.md`) — liste ordonnée de petites tâches (≤ ~1 h), chacune liée à des exigences `Rn`. → `/spec-tasks Fxx`
4. **Implement** — une tâche à la fois, tests d'abord. → `/spec-implement Fxx [Tn]`
5. **Verify** — chaque critère d'acceptation coché avec preuve (test, commande). → `/spec-verify Fxx`

Règles :
- Si l'implémentation révèle un problème dans la spec, **s'arrêter** et proposer une modification de spec, ne pas improviser.
- Une décision d'architecture non triviale → ADR dans `specs/adr/NNNN-titre.md` (template dans `specs/_templates/`).
- Mettre à jour le statut dans l'en-tête de la spec et dans `specs/roadmap.md`.
- Un commit = une tâche ; message `feat(F01): T3 incremental download (R1, R2)`.

## Commandes
```bash
uv sync                          # installer
uv run th --help                 # CLI du pipeline
uv run pytest                    # tests (aucun appel réseau autorisé)
uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov=tradinghelper.portfolio --cov-fail-under=90  # couverture ≥ 90 % imposée en CI (F04 R22, F07)
uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/
uv run th schemas                # régénérer schemas/ depuis schemas.py
uv run th ingest                 # télécharger les cours (réseau) ; TH_DATA_DIR=<dossier> pour écrire ailleurs que data/
uv run th validate               # valider data/raw/prices/ (lecture seule) ; code 1 si règle bloquante violée
uv run th export [--out DIR]     # fichiers du dashboard (défaut dashboard/public/data/, reconstruit) depuis prix, runs, signaux, portefeuilles, baselines et registre (TH_MODELS_DIR) ; code 1 si source invalide
uv run th commit-message --kind daily|backfill|model --since T0   # message de commit des workflows (sans config)
uv run th backtest random [--n 100] [--p-trade 0.1] [--start D] [--end D]  # baselines + N random traders → data/backtests/baselines.json
uv run th train [--family F]     # walk-forward + modèle final des familles ML → models/registry/ (candidate) ; TH_MODELS_DIR=<dossier> pour écrire ailleurs
uv run th promote [--family F]   # dernier candidat vs champion (exige data/backtests/baselines.json de la même période) → registry.json
uv run th paper                  # avance les portefeuilles fictifs jusqu'à la dernière séance, écrit data/portfolios/ et data/signals/ (code 1 si une stratégie échoue)
cd dashboard && npm run gen:types         # régénérer src/types/ depuis schemas/ (après `uv run th schemas`)
cd dashboard && npm ci && npm run dev     # dashboard local (après `uv run th export`)
cd dashboard && npm test                  # tests unitaires du dashboard (Vitest, src/lib/ et src/data/)
cd dashboard && npm run test:e2e          # tests e2e (Playwright, Chromium : `npx playwright install chromium`)
cd dashboard && npm run lighthouse        # mesure Lighthouse de l'Overview (vérification F09 R26, hors CI)
uv run python tests/dashboard_fixtures.py # régénérer dashboard/tests/fixtures/ (--check : vérifier)
uv run python tests/export_m3_fixture.py # régénérer tests/fixtures/export/m3/ (sources M3 de l'export ; --check : vérifier)
uv run python tests/features/make_reference.py # régénérer tests/fixtures/features/ sans numpy (--check : vérifier)
```

## Conventions de code
- Python 3.12, typage complet, `from __future__ import annotations`, dataclasses/pydantic plutôt que dicts.
- Fonctions pures dans `features/` (`indicators.py` et `adjusted.py` — prix ajustés, partagés par features et labels — en numpy seulement), `data/market.py`, `backtest/costs.py`, `backtest/metrics.py`, `backtest/ranking.py` (modules purs du moteur F04 et du classement F05, numpy seulement, vérifiés par `test_f04_module_is_pure`), `backtest/reference.py` (backtest de référence F05, sans E/S), `models/dataset.py`, `models/evaluate.py`, `models/promote.py` (modules purs de F06 : jeu d'entraînement, métriques ML, promotion ; numpy seulement, vérifiés par `test_f04_module_is_pure`), `models/train.py` (entraînement d'une famille F06, sans E/S), `portfolio/signals.py` (signaux BUY/HOLD/SELL projetés de la décision du moteur, F07, module pur vérifié par `test_f04_module_is_pure`), `portfolio/paper.py` (avance des portefeuilles fictifs F07, sans E/S), `data/bars.py`, `data/quality.py` (règles de qualité), `export/build.py` (construction des fichiers du dashboard), `orchestration/commit_message.py` (message de commit des workflows), `dashboard/src/lib/` (formats, dates, routes, séries, marqueurs, thème ; M3 : signaux, classement, base 100, portefeuille, modèles, santé) ; effets de bord (réseau, fichiers) isolés dans `data/source.py` (seul module qui importe yfinance ; pandas aussi autorisé dans `features/builder.py` et `features/labels.py`, F03), `data/storage.py`, `data/ingest.py`, `data/validate.py`, `models/registry.py` (registre de modèles, écritures atomiques), `export/dashboard.py`, `cli.py` ; `lightgbm` n'est importé que par `models/lgbm.py` (famille `lgbm_dir5`, F06) ; côté dashboard, `dashboard/src/data/loader.ts` (seul module qui appelle `fetch`) ; `lightweight-charts` n'est importé que par `dashboard/src/charts/` (`priceChart.ts`, `lineChart.ts`, chargés à la demande ; boîtes à moustaches et calibration en SVG, ADR 0006).
- Workflows GitHub Actions (`daily`, `backfill`, `weekly-train`, `deploy-pages`) : logique de décision hors du YAML (commandes `th`, `scripts/ci/commit-and-push.sh`), structure vérifiée par `tests/test_workflows.py` ; job `conclude` identique dans les trois workflows qui commitent (F10 Q20) ; actions tierces épinglées par SHA.
- Jamais d'appel réseau dans les tests : utiliser `FakePriceSource` et les fixtures de `tests/fixtures/`.
- Toute stochasticité passe par un `numpy.random.Generator` seedé reçu en paramètre ; le moteur (`backtest/`) n'en a aucune (R16). Exception : `random_trader` dérive son Generator de `(seed, date)` à chaque séance (F05 R7, reproductibilité incrémentale) ; `strategies/random_trader.py` est le seul module de `src/` à importer `numpy.random` (`test_numpy_random_confined_to_random_trader`). Seconde exception (F06 R16) : le `seed` entier passé à LightGBM (`params.seed` de l'entrée `ml_classifier`, avec `deterministic`, `force_col_wise` et `num_threads` fixés) ; aucun module de F06 n'importe `numpy.random`.
- Toute stratégie DOIT passer le harnais anti-look-ahead `tests/support/look_ahead.py::assert_no_look_ahead` (P1 ; F05 et F06 l'appliquent à chaque stratégie du registre).
- Nouvelle stratégie : l'ajouter à `strategies.REGISTRY` (type → fabrique, params validés par un modèle pydantic strict) ; une entrée d'exemple dans `tests/strategies/test_baselines_look_ahead.py` est exigée.
- Nouvelle famille ML (F06 R14) : une classe implémentant `models.family.ModelFamily` enregistrée dans `models.family.FAMILIES` + une entrée `ml_classifier` (`id` = famille) dans `config/strategies.yaml`, sans toucher à `backtest/`, `strategies/ml_classifier.py` ni à la CLI. Les stratégies ML se construisent avec `strategies.build(entry, BuildContext)` (cache de features construit une fois par commande, ADR 0004).
- Écritures de fichiers de données : toujours atomiques via `storage` (`atomic_write_json` ; prix : `write_prices_if_changed`, sérialisation canonique `dumps_prices`).
- Dates : `datetime.date` pour les séances, UTC ISO-8601 pour les timestamps.
- Dashboard : TypeScript strict, types générés depuis `schemas/`, pas de framework lourd.
- Tests e2e du dashboard : données servies par interception depuis `dashboard/tests/fixtures/` (`empty`, `m1`, `m1-signals`, `m3` : portefeuilles, registre, backtest de référence), jamais depuis `public/data/` ; les graphiques canvas se vérifient par leurs attributs `data-*`, les SVG par leur DOM. Aucune métrique calculée côté client (P2, `src/lib/noMetrics.test.ts`).

## Interdits
- Pas de look-ahead (P1) : ne jamais accéder aux données au-delà de `ctx.date` dans une stratégie.
- Ne pas commiter `dashboard/public/data/`, features calculées, ni modèles > 2 Mo.
- Ne pas modifier à la main `data/raw/**` (sauf ADR) ni `schemas/*.json` (générés).
- Pas de passage d'ordre réel, pas de clé API de broker.
- Pas de nouvelle dépendance sans la justifier dans le `plan.md`.
