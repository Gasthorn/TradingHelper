"""F07 T14 et suivantes : avancée d'un portefeuille fictif (`portfolio.paper`)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from market_fixtures import BASELINE_DAYS, BASELINE_EX_DATE, baseline_market
from model_fixtures import StoredModel, card_data, write_registry
from paper_fixtures import (
    CALENDAR,
    CONFIG,
    EX_DATE,
    GAP,
    HOLIDAY,
    INCREMENTAL_DAYS,
    INCREMENTAL_WINDOW,
    PAPER_DAYS,
    PAPER_MARKET,
    entry,
    incremental_market,
    market_until,
)
from tradinghelper.backtest import engine
from tradinghelper.backtest.state import PortfolioState, Position
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.market import MarketData, MarketDataView
from tradinghelper.data.storage import dumps_portfolio, read_portfolio, write_text_if_changed
from tradinghelper.portfolio.paper import (
    StrategyRun,
    advance,
    check_inception,
    first_session,
    held_symbols,
    last_model_used,
)
from tradinghelper.portfolio.signals import signals_for
from tradinghelper.strategies import StrategyConfigError, build
from tradinghelper.strategies.base import (
    DecisionContext,
    SignalAnnotation,
    Strategy,
    TargetWeights,
)
from tradinghelper.strategies.registry import BuildContext

D = PAPER_DAYS[10]


@dataclass
class Spy:
    """Stratégie espionne : enregistre les séances où `fit` et `decide` sont appelés."""

    inner: Strategy
    decided: list[date] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.inner.id

    @property
    def seed(self) -> int | None:
        return self.inner.seed

    def fit(self, history: MarketDataView, until: date) -> None:
        self.inner.fit(history, until)

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        self.decided.append(ctx.date)
        return self.inner.decide(ctx)


def _advance(
    item: StrategyEntry,
    state: PortfolioState | None,
    day: date,
    config: BacktestConfig = CONFIG,
    strategy: Strategy | None = None,
) -> StrategyRun:
    return advance(
        item, strategy or build(item), state, market_until(day), config, calendar=CALENDAR,
        signal_date=day,
    )  # fmt: skip


def _saturday_after(day: date) -> date:
    return day + timedelta(days=(5 - day.weekday()) % 7 or 7)


# --- T14 : création et `inception` (R3) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "inception", "expected"),
    [
        ("absente", None, D),
        ("egale_d", D, D),
        ("future_seance", PAPER_DAYS[12], PAPER_DAYS[12]),
        ("passee", PAPER_DAYS[9], None),
        ("samedi", _saturday_after(D), None),
    ],
)
def test_check_inception(case: str, inception: date | None, expected: date | None) -> None:
    item = entry(inception=inception)

    if expected is None:
        with pytest.raises(StrategyConfigError, match=r"^buy_hold : inception : "):
            check_inception(item, D, CALENDAR)
    else:
        assert check_inception(item, D, CALENDAR) == expected


def test_create_with_inception_d_simulates_d() -> None:
    """Sans fichier, `inception = D` : séance `D` simulée dans l'exécution, valorisée au capital
    initial de la config, première décision à la clôture de `D`."""
    item = entry("random_trader", id="random_s42", params={"seed": 42, "p_trade": 1.0})

    run = _advance(item, None, D)

    assert run.status == "created"
    assert (run.changed, run.sessions, run.error) == (True, 1, None)
    state = run.state
    assert state is not None
    assert (state.strategy_id, state.inception, state.as_of) == ("random_s42", D, D)
    assert state.initial_capital == CONFIG.initial_capital
    assert state.seed == 42
    assert state.equity_curve == ((D, 10_000.0, 10_000.0),)
    assert state.trades == ()
    assert state.pending_orders
    assert all(order.decided_on == D for order in state.pending_orders)


def test_future_inception_pending() -> None:
    """`inception > D` : fichier créé avec `as_of: null`, moteur non appelé, aucun instantané."""
    item = entry(inception=PAPER_DAYS[12])
    spy = Spy(build(item))

    run = _advance(item, None, D, strategy=spy)

    assert run.status == "pending_inception"
    assert (run.changed, run.sessions, run.snapshot, run.error) == (True, 0, None, None)
    assert run.state == PortfolioState.initial("buy_hold", PAPER_DAYS[12], 10_000.0, None)
    assert spy.decided == []

    again = _advance(item, run.state, D, strategy=spy)  # relance avant `inception`
    assert (again.status, again.changed, again.state) == ("pending_inception", False, run.state)
    assert spy.decided == []


def test_pending_inception_starts_at_inception() -> None:
    """Portefeuille en attente : la séance `inception` atteinte, il démarre à `inception`."""
    item = entry(inception=PAPER_DAYS[12])
    pending = _advance(item, None, D).state

    run = _advance(item, pending, PAPER_DAYS[13])

    assert run.status == "advanced"
    assert run.sessions == 2
    assert run.state is not None
    assert [point[0] for point in run.state.equity_curve] == PAPER_DAYS[12:14]


def test_file_wins_over_config() -> None:
    """Fichier existant : `inception` et `initial_capital` de la config sont ignorés (et une
    `inception` devenue passée n'est plus validée)."""
    created = _advance(entry(), None, D).state
    assert created is not None
    changed = entry(inception=PAPER_DAYS[2])
    richer = CONFIG.model_copy(update={"initial_capital": 50_000.0})

    run = _advance(changed, created, PAPER_DAYS[11], richer)

    assert run.status == "advanced"
    assert run.state is not None
    assert (run.state.inception, run.state.initial_capital) == (D, 10_000.0)
    assert run.state.equity_curve[0] == created.equity_curve[0]


# --- T15 : reprise et décision capturée à `D` (R4, R9) -------------------------------------------

ANNOTATION = SignalAnnotation(confidence=0.7, explanation=(("rsi_14", 0.1),))


@dataclass
class AnnotatingSpy(Spy):
    """Espion `SignalAnnotator` : enregistre les séances où `annotate` est appelé."""

    annotated: list[date] = field(default_factory=list)

    @property
    def model_id(self) -> str | None:
        return "lgbm_dir5_20261122_ab12cd"

    @property
    def horizon_days(self) -> int:
        return 5

    def annotate(self, ctx: DecisionContext) -> Mapping[str, SignalAnnotation]:
        self.annotated.append(ctx.date)
        return {"AAA": ANNOTATION}


def test_first_session() -> None:
    pending = PortfolioState.initial("buy_hold", PAPER_DAYS[12], 10_000.0, None)
    started = _advance(entry(), None, D).state
    assert started is not None

    assert first_session(pending, CALENDAR) == PAPER_DAYS[12]
    assert first_session(started, CALENDAR) == PAPER_DAYS[11]


def test_order_decided_t_traded_t_plus_1() -> None:
    """Ordres décidés à la clôture de `t` (`pending_orders`, `as_of = t`), exécutés à l'ouverture
    de `t+1` au prix `round(open * (1 + s), 4)` (achat) (P1, F04 R9)."""
    t, t1 = D, PAPER_DAYS[11]
    first = _advance(entry(), None, t).state
    assert first is not None
    assert first.as_of == t
    assert {o.side for o in first.pending_orders} == {"BUY"}

    run = _advance(entry(), first, t1)

    assert run.state is not None
    trades = run.state.trades
    assert [(tr.date, tr.symbol, tr.side) for tr in trades] == [
        (t1, o.symbol, o.side) for o in first.pending_orders
    ]
    slippage = CONFIG.slippage_bps / 10_000
    for trade in trades:
        bar = PAPER_MARKET.bar(trade.symbol, t1)
        assert bar is not None
        assert trade.price == round(bar[1] * (1 + slippage), 4)


def test_as_of_equals_d_unchanged() -> None:
    state = _advance(entry(), None, D).state
    spy = Spy(build(entry()))

    run = _advance(entry(), state, D, strategy=spy)

    assert run.status == "unchanged"
    assert (run.changed, run.sessions, run.snapshot, run.error) == (False, 0, None, None)
    assert run.state is state
    assert spy.decided == []


def test_data_rolled_back_fails() -> None:
    """`D < as_of` (données revenues en arrière) : échec, état non renvoyé (R4, R13)."""
    state = _advance(entry(), None, PAPER_DAYS[12]).state

    run = _advance(entry(), state, D)

    assert run.status == "failed"
    assert (run.state, run.changed, run.sessions, run.snapshot) == (None, False, 0, None)
    assert run.error is not None
    assert D.isoformat() in run.error
    assert PAPER_DAYS[12].isoformat() in run.error


def test_snapshot_only_for_d() -> None:
    """Rattrapage de 3 séances : un seul instantané, celui de `D`, avec la décision du moteur."""
    state = _advance(entry(), None, D).state
    assert state is not None
    signal_date = PAPER_DAYS[13]

    run = _advance(entry(), state, signal_date)

    assert run.sessions == 3
    snapshot = run.snapshot
    assert snapshot is not None
    assert (snapshot.strategy_id, snapshot.date) == ("buy_hold", signal_date)
    assert snapshot.universe == PAPER_MARKET.universe
    assert snapshot.tradable == market_until(signal_date).tradable
    assert run.state is not None
    assert snapshot.orders == run.state.pending_orders
    held = {p.symbol: p.qty for p in run.state.positions}
    assert dict(snapshot.positions) == held  # positions de D (aucun trade à la clôture)
    assert (snapshot.annotations, snapshot.model_id, snapshot.horizon_days) == (None, None, None)


def test_decide_not_called_outside_engine() -> None:
    """`decide` une fois par séance simulée (par le moteur seulement) ; `annotate` une seule
    fois, à `D`, avec le contexte de la décision."""
    state = _advance(entry(), None, D).state
    spy = AnnotatingSpy(build(entry()))
    signal_date = PAPER_DAYS[13]

    run = _advance(entry(), state, signal_date, strategy=spy)

    assert spy.decided == PAPER_DAYS[11:14]
    assert spy.annotated == [signal_date]
    assert run.snapshot is not None
    assert run.snapshot.annotations == {"AAA": ANNOTATION}
    assert (run.snapshot.model_id, run.snapshot.horizon_days) == ("lgbm_dir5_20261122_ab12cd", 5)
    assert run.model_id == "lgbm_dir5_20261122_ab12cd"


def test_created_at_d_has_snapshot() -> None:
    run = _advance(entry(), None, D)

    assert run.snapshot is not None
    assert run.snapshot.date == D
    assert run.snapshot.target is not None


# --- T16 : événement `model_switch` (R6) ---------------------------------------------------------

MODEL_A = "lgbm_dir5_20261115_9f8e7d"
MODEL_B = "lgbm_dir5_20261122_ab12cd"
MODEL_C = "lgbm_dir5_20261129_cd34ef"
ML = entry(id="ml")


@dataclass
class FakeMl:
    """Stratégie ML de test dont on fixe le champion courant (`current`) : sans champion,
    `decide` renvoie `None` (F06 R12) ; sinon décisions de `buy_hold`."""

    current: str | None
    id: str = "ml"
    seed: int | None = None
    inner: Strategy = field(default_factory=lambda: build(entry()))

    @property
    def model_id(self) -> str | None:
        return self.current

    @property
    def horizon_days(self) -> int:
        return 5

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return None if self.current is None else self.inner.decide(ctx)

    def annotate(self, ctx: DecisionContext) -> Mapping[str, SignalAnnotation]:
        return {}


def _switches(state: PortfolioState | None) -> list[tuple[date, str | None, str | None]]:
    assert state is not None
    return [
        (e.date, e.from_model_id, e.to_model_id) for e in state.events if e.type == "model_switch"
    ]


def _ml(state: PortfolioState | None, day: date, current: str | None, **kw: Any) -> StrategyRun:
    return _advance(ML, state, day, strategy=FakeMl(current), **kw)


def test_no_champion_no_event() -> None:
    """Sans champion : aucune décision (HOLD partout), tout en cash, aucun événement."""
    created = _ml(None, D, None)
    run = _ml(created.state, PAPER_DAYS[12], None)

    assert run.status == "advanced"
    assert run.state is not None
    assert (run.state.events, run.state.positions, run.state.trades) == ((), (), ())
    assert run.state.cash == CONFIG.initial_capital
    assert run.snapshot is not None
    assert {s.action for s in signals_for(run.snapshot)} == {"HOLD"}
    assert run.model_id is None


def test_first_champion_from_null() -> None:
    created = _ml(None, D, MODEL_A)

    assert _switches(created.state) == [(D, None, MODEL_A)]
    assert created.model_id == MODEL_A

    started_later = _ml(_ml(None, D, None).state, PAPER_DAYS[12], MODEL_A)
    assert _switches(started_later.state) == [(PAPER_DAYS[11], None, MODEL_A)]


def test_two_promotions_one_event() -> None:
    """Dernier modèle utilisé `A`, champion courant `C` (après `B`, qui n'a décidé d'aucune
    séance) : un seul événement `A → C`, daté de la première séance simulée."""
    state = _ml(None, D, MODEL_A).state

    run = _ml(state, PAPER_DAYS[13], MODEL_C)

    assert _switches(run.state) == [(D, None, MODEL_A), (PAPER_DAYS[11], MODEL_A, MODEL_C)]
    assert MODEL_B not in str(run.state)
    same = _ml(run.state, PAPER_DAYS[14], MODEL_C)
    assert _switches(same.state) == _switches(run.state)  # même champion : aucun événement


def test_switch_dated_first_simulated_session_before_dividend() -> None:
    """Rattrapage : `model_switch` daté de la première séance simulée, placé avant le dividende
    versé ce jour-là (contrat §3)."""
    market = baseline_market()
    days = list(BASELINE_DAYS)
    ex = days.index(BASELINE_EX_DATE)

    def go(state: PortfolioState | None, day: date, current: str) -> StrategyRun:
        return advance(
            ML, FakeMl(current), state, market.truncated(day), CONFIG, calendar=CALENDAR,
            signal_date=day,
        )  # fmt: skip

    held = go(go(None, days[ex - 3], MODEL_A).state, days[ex - 1], MODEL_A).state
    assert held is not None
    assert any(p.symbol == "AAA" for p in held.positions)

    run = go(held, days[ex + 1], MODEL_B)

    assert run.state is not None
    new_events = run.state.events[len(held.events) :]
    assert [(e.date, e.type) for e in new_events[:2]] == [
        (BASELINE_EX_DATE, "model_switch"),
        (BASELINE_EX_DATE, "dividend"),
    ]
    assert run.state.to_file() is not None  # l'état reste conforme au contrat §3


def test_rerun_no_duplicate() -> None:
    """`as_of == D` : aucune séance simulée, donc aucun événement, même si le champion a
    changé entre-temps."""
    state = _ml(None, D, MODEL_A).state

    run = _ml(state, D, MODEL_B)

    assert run.status == "unchanged"
    assert run.state is state
    assert _switches(run.state) == [(D, None, MODEL_A)]


def test_champion_missing_fails() -> None:
    """Dernier modèle connu mais plus de champion : échec, état non renvoyé (R6, R13)."""
    state = _ml(None, D, MODEL_A).state

    run = _ml(state, PAPER_DAYS[12], None)

    assert run.status == "failed"
    assert (run.state, run.changed, run.snapshot) == (None, False, None)
    assert run.error is not None
    assert MODEL_A in run.error


def test_last_model_used() -> None:
    initial = PortfolioState.initial("ml", D, 10_000.0, None)
    first = _ml(None, D, MODEL_A).state
    assert first is not None
    second = _ml(first, PAPER_DAYS[12], MODEL_C).state
    assert second is not None

    assert last_model_used(initial) is None
    assert last_model_used(_ml(None, D, None).state) is None  # type: ignore[arg-type]
    assert last_model_used(first) == MODEL_A
    assert last_model_used(second) == MODEL_C


# --- T17 : isolation des erreurs d'une stratégie (R13) -------------------------------------------


@dataclass
class Faulty:
    """Stratégie dont `decide` renvoie des poids invalides ou lève une erreur quelconque."""

    mode: str
    id: str = "buy_hold"
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        if self.mode == "poids_invalides":
            return TargetWeights({"AAA": 0.8, "BBB": 0.8})
        raise RuntimeError("bug de la stratégie")


def _holding_unknown(state: PortfolioState) -> PortfolioState:
    """État qui détient un symbole absent des données de marché."""
    ghost = Position(symbol="ZZZ", qty=1, avg_cost=10.0, last_close=10.0)
    _, equity, cash = state.equity_curve[-1]
    curve = (*state.equity_curve[:-1], (state.as_of, equity + 10.0, cash))
    return replace(
        state, positions=tuple(sorted((*state.positions, ghost), key=lambda p: p.symbol)),
        equity_curve=curve,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("poids_invalides", "InvalidTargetWeights: somme des poids"),
        ("symbole_absent", "EngineError: symboles détenus absents des données de marché : ZZZ"),
        ("erreur_strategie", "RuntimeError: bug de la stratégie"),
    ],
)
def test_engine_error_marks_failed(case: str, expected: str) -> None:
    """Erreur levée pendant `engine.run` : statut `failed`, `error` = type et message, aucun
    état renvoyé ; l'état reçu n'est pas modifié."""
    state = _advance(entry(), None, D).state
    assert state is not None
    if case == "symbole_absent":
        state = _holding_unknown(state)
        strategy: Strategy = build(entry())
    else:
        strategy = Faulty(case)
    before = state.to_file()

    run = _advance(entry(), state, PAPER_DAYS[12], strategy=strategy)

    assert run.status == "failed"
    assert (run.state, run.changed, run.sessions, run.snapshot) == (None, False, 0, None)
    assert run.error is not None
    assert run.error.startswith(expected)
    assert state.to_file() == before


