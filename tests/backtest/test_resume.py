"""F04 : reprise incrémentale (T18 : R13, R15, P2), splits et révisions (T19 : R14, A6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pytest

from market_fixtures import (
    BENCHMARK,
    bars_from_closes,
    flat_bars,
    make_market,
    rewrite_split,
    sessions,
)
from tradinghelper.backtest.engine import EngineError, run
from tradinghelper.backtest.state import Event, PendingOrder, PortfolioState, Position, Trade
from tradinghelper.config import BacktestConfig
from tradinghelper.data.market import MarketData
from tradinghelper.schemas import PortfolioFile
from tradinghelper.strategies.base import DecisionContext, TargetWeights

DAYS = sessions(date(2025, 6, 2), 30)
EX_DATE = DAYS[12]
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0,
    min_rebalance=0.0,
)  # fmt: skip
SYMBOLS = ("AAA", "BBB", "CCC")


@dataclass
class DateSeeded:
    """Décisions aléatoires mais fonction de la seule date (pas d'état interne) : une stratégie
    neuve à la reprise décide comme celle du run continu."""

    seed: int = 9
    id: str = "date_seeded"

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        rng = np.random.default_rng([self.seed, ctx.date.toordinal()])
        if rng.random() < 0.2:
            return None
        weights = rng.dirichlet(np.ones(len(SYMBOLS))) * 0.95
        return TargetWeights({s: float(w) for s, w in zip(SYMBOLS, weights, strict=True)})


def _market() -> MarketData:
    rng = np.random.default_rng(4)
    prices = {BENCHMARK: flat_bars(DAYS)}
    for symbol in SYMBOLS:
        closes = 50.0 * np.exp(np.cumsum(rng.normal(0.0, 0.02, len(DAYS))))
        opens = closes * np.exp(rng.normal(0.0, 0.01, len(DAYS)))
        # Dividende de 2 % à EX_DATE pour chaque symbole.
        factors = [0.98 if day < EX_DATE else 1.0 for day in DAYS]
        prices[symbol] = bars_from_closes(
            DAYS,
            [float(c) for c in closes],
            opens=[float(o) for o in opens],
            adj_closes=[float(c) * f for c, f in zip(closes, factors, strict=True)],
        )
    return make_market(prices)


MARKET = _market()


def _json_roundtrip(state: PortfolioState) -> PortfolioState:
    file = PortfolioFile.model_validate_json(state.to_file().model_dump_json())
    return PortfolioState.from_file(file)


def _full_run() -> PortfolioState:
    return run(DateSeeded(), MARKET, DAYS[0], DAYS[-1], CONFIG)


CUTS = [DAYS[0], DAYS[3], DAYS[11], DAYS[12], DAYS[20], DAYS[28]]


@pytest.mark.parametrize("cut", CUTS, ids=[d.isoformat() for d in CUTS])
def test_resume_equals_single_run(cut: date) -> None:
    head = run(DateSeeded(), MARKET, DAYS[0], cut, CONFIG)

    resumed = run(DateSeeded(), MARKET, None, DAYS[-1], CONFIG, _json_roundtrip(head))

    assert resumed == _full_run()


def test_cut_points_cover_pending_orders_and_dividend() -> None:
    """Les coupures exercent bien des ordres en attente et la veille d'un dividende."""
    heads = {cut: run(DateSeeded(), MARKET, DAYS[0], cut, CONFIG) for cut in CUTS}
    full = _full_run()

    assert any(head.pending_orders for head in heads.values())
    assert DAYS[DAYS.index(EX_DATE) - 1] in heads
    assert heads[DAYS[11]].pending_orders
    assert heads[DAYS[11]].positions
    assert any(e.type == "dividend" and e.date == EX_DATE for e in full.events)


def test_end_equals_as_of_returns_same() -> None:
    head = run(DateSeeded(), MARKET, DAYS[0], DAYS[5], CONFIG)

    assert run(DateSeeded(), MARKET, None, DAYS[5], CONFIG, head) == head


def test_end_before_as_of_raises() -> None:
    head = run(DateSeeded(), MARKET, DAYS[0], DAYS[5], CONFIG)

    with pytest.raises(EngineError, match="as_of"):
        run(DateSeeded(), MARKET, None, DAYS[4], CONFIG, head)


def test_start_with_state_raises() -> None:
    head = run(DateSeeded(), MARKET, DAYS[0], DAYS[5], CONFIG)

    with pytest.raises(EngineError, match="start"):
        run(DateSeeded(), MARKET, DAYS[6], DAYS[10], CONFIG, head)


def test_input_state_not_mutated() -> None:
    head = run(DateSeeded(), MARKET, DAYS[0], DAYS[11], CONFIG)
    assert head.pending_orders
    snapshot = head.to_file().model_dump_json()

    run(DateSeeded(), MARKET, None, DAYS[-1], CONFIG, head)

    assert head.to_file().model_dump_json() == snapshot


def test_initial_state_starts_at_inception() -> None:
    initial = PortfolioState.initial("date_seeded", DAYS[0], CONFIG.initial_capital, seed=9)

    state = run(DateSeeded(), MARKET, None, DAYS[-1], CONFIG, initial)

    assert state == _full_run()
    assert state.equity_curve[0] == (DAYS[0], 10_000.0, 10_000.0)


def test_initial_state_on_non_session_starts_next_session() -> None:
    # Portefeuille F07 né un samedi : la première séance simulée est le lundi suivant.
    saturday = date(2025, 6, 7)
    initial = PortfolioState.initial("date_seeded", saturday, CONFIG.initial_capital, seed=9)

    state = run(DateSeeded(), MARKET, None, DAYS[10], CONFIG, initial)

    assert state.inception == saturday
    assert state.equity_curve[0][0] == date(2025, 6, 9)
    state.to_file()


# --- T19 : splits et révisions à la reprise (R14) -------------------------------------------------

AS_OF = DAYS[5]
NO_COSTS = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=0.0, commission_pct=0.0, slippage_bps=0.0
)


