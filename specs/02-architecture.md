# Architecture

## Vue d'ensemble

```
                     ┌──────────────────────── GitHub Actions ─────────────────────────┐
                     │                                                                  │
 yFinance ──► [daily.yml] ingest ─► validate ─► paper (portefeuilles + signaux) ───┐   │
                     │      │                                   ▲                  │   │
                     │      ▼ commit                            │ modèles promus   │   │
                     │  data/raw/prices/*.json            models/registry/         │   │
                     │  data/portfolios/*.json                  ▲                  │   │
                     │  data/signals/*.json                     │                  │   │
                     │                                [weekly-train.yml]           │   │
                     │                        features ─► train ─► walk-forward    │   │
                     │                                   ─► compare vs champion    │   │
                     │                                   ─► promote ─► commit      │   │
                     │                                                             ▼   │
                     │                           [deploy-pages.yml] export ─► build ─► Pages
                     └──────────────────────────────────────────────────────────────────┘
                                                                                  │
                                                                                  ▼
                                                     Dashboard statique (Vite + TS + lightweight-charts)
```

## Choix techniques

| Domaine | Choix | Justification |
|---|---|---|
| Langage pipeline | Python 3.12 | Écosystème data/ML |
| Gestion deps | `uv` + `pyproject.toml` + `uv.lock`, backend de build `uv_build` | Rapide en CI, lockfile ; backend natif uv, sans dépendance de build supplémentaire (F00) |
| CLI | `typer` → commande `th` | Une commande par étape, appelée par les workflows |
| Configuration | `config/*.yaml` lus par PyYAML (clés dupliquées refusées), validés par `pydantic` v2 (`extra="forbid"`) | Erreurs explicites fichier + champ ; pas de `pydantic-settings`, aucune surcharge par variables d'environnement n'étant nécessaire (F00) |
| Données | `pandas`, `pyarrow` (en mémoire uniquement) | Standard |
| Source | `yfinance` | Gratuit (non officiel, voir P7) |
| Indicateurs | implémentation maison (`numpy`/`pandas`) | Évite `ta-lib` (binaire C pénible en CI) |
| ML | `scikit-learn`, `lightgbm` | CPU, rapide, modèles légers (< 1 Mo) |
| Validation | `pydantic` v2 + JSON Schema générés | Contrats partagés Python ↔ TS |
| Tests | `pytest`, `hypothesis`, `pytest-socket` | Propriétés (ex. invariants de portefeuille) ; réseau bloqué dans les tests |
| Qualité | `ruff`, `mypy --strict` | P9 |
| Dashboard | Vite + TypeScript + Preact | Statique, léger (~4 Ko), composants pour F09 — décidé en F00 (Q1) |
| Graphiques | `lightweight-charts` (TradingView, Apache-2.0) pour chandeliers et courbes datées (equity, drawdown) ; SVG inline pour les petits graphiques non temporels (ADR 0006) | Performants, petits, une seule bibliothèque |
| Hébergement | GitHub Pages via `actions/deploy-pages` | Gratuit |

## Arborescence cible

