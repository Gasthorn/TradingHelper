# Plan — F04 Moteur de backtest & métriques

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.

## Résumé de l'approche
F04 livre une **API Python** (pas de commande `th`, décision Q9). Elle a cinq couches, chacune testable seule :

1. **`data/market.py`** (nouveau, **pur**, numpy) : `MarketData` immuable, avec un tableau numpy en lecture seule par
   colonne et par symbole. `MarketDataView` est une vue bornée par dates, sans copie. Le protocole `PriceHistory` est
   implémenté par les deux, et F03 (`build`, `direction`) s'appuie sur lui. Le module contient aussi `LookAheadError`
   et `MarketDataError`.
2. **Chargement** :
   - `storage.load_market_data` lit les fichiers via `read_json` ;
   - les règles bloquantes de F02 sont appliquées par une fonction pure `quality.check_file`, extraite de
     `validate.validate_file` sans changer son comportement ;
   - le résultat est converti en `MarketData`.
3. **`strategies/base.py`** : protocole `Strategy`, `DecisionContext`, `TargetWeights`, `InvalidTargetWeights`.
4. **`backtest/`** :
   - `costs.py` (pur) : prix d'exécution, frais, réduction des achats ;
   - `state.py` : `PortfolioState` et sous-objets immuables, conversion vers et depuis `PortfolioFile` ;
   - `engine.py` : boucle séance par séance ;
   - `metrics.py` (pur, numpy) ;
   - `walk_forward.py`.
5. **Contrat** : `PortfolioFile` dans `schemas.py`, JSON Schema `schemas/portfolio.schema.json` et type TS généré
   `dashboard/src/types/portfolio.ts`. La CI vérifie la synchronisation des deux.