def test_failed_ml_keeps_received_state() -> None:
    """Échec après l'insertion du `model_switch` (champion changé) : l'état reçu reste sans
    l'événement."""
    state = _ml(None, D, MODEL_A).state
    assert state is not None
    ghost = _holding_unknown(state)
    before = ghost.to_file()

    run = _ml(ghost, PAPER_DAYS[12], MODEL_B)

    assert run.status == "failed"
    assert run.error is not None
    assert run.error.startswith("EngineError: ")
    assert ghost.to_file() == before
    assert _switches(ghost) == [(D, None, MODEL_A)]


def test_keyboard_interrupt_not_swallowed() -> None:
    """Seules les erreurs (`Exception`) sont isolées : une interruption arrête la commande."""

    @dataclass
    class Interrupted(Faulty):
        def decide(self, ctx: DecisionContext) -> TargetWeights | None:
            raise KeyboardInterrupt

    state = _advance(entry(), None, D).state
    with pytest.raises(KeyboardInterrupt):
        _advance(entry(), state, PAPER_DAYS[12], strategy=Interrupted("x"))


def test_held_symbols() -> None:
    """Union des symboles des positions et des ordres en attente de plusieurs états (symboles
    à charger hors univers, R1)."""
    started = _advance(entry(), None, D).state  # ordres en attente, pas encore de position
    holding = _advance(entry(), started, PAPER_DAYS[12]).state
    assert started is not None
    assert holding is not None
    pending_only = {o.symbol for o in started.pending_orders}
    ghost = _holding_unknown(holding)

    assert held_symbols([]) == set()
    assert held_symbols([PortfolioState.initial("x", D, 1.0, None)]) == set()
    assert held_symbols([started]) == pending_only
    assert held_symbols([started, ghost]) == pending_only | {
        p.symbol for p in holding.positions
    } | {"ZZZ"} | {o.symbol for o in holding.pending_orders}


