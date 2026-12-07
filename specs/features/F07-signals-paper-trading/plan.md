# Plan — F07 Signaux quotidiens & portefeuilles fictifs

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.

## Résumé de l'approche
F07 livre une commande, `th paper`. Elle fait avancer le portefeuille fictif de chaque stratégie active avec le moteur
F04 en reprise incrémentale, puis publie les signaux de la séance `D` à partir de la décision que le moteur vient de
prendre (P2). Le code est réparti en couches, comme pour F05 et F06 :

1. **Moteur (F04 A7)** : `engine.run` accepte un observateur facultatif `on_decision(ctx, result, orders)`, appelé à la
   fin de l'étape 4 de chaque séance. Sans observateur, rien ne change.
2. **Stratégies (F06 A1)** : le protocole facultatif `SignalAnnotator` (`model_id`, `horizon_days`, `annotate(ctx)`) est
   défini dans `strategies/base.py`. `MlClassifier` l'implémente par-dessus sa méthode existante
   `predictions(ctx, explain=True)`. La fabrique de production lui transmet le `model_id` du champion chargé.
3. **`portfolio/signals.py` (pur)** : passe d'une décision capturée à `D` aux entrées §4 (R10). Ce module fusionne aussi
   avec le fichier existant (R11) et choisit le fichier `latest` (R12).
4. **`portfolio/paper.py` (sans E/S)** : avance une stratégie. Il crée le portefeuille (R3), insère le `model_switch`
   (R6), appelle `engine.run` avec l'observateur (R4, R9) et classe le résultat (`created`, `advanced`, `unchanged`,
   `pending_inception`, `failed`, R13). Toutes les entrées (états lus, stratégies construites, données, config,
   calendrier) sont reçues en paramètres.
5. **`data/storage.py` (E/S)** : chemins `data/portfolios/` et `data/signals/`, lecture des fichiers, sérialisations
   canoniques `dumps_portfolio` et `dumps_signals` (§3, §4), écriture atomique seulement si le contenu change, section
   `paper` du rapport de run.
6. **Contrats** : `Signal` (`model_id`, champs pouvant valoir `null`), `ExportMarker.confidence` facultatif, `PaperRun`
   dans `RunReport`, `StrategyEntry.inception`. Les schémas et les types TS sont régénérés.
7. **CLI** : `th paper` enchaîne les étapes de R1 et applique les codes de R2.
8. **Export et dashboard M1 (R17)** : l'export recopie une confiance `null` dans les marqueurs. La fiche ticker
   affiche déjà « — » grâce à `formatConfidence`, qui accepte `null`. Les fixtures et les tests s'adaptent.

**Une seule décision par séance.** `paper.advance` passe à `engine.run` un observateur qui ne garde que la séance `D`.
À ce moment, il fige :
- les poids et les positions du `DecisionContext`, déjà copiés en `MappingProxyType` par `DecisionContext` ;
- le `TargetWeights | None` renvoyé par `decide` ;
- les ordres en attente créés à `D` ;
- pour un `SignalAnnotator`, le résultat de `annotate(ctx)`, appelé une seule fois avec ce même contexte.

`decide` n'est appelé que par le moteur. `annotate` relit la même ligne du cache avec le même modèle : le `p` est donc
identique, ce qu'un test vérifie en le comparant à la `reason` de l'ordre.

**`model_switch` sans toucher au moteur.** Avant l'appel au moteur, si au moins une séance est à simuler et que
`strategy.model_id` diffère du dernier modèle utilisé (déduit des événements), on ajoute à `state.events` un événement
daté de la première séance à simuler (séance NYSE suivant `as_of`, ou `inception`). Le moteur ajoute ensuite à la fin
de la liste les dividendes, les splits et les ordres annulés de cette séance : le `model_switch` les précède donc, comme
le demande §3. En cas d'échec, l'état modifié n'est jamais écrit.

**Ordre des écritures (R1).** Tout est calculé en mémoire, puis la commande écrit dans cet ordre :
1. `data/signals/{D}.json`, puis `latest.json` ;
2. chaque portefeuille modifié ;
3. la section `paper` du rapport de `S`.

Si la commande s'arrête entre deux écritures, une relance refait la séance `D` et retrouve les mêmes signaux, que la
fusion n'écrit pas une seconde fois.