**Performance (R21).** Au début de `run`, le moteur aligne une seule fois les données sur la grille des séances
simulées. Il construit trois matrices `séances × symboles` :
- `open`, avec `NaN` quand la barre manque ;
- clôture de référence (dernier `close` connu, propagé vers l'avant) ;
- dividende par action (R12, vectorisé).

La boucle Python ne fait ensuite que des lectures indexées, soit environ 2 520 × 21 opérations élémentaires. La vue
passée à `decide` se crée en O(1) : elle mémorise `until`, et l'index de fin de chaque symbole est calculé à la demande
(`searchsorted`) puis mis en cache. Le budget de 2 s est donc dominé par la stratégie.

**Reprise exacte (P2, R13).** Ces matrices dépendent seulement de `MarketData` et de la grille des séances. Elles ne
dépendent pas du point de départ, donc une séance donne le même résultat en run continu et en reprise. Tous les
montants sont arrondis au centime au moment où ils modifient le cash (`round(x, 2)`), puis stockés en `float` sans autre
arrondi. `json` relit exactement la représentation `repr` d'un `float`, donc l'égalité `from_file(to_file(s)) == s` est
exacte.

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | Plusieurs garde-fous se cumulent. (1) La vue passée à `decide` et à `fit` est bornée à `until`. Ses accesseurs par date et par index au-delà lèvent `LookAheadError`, et ses tableaux sont des tranches en lecture seule qui ne contiennent physiquement aucune barre future. (2) `DecisionContext` est une dataclass figée à 6 attributs, sans labels ni `MarketData` complet. (3) L'exécution n'a lieu qu'à l'ouverture de la séance suivante, car les ordres décidés en `t` sont mis en attente. (4) Le harnais `assert_no_look_ahead` compare les décisions sur les données complètes et sur une **copie physiquement tronquée** des données. Il détecte donc aussi un contournement par `ndarray.base`. (5) Le walk-forward borne aussi la vue d'entraînement par le bas. |
| P2 | **Fort** | `engine.run` est l'unique boucle, utilisée par `walk_forward` et plus tard par `th paper` (F07). La reprise ne passe par aucune branche dédiée : `state=None` est converti en `PortfolioState.initial(...)`, puis le même chemin s'applique. Un test d'égalité exacte entre run continu et reprise coupe à plusieurs séances, dont une avec des ordres en attente, après un aller-retour JSON. |
| P3 | Faible | Fournit `excess_vs_buy_hold` (paramètre `reference`) et les métriques par seed dont F05 fera la distribution. |
| P4 | Moyen | Le moteur n'a aucune stochasticité (aucun import de `random`, test d'hygiène). `seed` est recopié depuis la stratégie. Toute itération est triée (symboles, séances) : aucun ordre de dictionnaire ni d'ensemble non trié n'influence le résultat. |
| P5 | Moyen | `PortfolioFile` est ajouté à `schemas.py`, son JSON Schema est régénéré (`th schemas`) et ses types TS aussi. `schema_version` reste à 1 car aucun fichier §3 n'existe. F04 n'écrit aucun fichier : l'écriture atomique des portefeuilles reviendra à F07, via `atomic_write_json`. |
| P6 | Moyen | Matrices pré-alignées et vues sans copie. Test de performance en CI : 21 symboles × 2 520 séances en moins de 2 s. |
| P7 | Faible | Un fichier en violation provoque une `MarketDataError` qui les liste tous, sans données partielles. Un fichier manquant est signalé dans `missing`. `run` ne modifie jamais l'état reçu (objets figés). |
| P8 | Aucun | Pas d'UI. |
| P9 | **Fort** | `mypy --strict` ; modules purs (`market.py`, `costs.py`, `metrics.py`) protégés par des tests d'hygiène (pas d'E/S, pas de `random`). Couverture d'au moins 90 % de `backtest/` et `strategies/`, imposée en CI par `pytest-cov`. Tests de propriété avec `hypothesis`, déjà en dépendance. |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `src/tradinghelper/data/market.py` | créer | `MarketData`, `MarketDataView`, `PriceHistory`, `LookAheadError`, `MarketDataError` ; constructeur `from_prices`. Pur (numpy). |
| `src/tradinghelper/data/quality.py` | modifier | `check_file(symbol, data, *, last_session, is_session) -> RowCheck` : en-tête, `symbol_mismatch`, `check_rows`, filet `PricesFile`. Déplacé depuis `validate.py` (`_check_header`, `_errors`). |
| `src/tradinghelper/data/validate.py` | modifier | `validate_file` délègue à `quality.check_file`, sans changement de comportement : les tests F02 restent verts. |
| `src/tradinghelper/data/storage.py` | modifier | `load_market_data(root, universe, *, calendar, last_session, extra_symbols=())`. |
| `src/tradinghelper/strategies/__init__.py` | créer | Paquet (le registre `REGISTRY` arrive avec F05). |
| `src/tradinghelper/strategies/base.py` | créer | `Strategy`, `DecisionContext`, `TargetWeights`, `InvalidTargetWeights`. |
| `src/tradinghelper/backtest/__init__.py` | créer | Paquet. |
| `src/tradinghelper/backtest/costs.py` | créer | `execution_price`, `fees`, `fit_buys_to_cash` (purs). |
| `src/tradinghelper/backtest/state.py` | créer | `Position`, `Trade`, `PendingOrder`, `Event`, `PortfolioState` (+ `initial`, `to_file`, `from_file`). |
| `src/tradinghelper/backtest/engine.py` | créer | `run`, `EngineError`, alignement des matrices, `DIVIDEND_MIN_RATIO`, `SPLIT_REVISION_TOLERANCE`. |
| `src/tradinghelper/backtest/metrics.py` | créer | `Metrics` (pydantic, sans `NaN`), `compute`. Pur. |
| `src/tradinghelper/backtest/walk_forward.py` | créer | `run`, `Segment`, `WalkForwardResult`, `add_months` / `add_years` (purs). |
| `src/tradinghelper/schemas.py` | modifier | `PortfolioPosition`, `PortfolioTrade`, `PendingOrderModel`, `PortfolioEvent`, `PortfolioFile` ; entrée `"portfolio"` dans `SCHEMA_MODELS`. |
| `schemas/portfolio.schema.json` | générer | `uv run th schemas`. |
| `dashboard/src/types/portfolio.ts` | générer | `npm run gen:types` (vérifié par la CI). |
| `src/tradinghelper/config.py` | modifier | `BacktestConfig.min_rebalance` (défaut 0.02, `0 <= x < 1`), `risk_free_rate` (défaut 0.0, fini). |
| `config/backtest.yaml` | modifier | Clés `min_rebalance: 0.02`, `risk_free_rate: 0.0` commentées. |
| `pyproject.toml`, `uv.lock` | modifier | `pytest-cov` (dev). |
| `.github/workflows/ci.yml` | modifier | Étape Tests : `uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90`. |
| `tests/support/__init__.py`, `tests/support/look_ahead.py` | créer | `SpyStrategy`, `LeakyStrategy`, `assert_no_look_ahead(factory, market_data, dates)`. Réutilisé par F05/F06. |
| `tests/market_fixtures.py` | créer | Constructeurs de `MarketData` synthétiques (prix constants, trous, dividende, split) basés sur `tests/synthetic.py`. |
| `tests/data/test_market.py` | créer | R1, R4 (vue). |
| `tests/data/test_storage.py`, `tests/data/test_quality.py` | modifier | R2, `check_file`. |
| `tests/strategies/test_base.py` | créer | R3, R4, R5. |
| `tests/backtest/test_costs.py`, `test_state.py`, `test_engine.py`, `test_engine_properties.py`, `test_resume.py`, `test_metrics.py`, `test_walk_forward.py`, `test_performance.py`, `test_look_ahead.py` | créer | Voir traçabilité. |
| `tests/test_config.py`, `tests/test_schemas.py`, `tests/test_repo_hygiene.py` | modifier | Nouvelles clés, `PortfolioFile`, pureté des modules, commande de couverture en CI. |
| `specs/adr/0002-actions-sur-titres-moteur.md` | créer | ADR proposé (voir plus bas). |
| `CLAUDE.md`, `README.md`, `specs/02-architecture.md` | modifier | Modules purs (`data/market.py`, `backtest/costs.py`, `backtest/metrics.py`), harnais anti-look-ahead, `pytest-cov`. |