# --- T18 : incrémental == backtest et rattrapage (R5, R15) ---------------------------------------

INCREMENTAL = incremental_market()
ML_ENTRY = StrategyEntry(
    id="lgbm_dir5", type="ml_classifier",
    params={
        "family": "lgbm_dir5", "seed": 7, "val_months": 2,
        # Seuils à 0,5 : presque chaque candidat est BUY ou SELL, le portefeuille trade.
        "buy_threshold": 0.5, "sell_threshold": 0.5,
        "hyperparams": {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 30,
                        "num_threads": 1},
    },
)  # fmt: skip
INCREMENTAL_ENTRIES = {
    "buy_hold": entry(),
    "buy_hold_spy": entry("buy_hold_spy"),
    "random_s42": entry("random_trader", params={"seed": 42, "p_trade": 0.5}),
    "sma_cross": entry("sma_cross"),
    "lgbm_dir5": ML_ENTRY,
}


@pytest.fixture(scope="module")
def champion_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Registre de test : champion `lgbm_dir5` fixe, entraîné avant la fenêtre incrémentale."""
    until = INCREMENTAL_DAYS[-40]
    trainer = build(ML_ENTRY, BuildContext.for_data(INCREMENTAL))
    trainer.fit(INCREMENTAL.view(until), until)
    model = getattr(trainer, "model", None)
    assert model is not None
    root = tmp_path_factory.mktemp("registry")
    stored = StoredModel(card_data(), text=model.to_text())
    write_registry(root, [stored], champion=stored.card["model_id"])
    return root


def _maker(item: StrategyEntry, models_root: Path) -> Callable[[MarketData], Strategy]:
    """Stratégie construite comme par `th paper` : à chaque exécution, sur les données
    chargées ce jour-là (cache de features compris pour le ML)."""
    if item.type == "ml_classifier":
        return lambda data: build(item, BuildContext.for_data(data, models_root))
    return lambda _data: build(item)


def _daily(
    item: StrategyEntry,
    make: Callable[[MarketData], Strategy],
    days: Sequence[date],
    path: Path,
    state: PortfolioState | None = None,
) -> PortfolioState | None:
    """Une exécution par date de `days`, l'état passant chaque fois par le fichier canonique."""
    for day in days:
        data = INCREMENTAL.truncated(day)
        run = advance(item, make(data), state, data, CONFIG, calendar=CALENDAR, signal_date=day)
        assert run.status in ("created", "advanced"), run.error
        assert run.state is not None
        write_text_if_changed(path, dumps_portfolio(run.state.to_file()))
        state = read_portfolio(path)
    return state