```
TradingHelper/
├── CLAUDE.md                    # Instructions pour Claude Code
├── README.md
├── pyproject.toml / uv.lock
├── config/
│   ├── universe.yaml            # Tickers suivis + métadonnées
│   ├── backtest.yaml            # Capital, frais, slippage, dates
│   └── strategies.yaml          # Stratégies actives + hyperparamètres
├── schemas/                     # JSON Schemas (générés depuis pydantic) — contrat avec le dashboard
├── data/                        # ✅ commité (P5)
│   ├── raw/prices/{TICKER}.json
│   ├── portfolios/{strategy_id}.json
│   ├── signals/{YYYY-MM-DD}.json + latest.json
│   ├── backtests/baselines.json  # Métriques des baselines + distribution des random traders (F05, hebdo)
│   └── runs/{YYYY-MM-DD}.json   # Rapport d'exécution du pipeline
├── models/
│   └── registry/
│       ├── registry.json        # Index : champion par famille, historique
│       └── {model_id}/          # model.txt (LightGBM), model_card.json (immuable), oos_equity.json (courbe OOS)
├── src/tradinghelper/
│   ├── cli.py
│   ├── config.py
│   ├── schemas.py               # Modèles pydantic (source de vérité des contrats)
│   ├── data/        ingest.py, source.py, bars.py, storage.py, validate.py, quality.py, calendar.py, market.py (pur)
│   ├── features/    indicators.py, adjusted.py, builder.py, labels.py
│   ├── strategies/  base.py, registry.py, _common.py, buy_hold.py, random_trader.py, sma_cross.py, ml_classifier.py
│   ├── backtest/    engine.py, state.py, costs.py (pur), metrics.py (pur), ranking.py (pur), reference.py, walk_forward.py
│   ├── portfolio/   paper.py (sans E/S : avance les portefeuilles, capture la décision du moteur), signals.py (pur : signaux, fusion, latest), F07
│   ├── models/      dataset.py (pur), evaluate.py (pur), promote.py (pur), train.py, family.py, lgbm.py, errors.py, registry.py
│   ├── export/      build.py (pur), dashboard.py
│   └── orchestration/ commit_message.py (pur, message de commit des workflows)
├── tests/                       # miroir de src/ + fixtures/ (données figées)
│   └── support/look_ahead.py    # harnais anti-look-ahead réutilisable (F04, appliqué par F05/F06)
├── research/                    # Notebooks d'exploration (non importés)
├── dashboard/                   # App Vite + Preact (F09)
│   ├── src/
│   │   ├── lib/                 # pur : formats, dates de séance, routes, séries, marqueurs, thème (Vitest)
│   │   ├── data/                # loader.ts (seul `fetch`, cache, erreurs typées), hooks de chargement
│   │   ├── pages/, components/, hooks/
│   │   ├── charts/              # priceChart.ts, lineChart.ts (lightweight-charts, chargés à la demande)
│   │   └── types/               # générés depuis schemas/ (`npm run gen:types`)
│   ├── e2e/                     # tests Playwright (desktop, mobile, base /TradingHelper/)
│   ├── tests/fixtures/          # ✅ commité : jeux d'export figés (tests/dashboard_fixtures.py)
│   └── public/data/             # ❌ non commité, rempli par `th export` en CI
├── specs/                       # SDD (ce dossier)
├── scripts/ci/commit-and-push.sh # commit + push des données par le bot (daily, backfill, weekly-train)
└── .github/workflows/
    ├── ci.yml
    ├── daily.yml
    ├── weekly-train.yml
    ├── backfill.yml
    └── deploy-pages.yml         # workflow réutilisable (workflow_call)
```

## Abstraction centrale : `Strategy`

```python
class Strategy(Protocol):
    id: str                                  # ex. "buy_hold", "random_s42", "lgbm_dir5"
    seed: int | None                         # recopié dans le portefeuille (P4)
    def fit(self, history: MarketDataView, until: date) -> None: ...         # vue limitée à `until` ; no-op pour les baselines
    def decide(self, ctx: DecisionContext) -> TargetWeights | None: ...     # None = ne rien changer
```

- `MarketData` (`data/market.py`, F04) : barres §2 par symbole + benchmark ; `view(until, since=None)` donne une vue
  tronquée sans copie.
- `DecisionContext` contient **uniquement** les données `<= ctx.date` (vue tronquée fournie par le moteur, P1 ; lire
  au-delà lève `LookAheadError`) + l'état courant du portefeuille (cash, positions, poids, equity), jamais de labels.
- `TargetWeights` = poids `symbol → float` avec `sum <= 1` (le reste en cash), poids `>= 0` (pas de short en v1),
  + raisons facultatives par symbole (champ `reason` des trades).
- Le moteur (`backtest.engine`) convertit les poids cibles en ordres, applique frais/slippage, exécute à l'open `t+1` ;
  prix ajustés des splits, dividendes versés en cash (F04).
- Modules purs du moteur : `data/market.py`, `backtest/costs.py`, `backtest/metrics.py`, `backtest/ranking.py` (F04,
  F05 ; numpy seulement, sans E/S ni aléa). Toute stratégie passe le harnais `tests/support/look_ahead.py::assert_no_look_ahead`, qui
  compare ses décisions sur les données complètes et sur `MarketData.truncated(t)` (copie physiquement tronquée).
- **Baselines (F05)** : `strategies.REGISTRY` associe chaque `type` de `config/strategies.yaml` à une fabrique ;
  `strategies.build(entry)` valide les `params` (`StrategyConfigError`, code 2). Les baselines sont des classes figées,
  sans état (`_common.py` : candidats, positions détenues, cotation, poids égaux) ; seul `random_trader.py` tire au
  sort, avec un générateur dérivé de `(seed, date)`. `backtest/reference.py` (sans E/S) simule les baselines et
  N random traders sur la période out-of-sample du walk-forward ; `th backtest random` écrit le résultat dans
  `data/backtests/baselines.json` (contrat §8, ADR 0003) et `backtest/ranking.py` classe une stratégie dans cette
  distribution (`random_percentile`).