## Interfaces / signatures
```python
# src/tradinghelper/data/market.py   (pur)
Column = Literal["open", "high", "low", "close", "adj_close", "volume"]

class LookAheadError(Exception): ...
class MarketDataError(Exception):
    problems: tuple[ValidateViolation, ...]          # fichier + règle (+ date)

class PriceHistory(Protocol):                         # utilisé par F03 (build, direction) et les stratégies
    @property
    def benchmark(self) -> str: ...
    @property
    def universe(self) -> tuple[str, ...]: ...        # triés, benchmark exclu
    @property
    def symbols(self) -> tuple[str, ...]: ...         # univers ∪ benchmark ∪ extra, triés
    @property
    def last_date(self) -> date | None: ...
    def dates(self, symbol: str) -> npt.NDArray[np.datetime64]: ...           # lecture seule
    def column(self, symbol: str, name: Column) -> npt.NDArray[np.float64]: ...  # lecture seule
    def bar(self, symbol: str, day: date) -> Bar | None: ...                  # None : pas de barre ce jour
    def bar_at(self, symbol: str, index: int) -> Bar: ...

@dataclass(frozen=True)
class MarketData:                                     # implémente PriceHistory
    @classmethod
    def from_prices(cls, prices: Mapping[str, Sequence[Bar]], *, benchmark: str,
                    universe: Sequence[str], missing: Sequence[str] = ()) -> MarketData: ...
    missing: tuple[str, ...]
    tradable: frozenset[str]                          # univers ∪ benchmark (définitions)
    def view(self, until: date, since: date | None = None) -> MarketDataView: ...
    def truncated(self, until: date) -> MarketData: ...   # copie physique (harnais P1)

@dataclass(frozen=True)
class MarketDataView:                                 # implémente PriceHistory ; bornes [since, until]
    until: date
    since: date | None
    # bar(d) avec d > until, bar_at(i) avec i >= len → LookAheadError ; i < 0 compte depuis la fin
    # de la vue (bar_at(-1) = dernière barre <= until), i < -len → IndexError (T5)
    # bar(d) avec d < since → LookAheadError (fenêtre d'entraînement du walk-forward)
```

```python
# src/tradinghelper/data/quality.py — extrait de validate.py, sans changement de comportement
def check_file(symbol: str, data: JsonValue, *, last_session: date,
               is_session: Callable[[date], bool]) -> RowCheck: ...

# src/tradinghelper/data/storage.py
def load_market_data(root: Path, universe: UniverseConfig, *, calendar: NyseCalendar,
                     last_session: date, extra_symbols: Sequence[str] = ()) -> MarketData: ...
    # last_session : S (règle after_last_session) ; fournie par l'appelant (horloge injectée, F07)
```