def _without_switches(state: PortfolioState) -> PortfolioState:
    return replace(state, events=tuple(e for e in state.events if e.type != "model_switch"))


@pytest.mark.parametrize("name", list(INCREMENTAL_ENTRIES))
def test_incremental_equals_backtest(name: str, tmp_path: Path, champion_root: Path) -> None:
    """10 exécutions quotidiennes (jour férié, barre manquante, dividende) == `engine.run`
    d'une seule traite depuis `inception`, au flottant près (R15, F04 R15)."""
    item = INCREMENTAL_ENTRIES[name]
    make = _maker(item, champion_root)
    window = INCREMENTAL_WINDOW

    incremental = _daily(item, make, window, tmp_path / f"{name}.json")
    reference = engine.run(make(INCREMENTAL), INCREMENTAL, window[0], window[-1], CONFIG)

    assert incremental is not None
    assert [point[0] for point in incremental.equity_curve] == window
    if name == "lgbm_dir5":
        assert _switches(incremental) == [(window[0], None, card_data()["model_id"])]
        incremental = _without_switches(incremental)
    assert incremental == reference
    assert dumps_portfolio(incremental.to_file()) == dumps_portfolio(reference.to_file())
    if name in ("buy_hold", "random_s42", "lgbm_dir5"):
        assert incremental.trades  # la comparaison porte sur de vrais échanges
    if name == "buy_hold":
        assert (EX_DATE, "dividend", "AAA") in [
            (e.date, e.type, e.symbol) for e in incremental.events
        ]