- **Stratégies ML (F06)** : `strategies/ml_classifier.py` est générique ; il ne connaît que le protocole
  `models.family.ModelFamily` (`fit` avec validation, `predict`, `contributions`, `to_text`/`load`), dont les
  implémentations sont enregistrées dans `models.family.FAMILIES` (v1 : `lgbm_dir5`, `models/lgbm.py`, seul module
  qui importe `lightgbm`). `strategies.build(entry, context)` reçoit un `BuildContext` (données chargées, cache de
  features `models.dataset.FeatureCache` construit **une fois** par commande, racine du registre en mode production ;
  ADR 0004) ; les baselines l'ignorent. Modules purs de `models/` : `dataset.py` (cache, lignes d'entraînement,
  découpage temporel purgé), `evaluate.py` (AUC, log-loss, calibration), `promote.py` (conditions de promotion,
  transitions de statut, rétention) — numpy seulement. `train.py` (sans E/S) enchaîne walk-forward, métriques OOS,
  modèle final et model card ; `registry.py` écrit `models/registry/` atomiquement. `th train` écrit un
  `candidate` ; `th promote` le compare au champion (période commune des `oos_equity.json`, percentile des random
  traders de `baselines.json`, `excess_vs_buy_hold`) et met à jour `registry.json`, seule source du statut.
- **Paper trading et signaux (F07)** : `th paper` avance chaque portefeuille fictif avec `engine.run` en reprise
  incrémentale jusqu'à `D` (dernière séance des données) et recueille, par l'observateur `on_decision` du moteur, la
  décision prise à `D`. Les **signaux** (BUY/HOLD/SELL) en sont la projection : BUY/SELL ⇔ ordre en attente décidé à
  `D`, `target_weight` = poids cible ou courant ; une stratégie ML ajoute confiance, explication et `model_id` par le
  protocole facultatif `SignalAnnotator` (`annotate(ctx)`, lignes du cache de `D` seulement). `decide` n'est donc
  appelé qu'une fois par séance (P2). Une stratégie en échec n'empêche pas les autres d'avancer (P7).

## Convention temporelle
- Toutes les dates sont des **dates de séance** du marché (calendrier NYSE, `pandas_market_calendars`).
- Les cron sont en UTC : `daily.yml` à `30 22 * * 1-5` (après clôture US + marge yfinance) ; `weekly-train.yml` à
  `0 12 * * 6` (samedi midi, après le daily du vendredi malgré les retards du cron, F10 Q19).
- Un run sur jour férié détecte « pas de nouvelle séance » et sort proprement (pas de commit).

## Pièges GitHub connus (à gérer)
- Un push fait avec `GITHUB_TOKEN` **ne déclenche pas** d'autres workflows → le déploiement Pages est appelé
  explicitement comme job (`workflow_call`) à la fin de `daily.yml` et `weekly-train.yml`.
- Les workflows `schedule` sont désactivés après 60 jours sans activité du dépôt → les commits quotidiens suffisent,
  mais `daily.yml` doit aussi accepter `workflow_dispatch`.
- `concurrency: group: data-writer` partagé entre tous les workflows qui commitent, pour éviter les conflits de push.
- Les commits du bot utilisent `github-actions[bot]` et un message préfixé `data:` / `model:`.
- Permissions minimales par workflow (`contents: write` seulement où nécessaire ; `pages: write`, `id-token: write` pour le déploiement).
  Le job qui appelle un workflow réutilisable doit accorder lui-même les permissions de celui-ci.
- `deploy-pages.yml` utilise son propre groupe `concurrency` (`pages`) : un workflow appelé dans le même groupe que son
  appelant se bloque ou s'annule.
- Dans un run `schedule` ou un workflow appelé, `GITHUB_SHA` désigne le commit déclencheur, pas le commit de données
  poussé pendant le run (et `GITHUB_*` n'est pas surchargeable) → le déploiement fait le checkout du SHA poussé et
  transmet `TH_GIT_SHA` à `th export` (F10 R8).
- `git diff --quiet` ignore les fichiers non suivis → tester `git status --porcelain` avant de commiter (F10 R3).
- `actions/checkout` récupère par défaut le SHA du déclenchement : un run mis en attente par `data-writer` repartirait
  d'un `main` périmé et entrerait en conflit avec le commit du run précédent → les jobs qui commitent font le checkout
  de `github.ref` (pointe de la branche au démarrage du job).

## Volumétrie estimée
- 1 barre ≈ 90 octets → 20 tickers × 10 ans ≈ 4,5 Mo de JSON brut. Croissance ≈ 450 Ko/an. Acceptable pour git.
- Si l'univers dépasse ~200 tickers : basculer les données brutes sur une branche `data` orpheline (décision à documenter en ADR).