```python
# src/tradinghelper/strategies/base.py
class InvalidTargetWeights(ValueError): ...

@dataclass(frozen=True)
class TargetWeights:
    weights: Mapping[str, float]                      # copiés dans un MappingProxyType
    reasons: Mapping[str, str] = field(default_factory=dict)

@dataclass(frozen=True, slots=True)
class DecisionContext:                                # exactement ces 6 attributs (R4)
    date: date
    data: MarketDataView
    cash: float
    positions: Mapping[str, int]
    weights: Mapping[str, float]
    equity: float

class Strategy(Protocol):
    id: str
    seed: int | None
    def fit(self, history: MarketDataView, until: date) -> None: ...
    def decide(self, ctx: DecisionContext) -> TargetWeights | None: ...

def validate_weights(target: TargetWeights, tradable: frozenset[str]) -> None: ...   # R5
```

```python
# src/tradinghelper/backtest/costs.py   (pur)
def execution_price(open_: float, side: Side, slippage_bps: float) -> float: ...       # round(…, 4)
def fees(qty: int, price: float, config: BacktestConfig) -> float: ...                  # round(…, 2)
def fit_buys_to_cash(buys: Sequence[tuple[str, int, float]], cash: float,
                     config: BacktestConfig) -> list[tuple[str, int]]: ...
    # prorata (floor) puis −1 par ordre alphabétique jusqu'à cash >= 0 ; quantités 0 retirées
```

```python
# src/tradinghelper/backtest/state.py
Side = Literal["BUY", "SELL"]
EventType = Literal["dividend", "split", "order_cancelled", "model_switch"]

@dataclass(frozen=True)
class Position:      symbol: str; qty: int; avg_cost: float; last_close: float
@dataclass(frozen=True)
class Trade:         date: date; symbol: str; side: Side; qty: int; price: float; fees: float
                     reason: str; realized_pnl: float | None
@dataclass(frozen=True)
class PendingOrder:  decided_on: date; symbol: str; side: Side; qty: int; reason: str
@dataclass(frozen=True)
class Event:         date: date; type: EventType; symbol: str | None; value: float | None
                     from_model_id: str | None = None; to_model_id: str | None = None

@dataclass(frozen=True)
class PortfolioState:
    strategy_id: str
    inception: date
    initial_capital: float
    seed: int | None
    as_of: date | None
    cash: float
    positions: tuple[Position, ...]                   # triées par symbole
    equity_curve: tuple[tuple[date, float, float], ...]   # (date, equity, cash) — décision 1
    trades: tuple[Trade, ...]
    pending_orders: tuple[PendingOrder, ...]
    events: tuple[Event, ...]
    @classmethod
    def initial(cls, strategy_id: str, inception: date, initial_capital: float,
                seed: int | None) -> PortfolioState: ...
    def to_file(self) -> PortfolioFile: ...
    @classmethod
    def from_file(cls, file: PortfolioFile) -> PortfolioState: ...
```

```python
# src/tradinghelper/backtest/engine.py
DIVIDEND_MIN_RATIO: Final = 5e-4
SPLIT_REVISION_TOLERANCE: Final = 0.01

class EngineError(ValueError): ...

def run(strategy: Strategy, market_data: MarketData, start: date | None, end: date,
        config: BacktestConfig, state: PortfolioState | None = None, *,
        calendar: NyseCalendar | None = None) -> PortfolioState: ...
    # nouveau portefeuille F07 né à une date configurée : state=PortfolioState.initial(...), start=None
```

```python
# src/tradinghelper/backtest/metrics.py   (pur)
class Metrics(BaseModel):            # frozen ; champs float | None, finis (allow_inf_nan=False)
    total_return: float | None; cagr: float | None; volatility: float | None
    sharpe: float | None; sortino: float | None; max_drawdown: float | None
    max_drawdown_duration: int | None; calmar: float | None; hit_rate: float | None
    turnover: float | None; exposure: float | None; beta: float | None; alpha: float | None
    excess_vs_buy_hold: float | None

def compute(equity_curve: Sequence[tuple[date, float, float]], trades: Sequence[Trade],
            benchmark: Mapping[date, float], reference: Sequence[tuple[date, float, float]] | None = None,
            rf: float = 0.0) -> Metrics: ...
```