def test_incremental_market_fixture() -> None:
    """Garde-fou : la fenêtre contient bien les cas visés."""
    assert HOLIDAY not in INCREMENTAL_WINDOW
    assert INCREMENTAL_WINDOW[0] < HOLIDAY < INCREMENTAL_WINDOW[-1]
    assert GAP[1] in INCREMENTAL_WINDOW
    assert INCREMENTAL.bar(*GAP) is None
    assert EX_DATE in INCREMENTAL_WINDOW


def test_catch_up_three_sessions_no_past_change(tmp_path: Path) -> None:
    """Rattrapage de 3 séances : les séances déjà simulées (`equity_curve`, `trades`, `events`)
    restent identiques, préfixes du nouvel état (R5)."""
    item = INCREMENTAL_ENTRIES["random_s42"]
    make = _maker(item, tmp_path)
    window = INCREMENTAL_WINDOW
    before = _daily(item, make, window[:4], tmp_path / "p.json")
    assert before is not None
    data = INCREMENTAL.truncated(window[6])

    run = advance(item, make(data), before, data, CONFIG, calendar=CALENDAR, signal_date=window[6])

    after = run.state
    assert (run.status, run.sessions) == ("advanced", 3)
    assert after is not None
    assert after.equity_curve[: len(before.equity_curve)] == before.equity_curve
    assert after.trades[: len(before.trades)] == before.trades
    assert after.events[: len(before.events)] == before.events
    assert [point[0] for point in after.equity_curve[-3:]] == window[4:7]
    assert run.snapshot is not None
    assert run.snapshot.date == window[6]  # aucun signal pour les séances manquées


@pytest.mark.parametrize("name", ["random_s42", "lgbm_dir5"])
def test_reactivated_strategy_resumes(name: str, tmp_path: Path, champion_root: Path) -> None:
    """Stratégie désactivée après `window[2]` puis réactivée à `window[7]` : reprise depuis
    `as_of`, même état qu'en l'ayant avancée chaque jour (R5, R8)."""
    item = INCREMENTAL_ENTRIES[name]
    make = _maker(item, champion_root)
    window = INCREMENTAL_WINDOW
    paused = _daily(item, make, window[:3], tmp_path / "paused.json")
    assert paused is not None

    resumed = _daily(item, make, [window[7]], tmp_path / "paused.json", paused)
    daily = _daily(item, make, window[:8], tmp_path / "daily.json")

    assert resumed is not None
    assert resumed.as_of == window[7]
    assert resumed == daily