@dataclass
class Idle:
    id: str = "date_seeded"
    seed: int | None = 9

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return None


def _held(
    cash: float, qty: int, *, pending: tuple[PendingOrder, ...] = (), avg_cost: float = 100.0
) -> PortfolioState:
    """État à `AS_OF` : `qty` AAPL valorisées à `last_close` = 100 (données d'avant le split)."""
    equity = cash + qty * 100.0
    return PortfolioState(
        strategy_id="date_seeded", inception=DAYS[0], initial_capital=10_000.0, seed=9,
        as_of=AS_OF, cash=cash, positions=(Position("AAPL", qty, avg_cost, 100.0),),
        equity_curve=((DAYS[0], 10_000.0, 10_000.0), (AS_OF, equity, cash)),
        trades=(Trade(DAYS[1], "AAPL", "BUY", qty, avg_cost, 0.0, "entry", None),),
        pending_orders=pending, events=(),
    )  # fmt: skip


def _after_split(ratio: float, *, drop_as_of: bool = False) -> MarketData:
    """Cours de 100 $, split `ratio` pour 1 effectif à la séance qui suit `AS_OF`."""
    effective = DAYS[6]
    aapl = rewrite_split(
        bars_from_closes(DAYS, [100.0 / ratio if d >= effective else 100.0 for d in DAYS]),
        effective,
        ratio,
    )
    if drop_as_of:
        aapl = [bar for bar in aapl if bar[0] != AS_OF]
    return make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})


def test_split_4_for_1() -> None:
    held = _held(cash=500.0, qty=10)

    state = run(Idle(), _after_split(4.0), None, DAYS[8], NO_COSTS, held)

    assert state.positions == (Position("AAPL", 40, 25.0, 25.0),)
    assert state.events == (Event(DAYS[6], "split", "AAPL", 4.0),)
    assert state.cash == 500.0
    equity_before = held.equity_curve[-1][1]
    assert all(abs(row[1] - equity_before) <= 1e-6 for row in state.equity_curve[2:])
    state.to_file()


