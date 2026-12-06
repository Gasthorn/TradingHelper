"""F04 : moteur `engine.run` (T13 boucle, T14 ordres, T15 exécution, T16 dividendes)."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import date

import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.backtest.engine import EngineError, run
from tradinghelper.backtest.state import Event, PendingOrder, PortfolioState, Position, Trade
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


# --- T15 : exécution à l'ouverture, avg_cost, realized_pnl (R9, R10, R11) -------------------------

NO_COSTS = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=0.0, commission_pct=0.0, slippage_bps=0.0
)


@dataclass
class Scripted:
    """Stratégie qui renvoie `plan[t]` à la séance `t`, `None` sinon."""

    plan: dict[date, dict[str, float]]
    id: str = "idle"
    seed: int | None = 3

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        weights = self.plan.get(ctx.date)
        return None if weights is None else TargetWeights(weights)


def _priced(**series: tuple[list[float], list[float]]) -> MarketData:
    """Marché sur DAYS : `symbole=(clôtures, ouvertures)`, benchmark plat."""
    prices = {
        symbol: bars_from_closes(DAYS, closes, opens=opens)
        for symbol, (closes, opens) in series.items()
    }
    prices[BENCHMARK] = flat_bars(DAYS)
    return make_market(prices)


def test_order_decided_t_executed_open_t_plus_1() -> None:
    config = CONFIG.model_copy(update={"commission_pct": 0.001})  # fixe 1, 5 pb de slippage
    market = _priced(AAPL=([100.0] * 10, [100.0] + [101.0] * 9))

    state = run(Scripted({DAYS[0]: {"AAPL": 0.4}}), market, DAYS[0], DAYS[2], config)

    # floor(0,4 * 10 000 / 100) = 40 ; prix round(101 * 1,0005, 4) = 101,0505 ;
    # frais round(1 + 0,001 * 40 * 101,0505, 2) = 5,04 ; cash 10 000 - 4 042,02 - 5,04.
    assert state.trades == (Trade(DAYS[1], "AAPL", "BUY", 40, 101.0505, 5.04, "rebalance", None),)
    assert state.cash == 5952.94
    assert state.positions == (Position("AAPL", 40, 101.0505, 100.0),)
    assert state.equity_curve[0] == (DAYS[0], 10_000.0, 10_000.0)
    assert state.equity_curve[1] == (DAYS[1], 5952.94 + 40 * 100.0, 5952.94)
    assert state.pending_orders == ()
    state.to_file()


def test_sell_price_slippage_down() -> None:
    market = _priced(AAPL=([100.0] * 10, [100.0] + [101.0] * 9))
    held = _holding(DAYS[0], 0.0, (Position("AAPL", 10, 90.0, 100.0),))

    state = run(Scripted({DAYS[1]: {}}), market, None, DAYS[2], CONFIG, held)

    # round(101 * 0,9995, 4) = 100,9495 ; frais 1 ; pnl round((prix - avg_cost) * qty - frais, 2).
    pnl = round((100.9495 - 90.0) * 10 - 1.0, 2)
    assert state.trades == (Trade(DAYS[2], "AAPL", "SELL", 10, 100.9495, 1.0, "rebalance", pnl),)
    assert state.cash == round(10 * 100.9495 - 1.0, 2)
    assert state.positions == ()


def test_sells_before_buys() -> None:
    market = _market(AAPL=[100.0] * 10, MSFT=[50.0] * 10)
    held = _holding(DAYS[0], 0.0, (Position("AAPL", 50, 100.0, 100.0),))

    state = run(Scripted({DAYS[1]: {"MSFT": 0.9}}), market, None, DAYS[2], NO_COSTS, held)

    # La vente d'AAPL (5 000) finance l'achat de floor(0,9 * 5 000 / 50) = 90 MSFT.
    assert [(t.symbol, t.side, t.qty) for t in state.trades] == [
        ("AAPL", "SELL", 50),
        ("MSFT", "BUY", 90),
    ]
    assert state.cash == 500.0
    assert state.positions == (Position("MSFT", 90, 50.0, 50.0),)


def test_buys_reduced_when_cash_short() -> None:
    market = _priced(
        AAPL=([100.0] * 10, [100.0] + [110.0] * 9),
        MSFT=([100.0] * 10, [100.0] + [110.0] * 9),
    )

    state = run(Scripted({DAYS[0]: {"AAPL": 0.5, "MSFT": 0.5}}), market, DAYS[0], DAYS[1], NO_COSTS)

    # 50 + 50 demandés à 110 = 11 000 > 10 000 : prorata floor(50 * 10 000 / 11 000) = 45.
    assert [(t.symbol, t.qty) for t in state.trades] == [("AAPL", 45), ("MSFT", 45)]
    assert state.cash == 100.0


def test_zero_qty_order_not_charged() -> None:
    config = NO_COSTS.model_copy(update={"commission_fixed": 1.0})
    market = _priced(
        AAPL=([100.0] * 10, [100.0] + [102.0] * 9),
        MSFT=([100.0] * 10, [100.0] * 10),
    )

    state = run(Scripted({DAYS[0]: {"AAPL": 0.98, "MSFT": 0.01}}), market, DAYS[0], DAYS[1], config)

    # 98 AAPL à 102 + 1 MSFT à 100 + 2 de frais = 10 098 > 10 000 ;
    # alpha = 9 998 / 10 096 : AAPL 97, MSFT 0 (ni exécuté ni facturé).
    assert [(t.symbol, t.qty, t.fees) for t in state.trades] == [("AAPL", 97, 1.0)]
    assert state.cash == 10_000.0 - 97 * 102.0 - 1.0
    assert state.events == ()


def test_order_cancelled_without_open() -> None:
    gap = [d for d in DAYS if d != DAYS[1]]
    market = make_market({"AAPL": flat_bars(gap), BENCHMARK: flat_bars(DAYS)})

    state = run(Scripted({DAYS[0]: {"AAPL": 0.5}}), market, DAYS[0], DAYS[3], CONFIG)

    assert state.trades == ()
    assert state.events == (Event(DAYS[1], "order_cancelled", "AAPL", None),)
    assert state.positions == ()
    assert state.cash == 10_000.0
    state.to_file()


def test_sell_capped_to_held() -> None:
    market = _market(AAPL=[100.0] * 10)
    held = dataclasses.replace(
        _holding(DAYS[0], 0.0, (Position("AAPL", 10, 100.0, 100.0),)),
        pending_orders=(PendingOrder(DAYS[0], "AAPL", "SELL", 20, "exit"),),
    )

    state = run(Idle(), market, None, DAYS[2], NO_COSTS, held)

    assert state.trades == (Trade(DAYS[1], "AAPL", "SELL", 10, 100.0, 0.0, "exit", 0.0),)
    assert state.positions == ()
    assert state.cash == 1000.0


def test_avg_cost_and_realized_pnl_sequence() -> None:
    config = NO_COSTS.model_copy(update={"commission_fixed": 1.0})
    opens = [100.0, 100.0, 110.0, 120.0, 130.0] + [100.0] * 5
    market = _priced(AAPL=([100.0] * 10, opens))
    plan = {
        DAYS[0]: {"AAPL": 0.1},  # 10 achetées à 100
        DAYS[1]: {"AAPL": 0.201},  # floor(0,201 * 9 999 / 100) = 20 : 10 achetées à 110
        DAYS[2]: {"AAPL": 0.051},  # floor(0,051 * 9 898 / 100) = 5 : 15 vendues à 120
        DAYS[3]: {},  # 5 vendues à 130
    }

    state = run(Scripted(plan), market, DAYS[0], DAYS[4], config)

    assert [(t.side, t.qty, t.price, t.realized_pnl) for t in state.trades] == [
        ("BUY", 10, 100.0, None),
        ("BUY", 10, 110.0, None),
        ("SELL", 15, 120.0, round((120.0 - 105.0) * 15 - 1.0, 2)),
        ("SELL", 5, 130.0, round((130.0 - 105.0) * 5 - 1.0, 2)),
    ]
    assert state.positions == ()
    assert state.cash == 10_000.0 - 1001 - 1101 + 1799 + 649


def test_avg_cost_unchanged_by_partial_sale() -> None:
    config = NO_COSTS.model_copy(update={"commission_fixed": 1.0})
    opens = [100.0, 100.0, 110.0, 120.0] + [100.0] * 6
    market = _priced(AAPL=([100.0] * 10, opens))
    plan = {DAYS[0]: {"AAPL": 0.1}, DAYS[1]: {"AAPL": 0.201}, DAYS[2]: {"AAPL": 0.051}}

    state = run(Scripted(plan), market, DAYS[0], DAYS[3], config)

    assert state.positions == (Position("AAPL", 5, 105.0, 100.0),)


def test_buy_and_hold_no_dividend_exact() -> None:
    closes = [100.0, 103.0, 101.5, 99.0, 104.25, 107.0, 106.0, 108.5, 110.0, 111.75]
    opens = [100.0, 99.5, 102.0, 101.0, 99.5, 104.0, 107.5, 106.0, 108.0, 110.5]
    market = _priced(AAPL=(closes, opens))
    capital = NO_COSTS.initial_capital

    state = run(Scripted({DAYS[0]: {"AAPL": 1.0}}), market, DAYS[0], DAYS[-1], NO_COSTS)

    qty = int(capital // closes[0])
    assert opens[1] <= closes[0]
    assert [(t.qty, t.price) for t in state.trades] == [(qty, opens[1])]
    expected = capital - qty * opens[1] + qty * closes[-1]
    assert abs(state.equity_curve[-1][1] - expected) <= 1e-9


def test_sale_never_makes_cash_negative() -> None:
    """R11 : une vente dont les frais dépassent le produit est annulée (pas de cash négatif)."""
    config = NO_COSTS.model_copy(update={"commission_fixed": 5.0})
    market = _market(PENNY=[1.0] * 10)
    held = _holding(DAYS[0], 0.0, (Position("PENNY", 2, 1.0, 1.0),))

    state = run(Scripted({DAYS[1]: {}}), market, None, DAYS[2], config, held)

    assert state.trades == ()
    assert state.events == (Event(DAYS[2], "order_cancelled", "PENNY", None),)
    assert state.positions == (Position("PENNY", 2, 1.0, 1.0),)
    assert state.cash == 0.0


# --- T16 : dividendes (R12) -------------------------------------------------------------------


def _with_dividend(
    days: list[date], closes: list[float], factors: list[float]
) -> list[tuple[date, float, float, float, float, float, int]]:
    """Barres dont `adj_close = close * f` (facteur d'ajustement `f` par ligne)."""
    adj = [c * f for c, f in zip(closes, factors, strict=True)]
    return bars_from_closes(days, closes, adj_closes=adj)


def test_dividend_credited_on_ex_date() -> None:
    # f passe de 0,98 à 1 à DAYS[3] : D = close(DAYS[2]) * (1 - 0,98 / 1) = 2 $ par action.
    aapl = _with_dividend(DAYS, [100.0] * 10, [0.98] * 3 + [1.0] * 7)
    market = make_market({"AAPL": aapl, "MSFT": flat_bars(DAYS, 10.0), BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[0], 0.0, (Position("AAPL", 10, 100.0, 100.0),))
    # Décision à DAYS[2] : 1 MSFT (10 $), AAPL inchangé (écart 1 % < min_rebalance) ; seul le
    # dividende crédité avant l'exécution le paie.
    strategy = Scripted({DAYS[2]: {"AAPL": 0.99, "MSFT": 0.01}})

    state = run(strategy, market, None, DAYS[4], NO_COSTS, held)

    assert state.events == (Event(DAYS[3], "dividend", "AAPL", round(10 * 100.0 * (1 - 0.98), 2)),)
    assert state.events[0].value == 20.0
    assert [(t.date, t.symbol, t.qty) for t in state.trades] == [(DAYS[3], "MSFT", 1)]
    assert state.cash == 10.0
    curve = {row[0]: row[1:] for row in state.equity_curve}
    assert curve[DAYS[2]] == (1000.0, 0.0)
    assert curve[DAYS[3]] == (1020.0, 10.0)
    state.to_file()


def test_dividend_only_for_positions_held_at_previous_close() -> None:
    aapl = _with_dividend(DAYS, [100.0] * 10, [0.98] * 3 + [1.0] * 7)
    msft = _with_dividend(DAYS, [50.0] * 10, [0.96] * 3 + [1.0] * 7)
    market = make_market({"AAPL": aapl, "MSFT": msft, BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[0], 5000.0, (Position("MSFT", 100, 50.0, 50.0),))
    # Décision à DAYS[2] : achat d'AAPL et vente de MSFT, exécutés à l'ouverture de DAYS[3]
    # (date ex des deux). AAPL n'était pas détenu la veille : pas de dividende ; MSFT l'était :
    # dividende de 100 * 50 * (1 - 0,96) = 200 $, même s'il est vendu à l'ouverture.
    strategy = Scripted({DAYS[2]: {"AAPL": 0.4}})

    state = run(strategy, market, None, DAYS[4], NO_COSTS, held)

    assert state.events == (Event(DAYS[3], "dividend", "MSFT", round(100 * 50.0 * (1 - 0.96), 2)),)
    assert [(t.symbol, t.side) for t in state.trades] == [("MSFT", "SELL"), ("AAPL", "BUY")]


def test_rounding_noise_is_not_dividend() -> None:
    # 1 - f(t-1) / f(t) = 1 - 0,9997 = 3e-4 < 5e-4 : bruit d'arrondi, pas un dividende.
    aapl = _with_dividend(DAYS, [100.0] * 10, [0.9997] * 3 + [1.0] * 7)
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[0], 0.0, (Position("AAPL", 1000, 100.0, 100.0),))

    state = run(Idle(), market, None, DAYS[-1], NO_COSTS, held)

    assert state.events == ()
    assert state.cash == 0.0


def test_zero_amount_dividend_ignored() -> None:
    # Détecté (1e-3 > 5e-4) mais 1 action * 0,001 $ arrondi au centime = 0 : ni crédit ni événement.
    penny = _with_dividend(DAYS, [1.0] * 10, [0.999] * 3 + [1.0] * 7)
    market = make_market({"PENNY": penny, BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[0], 0.0, (Position("PENNY", 1, 1.0, 1.0),))

    state = run(Idle(), market, None, DAYS[-1], NO_COSTS, held)

    assert state.events == ()
    assert state.cash == 0.0


def test_dividend_uses_previous_symbol_row_across_gap() -> None:
    # AAPL sans barre à DAYS[2] et DAYS[3] ; date ex DAYS[4] : la ligne précédente est DAYS[1].
    days = [d for i, d in enumerate(DAYS) if i not in (2, 3)]
    closes = [100.0, 100.0, 110.0, 110.0, 110.0, 110.0, 110.0, 110.0]
    aapl = _with_dividend(days, closes, [0.98, 0.98] + [1.0] * 6)
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[0], 0.0, (Position("AAPL", 10, 100.0, 100.0),))

    state = run(Idle(), market, None, DAYS[5], NO_COSTS, held)

    # D = close(DAYS[1]) * (1 - 0,98 / 1) = 2 $ : 20 $ pour 10 actions.
    assert state.events == (Event(DAYS[4], "dividend", "AAPL", round(10 * 100.0 * (1 - 0.98), 2)),)
    assert state.cash == 20.0


def test_dividend_with_previous_row_before_simulation() -> None:
    """La ligne précédente de la première séance simulée est antérieure au départ."""
    aapl = _with_dividend(DAYS, [100.0] * 10, [0.98] * 5 + [1.0] * 5)
    market = make_market({"AAPL": aapl, BENCHMARK: flat_bars(DAYS)})
    held = _holding(DAYS[4], 0.0, (Position("AAPL", 10, 100.0, 100.0),))

    state = run(Idle(), market, None, DAYS[6], NO_COSTS, held)

    assert state.events == (Event(DAYS[5], "dividend", "AAPL", 20.0),)


# --- F04 A7 (F07 T6) : observateur de décision ------------------------------------------------


@dataclass
class Recorder:
    """Observateur qui enregistre `(ctx, résultat, ordres)` de chaque séance."""

    calls: list[tuple[DecisionContext, TargetWeights | None, tuple[PendingOrder, ...]]] = field(
        default_factory=list
    )

    def __call__(
        self, ctx: DecisionContext, result: TargetWeights | None, orders: tuple[PendingOrder, ...]
    ) -> None:
        self.calls.append((ctx, result, orders))


def test_observer_called_each_session() -> None:
    recorder = Recorder()
    strategy = Idle()

    run(strategy, _market(AAPL=[100.0] * 10), DAYS[0], DAYS[-1], CONFIG, on_decision=recorder)

    assert [ctx.date for ctx, _, _ in recorder.calls] == DAYS
    assert [ctx for ctx, _, _ in recorder.calls] == strategy.seen  # le contexte passé à decide
    assert all(result is None and orders == () for _, result, orders in recorder.calls)


def test_observer_called_for_resumed_sessions_only() -> None:
    market = _market(AAPL=[100.0] * 10)
    first = run(Idle(), market, DAYS[0], DAYS[4], CONFIG)
    recorder = Recorder()

    run(Idle(), market, None, DAYS[-1], CONFIG, first, on_decision=recorder)

    assert [ctx.date for ctx, _, _ in recorder.calls] == DAYS[5:]


def test_observer_not_called_when_already_up_to_date() -> None:
    market = _market(AAPL=[100.0] * 10)
    state = run(Idle(), market, DAYS[0], DAYS[-1], CONFIG)
    recorder = Recorder()

    assert run(Idle(), market, None, DAYS[-1], CONFIG, state, on_decision=recorder) == state
    assert recorder.calls == []


def test_observer_receives_result_and_orders() -> None:
    market = _market(AAPL=[100.0] * 10)
    target = TargetWeights({"AAPL": 0.5}, {"AAPL": "signal p=0.6100"})
    recorder = Recorder()

    state = run(DecideOn(DAYS[-1], target), market, DAYS[0], DAYS[-1], CONFIG, on_decision=recorder)

    *before, (ctx, result, orders) = recorder.calls
    assert all(r is None and o == () for _, r, o in before)
    assert ctx.date == DAYS[-1]
    assert result is target
    assert orders == state.pending_orders
    assert _summary(orders) == [("AAPL", "BUY", 50)]
    assert orders[0].reason == "signal p=0.6100"


def test_observer_sees_orders_of_each_session() -> None:
    """Les ordres reçus à `t` sont ceux décidés à `t`, exécutés à `t+1` (P1)."""
    market = _priced(AAPL=([100.0] * 10, [100.0] * 10))
    recorder = Recorder()

    state = run(
        Scripted({DAYS[0]: {"AAPL": 0.4}, DAYS[2]: {}}),
        market, DAYS[0], DAYS[3], NO_COSTS, on_decision=recorder,
    )  # fmt: skip

    summaries = [_summary(orders) for _, _, orders in recorder.calls]
    assert summaries == [[("AAPL", "BUY", 40)], [], [("AAPL", "SELL", 40)], []]
    assert [(t.date, t.side) for t in state.trades] == [(DAYS[1], "BUY"), (DAYS[3], "SELL")]


def test_observer_does_not_change_result() -> None:
    market = _priced(AAPL=([100.0 + i for i in range(10)], [100.5 + i for i in range(10)]))
    plan = {DAYS[0]: {"AAPL": 0.4}, DAYS[3]: {"AAPL": 0.9}, DAYS[6]: {}, DAYS[8]: {"AAPL": 0.2}}

    plain = run(Scripted(plan), market, DAYS[0], DAYS[-1], CONFIG)
    observed = run(Scripted(plan), market, DAYS[0], DAYS[-1], CONFIG, on_decision=Recorder())

    assert observed == plain


def test_observer_exception_propagates() -> None:
    def failing(*_: object) -> None:
        raise RuntimeError("observateur en échec")

    with pytest.raises(RuntimeError, match="observateur en échec"):
        run(Idle(), _market(AAPL=[100.0] * 10), DAYS[0], DAYS[-1], CONFIG, on_decision=failing)