```python
# src/tradinghelper/backtest/walk_forward.py
@dataclass(frozen=True)
class Segment: train_start: date; train_end: date; test_start: date; test_end: date
@dataclass(frozen=True)
class WalkForwardResult: state: PortfolioState; segments: tuple[Segment, ...]

def add_months(day: date, months: int) -> date: ...   # 31/01 + 1 → 28 ou 29/02 (pur)
def run(strategy_factory: Callable[[], Strategy], market_data: MarketData, start: date, end: date,
        config: BacktestConfig, train_years: int, test_months: int, step_months: int, *,
        calendar: NyseCalendar | None = None) -> WalkForwardResult: ...
```

### Boucle de `engine.run`
1. **Préparation.**
   - Contrôle des arguments (R6, R13).
   - Avec `state` : ajustements de R14 (splits, révisions), puis séances = séances NYSE `> as_of` et `<= min(end,
     last_date)`. `end == as_of` renvoie `state` tel quel.
   - Sans `state` : `PortfolioState.initial(strategy.id, première séance >= start, config.initial_capital,
     strategy.seed)`.
   - Alignement des matrices sur `[première ligne utile, dernière séance]`. La clôture de référence de la première
     séance doit voir les barres antérieures, donc le propagé vers l'avant part de l'historique complet.
2. **Pour chaque séance `t`** :
   1. dividendes (positions courantes = positions à la clôture précédente) ;
   2. exécution des `pending_orders` : annulation si `open` vaut `NaN`, ventes, puis `fit_buys_to_cash` sur les achats ;
   3. valorisation `E_t`, ajout de `(t, E_t, cash)` ;
   4. `ctx` puis `decide` → `validate_weights` → ordres (R8) → `pending_orders`.