def test_reverse_split_cash_in_lieu() -> None:
    # Split inverse 1 pour 3 : r = 100 / 300 ; 10 actions -> floor(3,33) = 3, reliquat de 1/3
    # d'action crédité au cours actuel, sans frais : round(1/3 * 300, 2) = 100.
    held = _held(cash=0.0, qty=10)
    config = NO_COSTS.model_copy(update={"commission_fixed": 5.0})

    state = run(Idle(), _after_split(1 / 3), None, DAYS[8], config, held)

    assert [(p.symbol, p.qty, p.last_close) for p in state.positions] == [("AAPL", 3, 300.0)]
    assert abs(state.positions[0].avg_cost - 300.0) <= 1e-9
    assert state.cash == 100.0
    (event,) = state.events
    assert (event.date, event.type, event.symbol) == (DAYS[6], "split", "AAPL")
    assert event.value == pytest.approx(1 / 3)
    assert all(abs(row[1] - 1000.0) <= 1e-6 for row in state.equity_curve[2:])


def test_small_revision_is_not_split() -> None:
    # Clôture d'AS_OF révisée de 100 à 100,5 (0,5 %) : seule la valorisation change.
    aapl = bars_from_closes(DAYS, [100.5 if d == AS_OF else 100.0 for d in DAYS])
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    held = _held(cash=0.0, qty=10)

    state = run(Idle(), market, None, DAYS[8], NO_COSTS, held)

    assert state.events == ()
    assert state.positions == (Position("AAPL", 10, 100.0, 100.0),)


def test_revision_just_inside_tolerance_is_not_split() -> None:
    # r = 100 / 99,01 = 1,00999 : à l'intérieur du seuil de 1 % (prix stockés à 4 décimales).
    aapl = bars_from_closes(DAYS, [99.01 if d == AS_OF else 100.0 for d in DAYS])
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})

    state = run(Idle(), market, None, DAYS[8], NO_COSTS, _held(cash=0.0, qty=10))

    assert state.events == ()


def test_pending_orders_scaled_by_split() -> None:
    pending = (
        PendingOrder(AS_OF, "AAPL", "BUY", 5, "add"),
        PendingOrder(AS_OF, "MSFT", "BUY", 3, "other"),
    )
    held = _held(cash=1000.0, qty=10, pending=pending)
    market = _after_split(4.0)
    msft = flat_bars(DAYS, 10.0)
    market = make_market(
        {"AAPL": [market.bar_at("AAPL", i) for i in range(len(DAYS))], "MSFT": msft,
         BENCHMARK: flat_bars(DAYS)}
    )  # fmt: skip

    state = run(Idle(), market, None, DAYS[8], NO_COSTS, held)

    # 5 * 4 = 20 AAPL achetées à 25 ; MSFT inchangé.
    new = [(t.symbol, t.qty, t.price) for t in state.trades if t.date > AS_OF]
    assert new == [("AAPL", 20, 25.0), ("MSFT", 3, 10.0)]
    assert state.positions[0] == Position("AAPL", 60, 25.0, 25.0)


def test_pending_order_scaled_to_zero_dropped() -> None:
    pending = (PendingOrder(AS_OF, "AAPL", "SELL", 2, "trim"),)
    held = _held(cash=0.0, qty=10, pending=pending)

    state = run(Idle(), _after_split(1 / 3), None, DAYS[8], NO_COSTS, held)

    # floor(2 / 3) = 0 : l'ordre disparaît, aucune vente.
    assert [t for t in state.trades if t.date > AS_OF] == []
    assert state.positions[0].qty == 3


def test_missing_as_of_bar_detects_split_from_previous_bar() -> None:
    """A8 : sans barre à `as_of`, la dernière barre antérieure (clôture de référence de R7) sert
    à la vérification ; un split réécrit aussi cette barre, il est donc détecté."""
    state = run(Idle(), _after_split(4.0, drop_as_of=True), None, DAYS[8], NO_COSTS,
                _held(cash=500.0, qty=10))  # fmt: skip

    assert state.positions == (Position("AAPL", 40, 25.0, 25.0),)
    assert state.events == (Event(DAYS[6], "split", "AAPL", 4.0),)


