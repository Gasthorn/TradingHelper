"""F04 : moteur de backtest `engine.run` (T13 : boucle, valorisation, `None` ; T14 : ordres)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.backtest.engine import EngineError, run
from tradinghelper.backtest.state import PendingOrder, PortfolioState, Position
from tradinghelper.config import BacktestConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.strategies.base import DecisionContext, InvalidTargetWeights, TargetWeights

CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)
DAYS = sessions(date(2026, 3, 2), 10)


@dataclass
class Idle:
    """Stratégie qui ne passe jamais d'ordre et enregistre ce qu'elle voit."""

    id: str = "idle"
    seed: int | None = 3
    seen: list[DecisionContext] = field(default_factory=list)

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        self.seen.append(ctx)
        return None


def _market(**closes: list[float]) -> MarketData:
    prices = {symbol: bars_from_closes(DAYS, values) for symbol, values in closes.items()}
    prices.setdefault(BENCHMARK, flat_bars(DAYS))
    return make_market(prices)


def _holding(as_of: date, cash: float, positions: tuple[Position, ...]) -> PortfolioState:
    """État repris à `as_of` avec des positions (valorisées à `last_close`)."""
    equity = cash + sum(p.qty * p.last_close for p in positions)
    return PortfolioState(
        strategy_id="idle",
        inception=as_of,
        initial_capital=CONFIG.initial_capital,
        seed=3,
        as_of=as_of,
        cash=cash,
        positions=positions,
        equity_curve=((as_of, equity, cash),),
        trades=(),
        pending_orders=(),
        events=(),
    )


def test_first_session_equity_is_capital() -> None:
    state = run(Idle(), _market(AAPL=[100.0] * 10), DAYS[0], DAYS[-1], CONFIG)

    assert state.inception == DAYS[0]
    assert state.as_of == DAYS[-1]
    assert state.equity_curve[0] == (DAYS[0], 10_000.0, 10_000.0)
    assert state.seed == 3
    assert state.strategy_id == "idle"
    assert state.trades == ()
    assert state.pending_orders == ()
    state.to_file()  # contrat §3 respecté


def test_equity_curve_has_cash_column() -> None:
    state = run(Idle(), _market(AAPL=[100.0] * 10), DAYS[0], DAYS[-1], CONFIG)

    assert [row[0] for row in state.equity_curve] == DAYS
    assert all(row[1:] == (10_000.0, 10_000.0) for row in state.equity_curve)


def test_holidays_not_simulated() -> None:
    # Vendredi saint 2026 : 3 avril ; la fenêtre le contient.
    days = sessions(date(2026, 3, 30), 8)
    assert date(2026, 4, 3) not in days
    market = make_market({"AAPL": flat_bars(days), BENCHMARK: flat_bars(days)})
    strategy = Idle()

    state = run(strategy, market, date(2026, 3, 30), days[-1], CONFIG)

    assert [row[0] for row in state.equity_curve] == days
    assert [ctx.date for ctx in strategy.seen] == days


def test_start_on_holiday_begins_next_session() -> None:
    days = sessions(date(2026, 3, 30), 8)
    market = make_market({"AAPL": flat_bars(days), BENCHMARK: flat_bars(days)})

    state = run(Idle(), market, date(2026, 4, 3), date(2026, 4, 8), CONFIG)

    assert state.inception == date(2026, 4, 6)
    assert state.equity_curve[0][0] == date(2026, 4, 6)


def test_end_clipped_to_last_date() -> None:
    state = run(Idle(), _market(AAPL=[100.0] * 10), DAYS[0], date(2026, 12, 31), CONFIG)

    assert state.as_of == DAYS[-1]
    assert len(state.equity_curve) == len(DAYS)


def test_start_after_end_raises() -> None:
    with pytest.raises(EngineError, match="start"):
        run(Idle(), _market(AAPL=[100.0] * 10), DAYS[5], DAYS[2], CONFIG)


def test_start_required_without_state() -> None:
    with pytest.raises(EngineError, match="start"):
        run(Idle(), _market(AAPL=[100.0] * 10), None, DAYS[2], CONFIG)


def test_no_session_raises() -> None:
    market = _market(AAPL=[100.0] * 10)

    with pytest.raises(EngineError, match="aucune séance"):
        run(Idle(), market, date(2026, 12, 1), date(2026, 12, 31), CONFIG)
    with pytest.raises(EngineError, match="aucune séance"):
        run(Idle(), market, date(2026, 3, 1), date(2026, 3, 1), CONFIG)  # dimanche


def test_out_of_calendar_range_raises() -> None:
    calendar = NyseCalendar(first=date(2026, 3, 1), last=date(2026, 12, 31))

    with pytest.raises(EngineError, match="calendrier"):
        run(
            Idle(),
            _market(AAPL=[100.0] * 10),
            date(2025, 1, 2),
            DAYS[-1],
            CONFIG,
            calendar=calendar,
        )


def test_none_keeps_positions_despite_drift() -> None:
    closes = [100.0 * 1.05**i for i in range(10)]
    market = _market(AAPL=closes, MSFT=[50.0] * 10)
    start = _holding(
        DAYS[0],
        4000.0,
        (Position("AAPL", 30, 100.0, 100.0), Position("MSFT", 60, 50.0, 50.0)),
    )
    strategy = Idle()

    state = run(strategy, market, None, DAYS[-1], CONFIG, start)

    assert state.trades == ()
    assert state.pending_orders == ()
    assert [(p.symbol, p.qty) for p in state.positions] == [("AAPL", 30), ("MSFT", 60)]
    assert state.cash == 4000.0
    last_close = round(closes[-1], 4)
    assert state.positions[0].last_close == last_close
    equity = 4000.0 + (30 * last_close + 60 * 50.0)  # cash + somme(qty * clôture), contrat §3
    assert state.equity_curve[-1] == (DAYS[-1], equity, 4000.0)
    # Les poids dérivent : aucun rééquilibrage.
    first, last = strategy.seen[0], strategy.seen[-1]
    assert last.weights["AAPL"] > first.weights["AAPL"]
    assert last.positions == {"AAPL": 30, "MSFT": 60}
    assert last.equity == state.equity_curve[-1][1]
    assert last.cash == 4000.0
    state.to_file()


def test_missing_bar_valued_at_last_close() -> None:
    gap = [DAYS[i] for i in range(10) if i not in (4, 5)]
    aapl = bars_from_closes(gap, [100.0 + i for i in range(8)])
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    start = _holding(DAYS[0], 0.0, (Position("AAPL", 10, 100.0, 100.0),))
    strategy = Idle()

    state = run(strategy, market, None, DAYS[6], CONFIG, start)

    curve = {row[0]: row[1] for row in state.equity_curve}
    # DAYS[3] : clôture 103 ; DAYS[4], DAYS[5] sans barre → 103 ; DAYS[6] : 104.
    assert curve[DAYS[3]] == 1030.0
    assert curve[DAYS[4]] == 1030.0
    assert curve[DAYS[5]] == 1030.0
    assert curve[DAYS[6]] == 1040.0
    by_day = {ctx.date: ctx for ctx in strategy.seen}
    assert by_day[DAYS[5]].weights == {"AAPL": 1.0}


def test_decide_receives_view_bounded_to_t() -> None:
    strategy = Idle()

    run(strategy, _market(AAPL=[100.0] * 10), DAYS[0], DAYS[-1], CONFIG)

    assert [ctx.data.until for ctx in strategy.seen] == DAYS
    assert all(ctx.data.since is None for ctx in strategy.seen)
    assert all(ctx.date == ctx.data.until for ctx in strategy.seen)
    assert strategy.seen[0].positions == {}
    assert strategy.seen[0].weights == {}
    assert strategy.seen[0].equity == 10_000.0


def test_history_before_start_used_for_reference_close() -> None:
    """La clôture de référence de la première séance voit les barres antérieures à `start`."""
    aapl = bars_from_closes(DAYS[:3], [100.0, 101.0, 102.0])
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    start = _holding(DAYS[2], 0.0, (Position("AAPL", 10, 100.0, 102.0),))

    state = run(Idle(), market, None, DAYS[5], CONFIG, start)

    assert [row[1] for row in state.equity_curve] == [1020.0] * 4
    assert state.positions[0].last_close == 102.0


def test_input_state_not_mutated() -> None:
    start = _holding(DAYS[0], 4000.0, (Position("AAPL", 30, 100.0, 100.0),))
    before = start.to_file()

    run(Idle(), _market(AAPL=[100.0] * 10), None, DAYS[-1], CONFIG, start)

    assert start.to_file() == before


def test_resume_requires_start_none() -> None:
    start = _holding(DAYS[0], 4000.0, ())

    with pytest.raises(EngineError, match="start"):
        run(Idle(), _market(AAPL=[100.0] * 10), DAYS[1], DAYS[-1], CONFIG, start)


# --- T14 : poids cibles -> ordres en attente (R8, R5) ---------------------------------------------


@dataclass
class DecideOn:
    """Stratégie qui renvoie `target` à la séance `on` (dernière simulée) et `None` avant."""

    on: date
    target: TargetWeights
    id: str = "idle"
    seed: int | None = 3

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return self.target if ctx.date == self.on else None


def _orders(
    weights: dict[str, float],
    *,
    market: MarketData,
    state: PortfolioState | None = None,
    reasons: dict[str, str] | None = None,
    on: date = DAYS[-1],
) -> tuple[PendingOrder, ...]:
    strategy = DecideOn(on, TargetWeights(weights, reasons or {}))
    start = None if state is not None else DAYS[0]
    result = run(strategy, market, start, on, CONFIG, state)
    result.to_file()  # ordres décidés à `as_of` : contrat §3 respecté
    return result.pending_orders


def _summary(orders: tuple[PendingOrder, ...]) -> list[tuple[str, str, int]]:
    return [(o.symbol, o.side, o.qty) for o in orders]


def test_target_qty_floor_on_close_t() -> None:
    # Clôtures de la dernière séance : AAPL 123, MSFT 70 ; equity 10 000 (tout en cash).
    market = _market(AAPL=[100.0] * 9 + [123.0], MSFT=[60.0] * 9 + [70.0])

    orders = _orders({"AAPL": 0.5, "MSFT": 0.3}, market=market)

    # floor(5000 / 123) = 40 ; floor(3000 / 70) = 42.
    assert _summary(orders) == [("AAPL", "BUY", 40), ("MSFT", "BUY", 42)]
    assert all(o.decided_on == DAYS[-1] for o in orders)


def test_last_decision_left_pending() -> None:
    market = _market(AAPL=[100.0] * 10)

    state = run(DecideOn(DAYS[-1], TargetWeights({"AAPL": 1.0})), market, DAYS[0], DAYS[-1], CONFIG)

    assert state.as_of == DAYS[-1]
    assert _summary(state.pending_orders) == [("AAPL", "BUY", 100)]
    assert state.trades == ()
    assert state.cash == 10_000.0


def test_min_rebalance_skips_small_change() -> None:
    market = _market(AAPL=[100.0] * 10)
    held = _holding(DAYS[0], 7000.0, (Position("AAPL", 30, 100.0, 100.0),))  # poids 0,30

    assert _orders({"AAPL": 0.31}, market=market, state=held) == ()  # écart de 1 %
    assert _summary(_orders({"AAPL": 0.35}, market=market, state=held)) == [("AAPL", "BUY", 5)]
    assert _summary(_orders({"AAPL": 0.25}, market=market, state=held)) == [("AAPL", "SELL", 5)]


def test_min_rebalance_never_blocks_entry_or_exit() -> None:
    market = _market(AAPL=[100.0] * 10, MSFT=[50.0] * 10)
    held = _holding(DAYS[0], 9900.0, (Position("AAPL", 1, 100.0, 100.0),))  # poids 0,01

    # Sortie complète d'AAPL (écart 1 %) et entrée de 2 MSFT (poids 1 %).
    orders = _orders({"MSFT": 0.01}, market=market, state=held)

    assert _summary(orders) == [("AAPL", "SELL", 1), ("MSFT", "BUY", 2)]


def test_target_below_one_share_is_no_order() -> None:
    market = _market(AAPL=[100.0] * 10)

    assert _orders({"AAPL": 0.005}, market=market) == ()  # floor(50 / 100) = 0


def test_symbol_without_reference_close_ignored() -> None:
    # IPO tardive : NEW n'a de barres qu'à partir de DAYS[5] ; LATE est dans l'univers sans
    # fichier (missing). Ni ordre ni erreur pour eux.
    prices = {
        "AAPL": flat_bars(DAYS),
        "NEW": flat_bars(DAYS[5:]),
        BENCHMARK: flat_bars(DAYS),
    }
    market = make_market(prices, missing=["LATE"])

    orders = _orders({"AAPL": 0.2, "NEW": 0.3, "LATE": 0.3}, market=market, on=DAYS[3])

    assert _summary(orders) == [("AAPL", "BUY", 20)]


def test_held_non_tradable_liquidated() -> None:
    # OLD est chargé (position détenue) mais n'est plus dans l'univers : non négociable.
    prices = {"AAPL": flat_bars(DAYS), "OLD": flat_bars(DAYS, 20.0), BENCHMARK: flat_bars(DAYS)}
    market = make_market(prices, universe=["AAPL"])
    held = _holding(DAYS[0], 9800.0, (Position("OLD", 10, 20.0, 20.0),))

    orders = _orders({"AAPL": 0.5}, market=market, state=held)

    assert _summary(orders) == [("AAPL", "BUY", 50), ("OLD", "SELL", 10)]


def test_held_non_tradable_kept_when_decide_returns_none() -> None:
    prices = {"AAPL": flat_bars(DAYS), "OLD": flat_bars(DAYS, 20.0), BENCHMARK: flat_bars(DAYS)}
    market = make_market(prices, universe=["AAPL"])
    held = _holding(DAYS[0], 9800.0, (Position("OLD", 10, 20.0, 20.0),))

    state = run(Idle(), market, None, DAYS[-1], CONFIG, held)

    assert state.pending_orders == ()
    assert [(p.symbol, p.qty) for p in state.positions] == [("OLD", 10)]


def test_held_absent_from_market_data_raises() -> None:
    held = _holding(DAYS[0], 9800.0, (Position("GONE", 10, 20.0, 20.0),))

    with pytest.raises(EngineError, match="GONE"):
        run(Idle(), _market(AAPL=[100.0] * 10), None, DAYS[-1], CONFIG, held)


def test_reason_default_rebalance_or_given() -> None:
    market = _market(AAPL=[100.0] * 10, MSFT=[50.0] * 10)

    orders = _orders({"AAPL": 0.2, "MSFT": 0.2}, market=market, reasons={"MSFT": "score=0.81"})

    assert [(o.symbol, o.reason) for o in orders] == [("AAPL", "rebalance"), ("MSFT", "score=0.81")]


def test_invalid_weights_propagate() -> None:
    market = _market(AAPL=[100.0] * 10)

    with pytest.raises(InvalidTargetWeights, match="ZZZ"):
        _orders({"ZZZ": 0.5}, market=market)
    with pytest.raises(InvalidTargetWeights):
        _orders({"AAPL": 0.7, BENCHMARK: 0.4}, market=market)