3. **Fin** : nouvel état (`as_of` = dernière séance simulée, `last_close` mis à jour).

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `MarketData`, `view`, `PriceHistory` | `tests/data/test_market.py::test_columns_read_only`, `::test_view_shares_memory` (`np.shares_memory`), `::test_view_bounds_inclusive[until\|since]`, `::test_last_date_and_universe_sorted`, `::test_truncated_is_physical_copy` |
| R2 | `load_market_data`, `quality.check_file` | `tests/data/test_storage.py::test_load_market_data_ok`, `::test_blocking_violation_raises_listing_all`, `::test_missing_universe_file_listed`, `::test_missing_benchmark_raises`, `::test_extra_symbols_loaded` ; `tests/data/test_quality.py::test_check_file_matches_validate_file` ; tests F02 existants inchangés |
| R3 | `Strategy`, vue passée à `fit` | `tests/backtest/test_look_ahead.py::test_fit_spy_never_sees_beyond_until`, `tests/backtest/test_walk_forward.py::test_fit_view_bounded_both_sides` |
| R4 | `DecisionContext`, `MarketDataView` | `tests/strategies/test_base.py::test_context_has_exactly_six_attributes`, `::test_context_exposes_no_labels_nor_full_data` (F03 R7) ; `tests/backtest/test_look_ahead.py::test_spy_strategy_raises[by_date\|by_index]`, `::test_harness_passes_on_honest_strategy`, `::test_harness_fails_on_leaky_strategy` (fuite par `ndarray.base`) |
| R5 | `TargetWeights`, `validate_weights` | `tests/strategies/test_base.py::test_invalid_weights[negative\|nan\|inf\|sum_gt_1\|unknown_symbol]`, `::test_weights_immutable` ; `tests/backtest/test_engine.py::test_none_keeps_positions_despite_drift` |
| R6 | Boucle, ordre des étapes | `test_engine.py::test_order_decided_t_executed_open_t_plus_1`, `::test_first_session_equity_is_capital`, `::test_last_decision_left_pending`, `::test_start_after_end_raises`, `::test_no_session_raises`, `::test_holidays_not_simulated`, `::test_end_clipped_to_last_date` |
| R7 | Matrice de clôture de référence | `test_engine.py::test_missing_bar_valued_at_last_close` ; `tests/backtest/test_engine_properties.py::test_invariants_hold_every_session` (hypothesis : poids, trous, prix aléatoires) |
| R8 | Calcul des ordres | `test_engine.py::test_target_qty_floor_on_close_t`, `::test_min_rebalance_skips_small_change`, `::test_min_rebalance_never_blocks_entry_or_exit`, `::test_symbol_without_reference_close_ignored`, `::test_held_non_tradable_liquidated`, `::test_held_absent_from_market_data_raises`, `::test_reason_default_rebalance` |
| R9 | `costs.py`, exécution | `tests/backtest/test_costs.py::test_execution_price_slippage[buy\|sell]`, `::test_fees_rounding`, `::test_fit_buys_prorata_then_alphabetical`, `::test_zero_qty_dropped` ; `test_engine.py::test_sells_before_buys`, `::test_order_cancelled_without_open`, `::test_buy_and_hold_no_dividend_exact` (critère Buy & Hold, 1e-9) |
| R10 | `avg_cost`, `realized_pnl` | `test_engine.py::test_avg_cost_and_realized_pnl_sequence` |
| R11 | Invariants | `test_engine_properties.py::test_invariants_hold_every_session` (`cash >= 0`, `qty` entier `>= 0`) |
| R12 | Matrice des dividendes | `test_engine.py::test_dividend_credited_on_ex_date`, `::test_rounding_noise_is_not_dividend`, `::test_dividend_uses_previous_symbol_row_across_gap` |
| R13 | Reprise | `tests/backtest/test_resume.py::test_resume_equals_single_run[cut_points]` (aller-retour JSON, coupure avec ordres en attente), `::test_end_equals_as_of_returns_same`, `::test_end_before_as_of_raises`, `::test_start_with_state_raises`, `::test_input_state_not_mutated`, `::test_initial_state_starts_at_inception` |
| R14 | Ajustements à la reprise | `test_resume.py::test_split_4_for_1`, `::test_reverse_split_cash_in_lieu`, `::test_small_revision_is_not_split`, `::test_missing_as_of_bar_raises`, `::test_pending_orders_scaled_by_split` |
| R15 | `PortfolioState` ↔ `PortfolioFile` | `tests/backtest/test_state.py::test_roundtrip_exact` (hypothesis), `::test_file_validates_json_schema` (`jsonschema`) ; `tests/test_schemas.py::test_generated_schemas_match_committed` (existant), `::test_portfolio_model_registered` ; CI `gen:types` |
| R16 | Pas d'aléa, tri | `test_engine.py::test_two_runs_equal`, `::test_seed_copied_from_strategy` ; `tests/test_repo_hygiene.py::test_backtest_never_imports_random` |
| R17 | `BacktestConfig` | `tests/test_config.py::test_backtest_new_keys_defaults`, `::test_min_rebalance_bounds[1.0\|-0.1]`, `::test_risk_free_rate_finite` |
| R18 | `metrics.compute` | `tests/backtest/test_metrics.py::test_reference_fixture[<métrique>]` (valeurs calculées à la main en `fractions`, 1e-9), `::test_drawdown_duration_until_recovery_or_end`, `::test_beta_alpha_on_common_dates` |
| R19 | `None` si indéfini | `test_metrics.py::test_degenerate[single_point\|flat\|no_sell\|no_drawdown\|no_reference\|flat_benchmark]`, `::test_never_nan` (hypothesis) |
| R20 | `walk_forward.run` | `test_walk_forward.py::test_segments_contiguous_cover_period`, `::test_step_ne_test_raises`, `::test_equals_manual_chained_runs`, `::test_last_segment_truncated`, `::test_add_months_end_of_month` |
| R21 | Matrices pré-alignées, vues O(1) | `tests/backtest/test_performance.py::test_run_21_symbols_2520_sessions_under_2s` |
| R22 | `pytest-cov` en CI | `tests/test_repo_hygiene.py::test_ci_python_job_runs_quality_gates` (commande `--cov-fail-under=90`) |

## Dépendances ajoutées
| Paquet | Version | Justification |
|---|---|---|
| `pytest-cov` (groupe `dev`) | `>=7` (dernière compatible pytest 9, fixée par `uv lock`) | R22 et P9 : seuil de couverture de 90 % appliqué en CI. Aucune alternative sans dépendance : `coverage` serait de toute façon requis, et `pytest-cov` (qui l'apporte) s'intègre à `addopts` et à `--disable-socket`. Hors runtime. |

`numpy` est déjà en dépendance directe (F08). `hypothesis` et `jsonschema` sont déjà dans `dev`. Il n'y a pas de pandas
dans le moteur : `pandas_market_calendars` reste confiné à `calendar.py`.

## Risques & mitigations
- **Fuite par `ndarray.base` ou `__dict__`** : une stratégie malveillante ou maladroite pourrait atteindre le tableau
  complet. Mitigation : le harnais compare contre `MarketData.truncated(t)`, une copie physique ; `LeakyStrategy`
  prouve qu'il détecte ce cas. Copier à chaque séance coûterait O(n²) et casserait R21.
- **Divergence entre `validate_file` (F02) et `load_market_data`** : mitigation par une seule fonction `check_file`,
  utilisée par les deux, et un test croisé.
- **Égalité exacte en reprise** : les sources d'écart sont un `float` recalculé différemment (somme dans un autre
  ordre) et une matrice alignée qui dépend de `start`. Mitigation : la séance `t` est calculée par une même fonction à
  partir de l'état et des lignes `t` des matrices, et le test de reprise teste beaucoup de points de coupure.