def test_missing_as_of_bar_without_split() -> None:
    """A8 : sans barre à `as_of` ni split, la reprise continue sans ajustement."""
    aapl = [bar for bar in flat_bars(DAYS) if bar[0] != AS_OF]
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    held = _held(cash=0.0, qty=10)

    state = run(Idle(), market, None, DAYS[8], NO_COSTS, held)

    assert state.events == ()
    assert state.positions == held.positions
    assert [row[0] for row in state.equity_curve[2:]] == DAYS[6:9]


def test_no_bar_up_to_as_of_raises() -> None:
    """A8 : aucune barre du symbole détenu jusqu'à `as_of` → erreur explicite."""
    aapl = [bar for bar in flat_bars(DAYS) if bar[0] > AS_OF]
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})

    with pytest.raises(EngineError, match=r"AAPL.*aucune barre"):
        run(Idle(), market, None, DAYS[8], NO_COSTS, _held(cash=0.0, qty=10))


def test_history_not_rewritten() -> None:
    held = _held(cash=500.0, qty=10)

    state = run(Idle(), _after_split(4.0), None, DAYS[8], NO_COSTS, held)

    assert state.equity_curve[: len(held.equity_curve)] == held.equity_curve
    assert state.trades[: len(held.trades)] == held.trades
    assert state.trades[0].price == 100.0


def _rewritten(last_close: float, ratio: float) -> MarketData:
    """Cours `last_close` jusqu'à AS_OF, réécrit par un split `ratio` pour 1 (4 décimales)."""
    effective = DAYS[6]
    closes = [round(last_close / ratio, 4) if d >= effective else last_close for d in DAYS]
    aapl = rewrite_split(bars_from_closes(DAYS, closes), effective, ratio)
    return make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})


def _held_at(last_close: float, qty: int, pending: tuple[PendingOrder, ...] = ()) -> PortfolioState:
    equity = qty * last_close
    return PortfolioState(
        strategy_id="date_seeded", inception=AS_OF, initial_capital=equity, seed=9, as_of=AS_OF,
        cash=0.0, positions=(Position("AAPL", qty, last_close, last_close),),
        equity_curve=((AS_OF, equity, 0.0),), trades=(), pending_orders=pending, events=(),
    )  # fmt: skip


@pytest.mark.parametrize("qty", [7, 1000, 1_000_000])
def test_split_ratio_snapped_to_simple_fraction(qty: int) -> None:
    """A6 : 100,07 $ divisé par 3 donne 33,3567 $ (r = 2,999997) ; r est ramené à 3 exactement."""
    held = _held_at(100.07, qty, (PendingOrder(AS_OF, "AAPL", "SELL", 1, "trim"),))

    state = run(Idle(), _rewritten(100.07, 3.0), None, DAYS[6], NO_COSTS, held)

    assert state.events[0] == Event(DAYS[6], "split", "AAPL", 3.0)
    assert [t.qty for t in state.trades] == [3]  # ordre en attente de 1 action -> 3
    assert state.positions[0].qty == 3 * qty - 3
    assert state.positions[0].avg_cost == 100.07 / 3
    assert state.cash == round(3 * 33.3567, 2)  # aucun reliquat


def test_reverse_split_snapped_fraction_cash_in_lieu() -> None:
    # 1 pour 8 : r = 1/8 exactement ; 10 actions -> 1 action et 2/8 d'action crédités.
    held = _held_at(3.33, 10)

    state = run(Idle(), _rewritten(3.33, 1 / 8), None, DAYS[6], NO_COSTS, held)

    close = round(3.33 * 8, 4)
    assert state.events[0].value == 0.125
    assert state.positions[0].qty == 1
    assert state.cash == round(2 / 8 * close, 2)


def test_non_simple_ratio_kept_raw() -> None:
    # r = 100 / 33,2412 = 3,00831 : la fraction p/q (q <= 100) la plus proche est à 5,6e-4 > 1e-4
    # (historique réécrit sans être un split) ; r brut conservé.
    aapl = bars_from_closes(DAYS, [33.2412] * len(DAYS))
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})

    state = run(Idle(), market, None, DAYS[6], NO_COSTS, _held_at(100.0, 10))

    assert state.events[0].value == 100.0 / 33.2412
    assert state.positions[0].qty == 30  # floor(10 * 3,00831)
