"""F04 : moteur de backtest `engine.run` (T13 : boucle de séances, valorisation, `None`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.backtest.engine import EngineError, run
from tradinghelper.backtest.state import PortfolioState, Position
from tradinghelper.config import BacktestConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.strategies.base import DecisionContext, TargetWeights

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