- **Bruit d'arrondi de `adj_close`** : des cours ajustés d'environ 0,1 $ (anciens splits) donnent un bruit relatif de
  l'ordre de 1e-3, au-dessus de `DIVIDEND_MIN_RATIO`. Un faux dividende minime serait alors crédité. Mitigation : test
  sur données synthétiques à cours faible. Le montant crédité est arrondi au centime, donc il vaut souvent 0, et un
  montant nul n'est ni crédité ni journalisé (décision 3).
- **Flakiness du test de performance** (runners partagés, Windows en local) : seuil de 2 s avec une marge (mesure
  visée < 1 s). Le test mesure `run` seul, sans le chargement des données.
- **Taille des fichiers de portefeuille** : `equity_curve` grandit de 252 lignes par an. Négligeable pour le paper
  trading ; les backtests ne sont pas écrits (Q9).
- **Calendrier** : `NyseCalendar` couvre 1990–2040 ; une date hors plage lève une `EngineError` explicite.

## ADR
**Proposé : `specs/adr/0002-actions-sur-titres-moteur.md`**. Le moteur simule en prix ajustés des splits seulement,
verse les dividendes en cash à partir de `adj_close / close`, et détecte les splits à la reprise par `last_close`.
Cette décision engage durablement le format des portefeuilles et toutes les stratégies. Elle mérite donc une trace
d'architecture au-delà de la section Décisions de la spec : options écartées (prix entièrement ajustés, table de
dividendes et splits ingérée depuis yfinance) et conséquences (limites de la détection par seuil de 1 %). Elle sera
écrite comme première tâche (décision 5).

## Décisions (validées le 2026-12-03)
1. **Exposition** : `equity_curve` = `[date, equity, cash]` ; spec (R6, R15, R18, amendement A1) et contrat §3 mis à jour.
2. **Harnais anti-look-ahead** : comparaison contre `market_data.truncated(t)`, copie physique (amendement A2).
3. **Dividende arrondi à 0,00 $** : ni crédit ni événement (R12, amendement A3).
4. **Paramètres** : `load_market_data(…, calendar, last_session, …)` ; `calendar` optionnel pour `run` et
   `walk_forward.run` (amendement A4).
5. **ADR 0002** écrit en première tâche.
6. **Couverture** : ≥ 90 % sur `backtest/` et `strategies/` (R22, amendement A5).
7. **« Cible » de R8 = quantité cible** (validée pendant T14) : l'exception à `min_rebalance` s'applique à une entrée
   (position 0, quantité cible > 0) ou à une sortie complète (quantité cible `floor(w × E / c)` égale à 0, position > 0).
   Un poids cible positif inférieur au prix d'une action vaut donc sortie complète.
8. **Vente dont les frais dépassent le produit** (validée pendant T15) : elle rendrait le cash négatif (R11). Elle est
   annulée et journalisée en `order_cancelled`, comme un ordre sans barre à l'ouverture (R9) ; la position est conservée.
9. **Ratio de split rapproché de `p/q`** (amendement A6, validé pendant T19) : `fractions.Fraction(r)
   .limit_denominator(100)` si l'écart relatif est `< 1e-4` ; quantités et reliquats en entiers. Événement `split` daté
   de la première séance reprise ; ordre en attente ramené à 0 supprimé.
10. **Écart-type nul (R19)** (validée pendant T21) : il rend `sharpe` (et `sortino` sans rendement sous `rf`) indéfinis,
    pas `volatility` : une courbe plate a une volatilité de 0.
11. **« Première date des données » du walk-forward (R20)** (validée pendant T25) : plus ancienne barre chargée, tous
    symboles confondus (benchmark compris).

## Questions pour l'humain
Aucune.