**Ordre de grandeur (R16 : 21 symboles, 17 ans, 6 stratégies dont une ML, une séance).**

| Étape | Estimation |
|---|---|
| Chargement des prix et règles F02 | ≈ 1 s |
| Cache de features (seulement si une stratégie ML est active) | ≈ 5 s mesurées en F06, budget de 30 s |
| `engine.run` d'une séance × 6, alignement des données compris | < 1 s chacun |
| Annotation ML et sérialisation | négligeable |
| **Total** | **≈ 10 s**, à comparer aux 2 min réelles et aux 60 s en CI |

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | L'exécution reste celle du moteur : les ordres décidés à `t` sont exécutés à l'ouverture de `t+1` (F04 R6, R9). Ils sont visibles dans `pending_orders` puis dans `trades` (test R4). `annotate` ne lit que `rows_on(ctx.date)`. `ml_classifier` passe déjà le harnais `truncated(t)`, et un test ajouté vérifie qu'`annotate` donne le même résultat avec un cache tronqué à `D`. L'observateur ne reçoit que le `DecisionContext`, qui est tronqué. |
| P2 | **Fort** | Il n'existe aucune boucle de simulation propre à F07 : toutes les séances passent par `engine.run`. Les signaux sont une projection de la décision du moteur, et `decide` n'est jamais appelé par F07. Test « incrémental == backtest » sur 10 exécutions pour chaque stratégie de la config. |
| P3 | Faible | Les quatre baselines sont suivies en paper trading au même titre que le modèle (F05 R3). L'affichage relève de F08 et F09. |
| P4 | **Fort** | Le `seed` de la stratégie est recopié dans le portefeuille. Les sérialisations sont canoniques et déterministes, et les itérations se font par `strategy_id` trié. L'horloge est injectée (`_now`). Deux exécutions donnent les mêmes octets (test R15). L'observateur ne change aucun résultat du moteur (test F04 A7). |
| P5 | **Fort** | Les écritures sont atomiques (`atomic_write_text`) et n'ont lieu que si le contenu change. Une ligne par élément de liste donne des diffs quotidiens d'une ou deux lignes par portefeuille. Les schémas pydantic sont la source unique (`th schemas`, `gen:types`). Le passé d'un portefeuille n'est jamais réécrit (R5). |
| P6 | Moyen | Le cache est construit une seule fois et seulement si une stratégie ML est active, et chaque stratégie ne simule en général qu'une séance. Un test de performance dans l'étape CI « Performance » (`--no-cov`) impose moins de 60 s sur 21 × 4 300 séances. |
| P7 | **Fort** | Les stratégies sont isolées : `ModelLoadError`, `EngineError`, `InvalidTargetWeights` ou un portefeuille illisible mettent la stratégie en échec, et les autres sont écrites (code 1). `MarketDataError` donne le code 1 sans écriture de données. Le rapport de run trace chaque statut. |
| P8 | **Fort** | Chaque signal ML porte sa `confidence = max(p, 1 − p)`, ses 5 contributions et le `model_id` du modèle qui l'a produit. Une baseline a une confiance `null` : aucune valeur inventée. |
| P9 | **Fort** | `mypy --strict` et `ruff`. `portfolio/signals.py` rejoint les modules purs vérifiés par `test_f04_module_is_pure`, et `portfolio/paper.py` les modules sans E/S. Le seuil de couverture de 90 % s'applique déjà à `engine.py` et `ml_classifier.py` (modifiés). `portfolio/` est ajouté au seuil de 90 % (décision 3). |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `src/tradinghelper/backtest/engine.py` | modifier | Paramètre `on_decision` et type `DecisionObserver` (F04 A7). |
| `src/tradinghelper/strategies/base.py` | modifier | `SignalAnnotation` et protocole `SignalAnnotator` (`runtime_checkable`) (F06 A1). |
| `src/tradinghelper/strategies/ml_classifier.py` | modifier | Paramètre de construction `model_id`, propriétés `model_id` et `horizon_days`, méthode `annotate` (F06 A1). |
| `src/tradinghelper/strategies/registry.py` | modifier | La fabrique de production passe `model_id=card.model_id` du champion chargé. |
| `src/tradinghelper/strategies/__init__.py` | modifier | Ré-exporte `SignalAnnotator` et `SignalAnnotation`. |
| `src/tradinghelper/portfolio/__init__.py` | créer | Ré-exports publics. |
| `src/tradinghelper/portfolio/signals.py` | créer | `DecisionSnapshot`, `signals_for`, `merge_signals`, `latest_source` (R10–R12). Module pur. |
| `src/tradinghelper/portfolio/paper.py` | créer | `StrategyRun`, `advance`, `first_session`, `last_model_used`, `held_symbols` (R3–R9, R13). Sans E/S. |
| `src/tradinghelper/config.py` | modifier | `StrategyEntry.inception: date \| None = None` (R3). |
| `src/tradinghelper/schemas.py` | modifier | `Signal` (`confidence`, `horizon_days` pouvant valoir `null` ; `model_id` facultatif) ; `SignalsFile` (tri et unicité de `(strategy_id, symbol)`) ; `ExportMarker.confidence: UnitFloat \| None` ; `PaperStrategyResult`, `PaperRun`, `RunReport.paper`. |
| `schemas/signals.schema.json`, `export_ticker.schema.json`, `run_report.schema.json` | générer | `uv run th schemas`. |
| `dashboard/src/types/*.ts` concernés | générer | `npm run gen:types`. |
| `src/tradinghelper/data/storage.py` | modifier | `portfolios_dir`, `portfolio_path`, `signals_dir`, `signals_path`, `latest_signals_path`, `read_portfolio`, `read_signals`, `dumps_portfolio`, `dumps_signals`, `write_text_if_changed`, section `paper` dans `_SECTION_ENTRY`. |
| `src/tradinghelper/cli.py` | modifier | Commande `paper` (R1, R2, R14). |
| `src/tradinghelper/export/build.py` | modifier | Marqueur : `confidence` arrondie si elle est présente, `None` sinon (R17). |
| `config/strategies.yaml` | modifier | Commentaire documentant la clé `inception` (aucune valeur : défaut `D`). |
| `tests/backtest/test_engine.py` | modifier | Observateur : appels, contenu, résultats inchangés (F04 A7). |
| `tests/strategies/test_ml_classifier.py` | modifier | `annotate` : même `p` que `decide`, explication, `model_id`, `horizon_days`, lecture limitée à `D` (F06 A1). |
| `tests/strategies/test_baselines_look_ahead.py` | modifier | `annotate` identique avec un cache tronqué à `D` (P1). |
| `tests/portfolio/__init__.py`, `test_signals.py`, `test_paper.py` | créer | R3–R13, R15. |
| `tests/paper_fixtures.py` | créer | Fixtures : marché synthétique tronquable, registre avec champions successifs (s'appuie sur `tests/model_fixtures.py` et `trained_registry`). |
| `tests/data/test_storage.py` | modifier | Sérialisations canoniques, aller-retour, `write_text_if_changed`, section `paper`. |
| `tests/test_cli_paper.py` | créer | R1, R2, R7, R11–R15 de bout en bout (`TH_DATA_DIR`, `TH_MODELS_DIR`, horloge et `git_sha` injectés). |
| `tests/test_config.py`, `tests/test_schemas.py` | modifier | `inception` ; schémas §4, §6 et §7 régénérés et à jour. |
| `tests/backtest/test_performance.py` | modifier | `test_paper_command_under_60s` (R16). |
| `tests/export/test_build.py`, `tests/export/test_dashboard.py` | modifier | Marqueur à confiance `null` (R17). |
| `tests/dashboard_fixtures.py`, `tests/fixtures/export/…`, `dashboard/tests/fixtures/m1-signals/` | modifier, générer | Signal BUY `sma_cross` à confiance `null` sur un symbole autre que AAPL (les attentes AAPL ne changent pas). |
| `dashboard/src/lib/markers.test.ts`, `dashboard/e2e/ticker.spec.ts` | modifier | Marqueur à confiance `null` : filtre et détail « confiance — » (R17). |
| `tests/test_repo_hygiene.py` | modifier | Pureté de `portfolio/signals.py`, absence d'E/S dans `portfolio/paper.py`, documentation de `th paper`. |
| `specs/adr/0005-signaux-derives-de-la-decision-du-moteur.md` | créer | ADR proposé (voir plus bas). |
| `README.md`, `CLAUDE.md`, `specs/02-architecture.md` | modifier | Commande `th paper`, modules `portfolio/`, liste des modules purs et sans E/S ; commande de couverture avec `--cov=tradinghelper.portfolio` (décision 3). |
| `.github/workflows/ci.yml` | modifier | Seuil de couverture de 90 % étendu à `tradinghelper.portfolio` (décision 3). |

## Interfaces / signatures
```python
# src/tradinghelper/backtest/engine.py   (F04 A7)
DecisionObserver = Callable[[DecisionContext, TargetWeights | None, tuple[PendingOrder, ...]], None]

def run(strategy: Strategy, market_data: MarketData, start: date | None, end: date,
        config: BacktestConfig, state: PortfolioState | None = None, *,
        calendar: NyseCalendar | None = None,
        on_decision: DecisionObserver | None = None) -> PortfolioState: ...
# Appelé après l'étape 4 de chaque séance ; `orders` = () si `decide` renvoie None.

# src/tradinghelper/strategies/base.py   (F06 A1)
@dataclass(frozen=True, slots=True)
class SignalAnnotation:
    confidence: float                                   # max(p, 1 - p)
    explanation: tuple[tuple[str, float], ...]          # 5 contributions (F06 R13)

@runtime_checkable
class SignalAnnotator(Protocol):
    @property
    def model_id(self) -> str | None: ...               # champion chargé ; None sans champion
    @property
    def horizon_days(self) -> int: ...                  # params.h
    def annotate(self, ctx: DecisionContext) -> Mapping[str, SignalAnnotation]: ...
    # candidats ayant une ligne de features à ctx.date ; lit seulement rows_on(ctx.date)

# src/tradinghelper/portfolio/signals.py   (pur)
@dataclass(frozen=True)
class DecisionSnapshot:
    strategy_id: str
    date: date
    universe: tuple[str, ...]
    tradable: frozenset[str]
    positions: Mapping[str, int]                        # après l'ouverture de D
    weights: Mapping[str, float]                        # w_s(D)
    target: TargetWeights | None
    orders: tuple[PendingOrder, ...]                    # décidés à D
    annotations: Mapping[str, SignalAnnotation] | None  # None : pas un SignalAnnotator
    model_id: str | None
    horizon_days: int | None

def signals_for(snapshot: DecisionSnapshot) -> list[Signal]: ...            # R10, triés par symbole
def merge_signals(existing: SignalsFile | None, new: Mapping[str, Sequence[Signal]],
                  day: date, generated_at: datetime) -> SignalsFile | None: ...
    # R11 : None si le contenu hors generated_at est inchangé
def latest_source(dated: Sequence[tuple[date, Path]]) -> Path | None: ...   # R12 : date la plus récente

# src/tradinghelper/portfolio/paper.py   (sans E/S)
PaperStatus = Literal["created", "advanced", "unchanged", "pending_inception", "failed"]

@dataclass(frozen=True)
class StrategyRun:
    strategy_id: str
    status: PaperStatus
    state: PortfolioState | None            # nouvel état ; None si en échec
    changed: bool                           # à écrire (R7)
    sessions: int
    snapshot: DecisionSnapshot | None       # décision à D si D a été simulée (R9)
    model_id: str | None
    error: str | None

def advance(entry: StrategyEntry, strategy: Strategy, state: PortfolioState | None,
            market: MarketData, config: BacktestConfig, *, calendar: NyseCalendar,
            signal_date: date) -> StrategyRun: ...
    # R3 (création), R4, R5, R6 (model_switch), R9 (observateur) ; les exceptions du moteur
    # deviennent status="failed" (R13)
def first_session(state: PortfolioState, calendar: NyseCalendar) -> date: ...
def last_model_used(state: PortfolioState) -> str | None: ...
def held_symbols(states: Iterable[PortfolioState]) -> set[str]: ...       # extra_symbols (R1)
def check_inception(entry: StrategyEntry, signal_date: date,
                    calendar: NyseCalendar) -> date: ...                  # StrategyConfigError → code 2

# src/tradinghelper/data/storage.py   (E/S)
def portfolios_dir(root: Path) -> Path: ...
def portfolio_path(root: Path, strategy_id: str) -> Path: ...
def signals_dir(root: Path) -> Path: ...
def signals_path(root: Path, day: date) -> Path: ...
def latest_signals_path(root: Path) -> Path: ...
def read_portfolio(path: Path) -> PortfolioState | None: ...    # None si absent ; PortfolioFileError si invalide
def read_signals(path: Path) -> SignalsFile | None: ...
def dumps_portfolio(file: PortfolioFile) -> str: ...            # §3 canonique, une ligne par élément
def dumps_signals(file: SignalsFile) -> str: ...                # §4 canonique, un signal par ligne
def write_text_if_changed(path: Path, text: str) -> bool: ...   # atomique ; False si octets identiques

# src/tradinghelper/schemas.py   (extraits)
class Signal(_Contract):
    strategy_id: str; symbol: Symbol; action: Action
    confidence: UnitFloat | None
    target_weight: UnitFloat
    horizon_days: PositiveInt | None
    model_id: ModelId | None = None                 # défaut : les fixtures M1 restent valides
    explanation: list[FeatureContribution] | None = None

class PaperStrategyResult(_Contract):
    strategy_id: str; status: PaperStatus; sessions: NonNegativeInt
    as_of: date | None; model_id: ModelId | None; error: str | None

class PaperRun(_Contract):
    started_at: UtcDatetime; finished_at: UtcDatetime; duration_s: NonNegativeFloat
    exit_code: Literal[0, 1]; signal_date: date | None    # None si MarketDataError
    signals_written: bool; strategies: list[PaperStrategyResult]

# src/tradinghelper/cli.py
@app.command()
def paper(ctx: typer.Context) -> None: ...   # codes 0 / 1 / 2 (R2)
```

**Déroulé de `th paper` (R1, R2).**
1. Calcul de `S = last_closed_session(_now())`. Lecture des portefeuilles des entrées actives, triées par `id`. Un
   fichier illisible ou hors contrat met la stratégie en échec.
2. `load_market_data(…, extra_symbols=held_symbols(...) − univers − benchmark)`. Une `MarketDataError` donne le code 1
   et une entrée de rapport avec `signal_date: null` ; aucune donnée n'est écrite.
3. `D = market.last_date`. `check_inception` est appliqué à chaque entrée sans fichier, et une erreur donne le code 2
   sans aucune écriture.
4. `BuildContext.for_data(market, models_dir())`, seulement si une entrée `ml_classifier` est active, puis
   `strategies.build`. `StrategyConfigError` donne le code 2 sans écriture ; `ModelLoadError` met la stratégie en échec.
5. `paper.advance` pour chaque stratégie.
6. `merge_signals` puis `write_text_if_changed(signals_path)`, puis `latest.json`.
7. `write_text_if_changed(portfolio_path)` pour chaque état modifié.
8. `append_run_report_entry(…, "paper", …)` si quelque chose a été écrit ou si le code n'est pas 0.
9. Résumé sur stdout, échecs sur stderr.

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `cli.paper` (déroulé ci-dessus), `held_symbols`, ordre des écritures | `test_cli_paper.py::test_first_run_creates_portfolios_and_signals`, `::test_writes_signals_before_portfolios` (interruption simulée entre les deux, puis relance identique), `::test_held_symbol_outside_universe_is_loaded` |
| R2 | Codes 0, 1 et 2 dans `cli.paper` | `test_cli_paper.py::test_config_error_exit_2_writes_nothing`, `::test_market_data_error_exit_1_writes_no_data`, `::test_one_failed_strategy_exit_1_others_written` |
| R3 | `check_inception`, `advance` (`PortfolioState.initial`), `StrategyEntry.inception` | `test_paper.py::test_create_with_inception_d_simulates_d`, `::test_future_inception_pending`, `::test_file_wins_over_config` ; `test_cli_paper.py::test_past_or_non_session_inception_exit_2` ; `test_config.py::test_strategy_inception_optional_date` |
| R4 | `advance` → `engine.run(None, D, state)` ; `D < as_of` → échec | `test_paper.py::test_order_decided_t_traded_t_plus_1`, `::test_as_of_equals_d_unchanged`, `::test_data_rolled_back_fails` |
| R5 | Reprise par le moteur ; passé jamais réécrit | `test_paper.py::test_catch_up_three_sessions_no_past_change`, `::test_reactivated_strategy_resumes` |
| R6 | `last_model_used`, insertion avant `engine.run` | `test_paper.py::test_no_champion_no_event`, `::test_first_champion_from_null`, `::test_two_promotions_one_event`, `::test_switch_dated_first_simulated_session_before_dividend`, `::test_rerun_no_duplicate`, `::test_champion_missing_fails` |
| R7 | `dumps_portfolio`, `write_text_if_changed` | `test_storage.py::test_dumps_portfolio_canonical_one_line_per_item`, `::test_portfolio_round_trip` ; `test_cli_paper.py::test_rerun_same_day_rewrites_nothing` (SHA-256 et `mtime`) |
| R8 | Seules les entrées actives sont traitées | `test_cli_paper.py::test_inactive_strategy_untouched_no_signals`, `::test_removed_strategy_file_untouched` |
| R9 | Observateur de `engine.run`, `DecisionSnapshot`, `SignalAnnotator` | `test_engine.py::test_observer_called_each_session`, `::test_observer_does_not_change_result` ; `test_paper.py::test_snapshot_only_for_d`, `::test_decide_not_called_outside_engine` (stratégie espionne) ; `test_ml_classifier.py::test_annotate_same_p_as_decide` |
| R10 | `signals_for` | `test_signals.py::test_action_from_orders` (table : BUY, SELL, HOLD, `None`, `min_rebalance`), `::test_target_weight_rules`, `::test_baseline_nulls`, `::test_ml_fields`, `::test_benchmark_and_liquidated_symbols_included` |
| R11 | `merge_signals`, `dumps_signals` | `test_signals.py::test_merge_replaces_by_strategy`, `::test_unchanged_returns_none`, `::test_sorted` ; `test_storage.py::test_dumps_signals_one_line_per_signal` |
| R12 | `latest_source`, copie octet pour octet | `test_signals.py::test_latest_never_regresses` ; `test_cli_paper.py::test_latest_equals_dated_file` |
| R13 | `advance` capture les erreurs ; isolation dans `cli.paper` (portefeuille illisible compris, décision 1) | `test_paper.py::test_engine_error_marks_failed_state_untouched` ; `test_cli_paper.py::test_model_load_error_isolated`, `::test_unreadable_portfolio_isolated` |
| R14 | `PaperRun`, section `paper`, écriture conditionnelle | `test_cli_paper.py::test_report_paper_section`, `::test_holiday_no_report` ; `test_storage.py::test_append_paper_section` ; `test_schemas.py` (schéma `run_report` à jour) |
| R15 | Déterminisme ; reprise par le moteur | `test_paper.py::test_incremental_equals_backtest[each strategy]` (10 exécutions sur des données tronquées progressivement, avec un jour férié, un trou et un dividende ; ML à champion fixe) ; `test_cli_paper.py::test_two_runs_identical_bytes` |
| R16 | Cache unique, une séance par stratégie | `tests/backtest/test_performance.py::test_paper_command_under_60s` |
| R17 | `ExportMarker.confidence` facultative, `build.py` | `test_build.py::test_marker_null_confidence` ; `test_dashboard.py::test_m1_signals_fixture_valid` ; `markers.test.ts` ; `e2e/ticker.spec.ts` (« confiance — ») |
| F04 A7 | Observateur | `test_engine.py::test_observer_*` (dont l'égalité des états avec et sans observateur, propriété hypothesis existante réutilisée) |
| F04 A8 | `_adjust_for_splits` : dernière barre `<= as_of` | `test_resume.py::test_missing_as_of_bar_*`, `::test_no_bar_up_to_as_of_raises` ; `test_paper.py::test_incremental_equals_backtest` (trou dans la fenêtre) |
| F06 A1 | `MlClassifier.annotate`, `model_id` | `test_ml_classifier.py::test_annotate_*`, `test_baselines_look_ahead.py::test_annotate_no_look_ahead` |

## Dépendances ajoutées
| Paquet | Version | Justification |
|---|---|---|
| — | — | Aucune : numpy, pydantic, typer et le moteur existant suffisent. |

## ADR proposé
**ADR 0005 — Signaux dérivés de la décision du moteur.** Les signaux sont la projection de la décision prise par
`engine.run` à la séance `D`, recueillie par un observateur, et non le résultat d'un second appel à `decide`. Les
informations propres au ML (`p`, explication, `model_id`) passent par le protocole facultatif `SignalAnnotator`.
- **Options écartées** :
  - deux commandes (`th signal`, puis `th paper`) : deux décisions, et des poids de `S−1` ;
  - étendre `TargetWeights` : `decide` peut renvoyer `None` alors qu'un signal reste dû ;
  - rejouer `decide` hors du moteur : la logique serait en double (P2).
- **Conséquences** :
  - une nouvelle stratégie ML doit implémenter `SignalAnnotator` pour publier sa confiance ;
  - l'observateur ne doit jamais modifier l'état.

## Risques & mitigations
- **Barre manquante d'un symbole détenu à `as_of` (constaté en T18).** F04 R14 exigeait une erreur, ce qui bloquait
  la reprise quotidienne. Amendement F04 A8 : la vérification des splits utilise la dernière barre `<= as_of`.
- **L'observateur modifie ou retient un état mutable du moteur.** `DecisionContext` copie `positions` et `weights` dans
  des `MappingProxyType`, et les ordres sont des dataclasses figées. Un test vérifie que l'état final est identique avec
  et sans observateur.
- **`engine.run` lève quand aucune séance n'est simulable** (`inception > D`). `advance` traite ce cas en amont
  (`pending_inception`) et n'appelle pas le moteur.
- **Le `model_switch` serait mal placé si le moteur triait les événements.** Le moteur ajoute les événements à la fin
  de la liste, sans tri. Un test vérifie que le `model_switch` précède un dividende de la même séance.
- **Rattrapage avec le champion courant** (limite acceptée, F07 R5). Le test « incrémental == backtest » fixe le
  champion, et la limite est documentée dans le README.
- **Égalité exacte entre incrémental et backtest.** Elle repose sur l'aller-retour sans perte de F04 R15 et sur la
  représentation la plus courte des flottants (`repr`) dans `dumps_portfolio`. Le test passe par le fichier écrit,
  comme dans la réalité.
- **Changement du contrat `Signal`** (`confidence` et `horizon_days` pouvant valoir `null`, `model_id`). Aucun fichier
  réel n'existe encore. Les fixtures M1 restent valides grâce au défaut de `model_id`. Le TypeScript strict signale
  tout usage non protégé de `confidence` ; seule la fiche ticker l'utilise, via `formatConfidence`, qui accepte `null`.
- **Fixture `m1-signals` modifiée.** Le signal à confiance `null` est ajouté sur un symbole autre qu'AAPL, pour garder
  `data-markers="2"` et les autres attentes e2e existantes.
- **Coût du cache sur un runner lent.** Le cache n'est construit que si une entrée ML est active, et le budget est
  vérifié en CI (< 60 s).
- **F10 n'est pas encore adapté** (étape `th paper`, commit déclenché par `paper`). C'est hors du périmètre de F07 et
  revient au plan M3 de F10. D'ici là, `th paper` n'est lancé qu'à la main ou par les tests.

## Décisions (validées le 2026-12-06)
1. **Portefeuille illisible ou hors contrat** : la stratégie est en échec (code 1, fichier inchangé) ; les autres
   stratégies sont traitées normalement (R13).
2. **`MarketDataError`** : une entrée `paper` est écrite dans le rapport de `S` avec `signal_date: null` et
   `exit_code: 1` (page Health) ; `PaperRun.signal_date` est facultatif.
3. **Couverture** : `tradinghelper.portfolio` est ajouté au seuil de 90 % de la CI (`ci.yml`, commande de CLAUDE.md).
4. **ADR 0005** rédigé en première tâche.
5. **Contrat `Signal`** : `model_id` facultatif (défaut `null`) ; `confidence` et `horizon_days` toujours présents,
   pouvant valoir `null`.
6. **Fixture `m1-signals`** étendue d'un marqueur de baseline à confiance `null` sur un symbole autre qu'AAPL.
