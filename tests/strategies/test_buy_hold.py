"""Baselines `buy_hold` et `buy_hold_spy` (F05 R5, R6) : décisions sur des contextes construits,
puis dans le moteur (`engine.run`) sur `baseline_market`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date

from market_fixtures import (
    BASELINE_DAYS,
    BASELINE_EX_DATE,
    BASELINE_LATE,
    BENCHMARK,
    baseline_market,
    flat_bars,
    make_market,
    sessions,
)
from tradinghelper.backtest.engine import run
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.strategies import build
from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights
from tradinghelper.strategies.buy_hold import BuyHold, BuyHoldBenchmark

DAYS = sessions(date(2024, 1, 2), 5)

# MSFT n'a pas de barre à DAYS[0] (cotée plus tard) ; le benchmark n'a pas de barre à DAYS[3].
MARKET = make_market(
    {
        "AAPL": flat_bars(DAYS),
        "MSFT": flat_bars(DAYS[1:]),
        "NVDA": flat_bars(DAYS),
        BENCHMARK: [bar for bar in flat_bars(DAYS) if bar[0] != DAYS[3]],
    },
    universe=["AAPL", "MSFT", "NVDA"],
)

# Aucun candidat coté à DAYS[0] : seul le benchmark a une barre ce jour-là.
NO_QUOTE = make_market({"AAPL": flat_bars(DAYS[1:]), BENCHMARK: flat_bars(DAYS)}, universe=["AAPL"])


def _ctx(
    day_index: int, positions: Mapping[str, int] | None = None, market: object = MARKET
) -> DecisionContext:
    day = DAYS[day_index]
    data = MARKET if market is MARKET else NO_QUOTE
    return DecisionContext(
        date=day, data=data.view(day), cash=10_000.0, positions=positions or {}, weights={},
        equity=10_000.0,
    )  # fmt: skip


# --- buy_hold (R5) -------------------------------------------------------------------------------


def test_identity_and_protocol() -> None:
    strategy: Strategy = BuyHold("buy_hold")

    assert isinstance(strategy, Strategy)
    assert (strategy.id, strategy.seed) == ("buy_hold", None)
    assert strategy.fit(MARKET.view(DAYS[2]), DAYS[2]) is None


def test_empty_portfolio_equal_weights_on_quoted() -> None:
    decision = BuyHold("buy_hold").decide(_ctx(1))

    symbols = ["AAPL", "MSFT", "NVDA"]
    expected = TargetWeights(dict.fromkeys(symbols, 1 / 3), dict.fromkeys(symbols, "buy_hold"))
    assert decision == expected


def test_unquoted_candidate_skipped_on_first_day() -> None:
    """MSFT n'est pas cotée à DAYS[0] : `1/(N-1)` sur les autres (spec, critère `buy_hold`)."""
    decision = BuyHold("buy_hold").decide(_ctx(0))

    assert decision is not None
    assert dict(decision.weights) == {"AAPL": 0.5, "NVDA": 0.5}


def test_none_once_invested() -> None:
    strategy = BuyHold("buy_hold")

    assert strategy.decide(_ctx(2, {"AAPL": 10})) is None
    assert strategy.decide(_ctx(2, {"AAPL": 10, "MSFT": 3, "NVDA": 1})) is None


def test_no_quoted_candidate_returns_none() -> None:
    assert BuyHold("buy_hold").decide(_ctx(0, market=NO_QUOTE)) is None


def test_benchmark_excluded() -> None:
    decision = BuyHold("buy_hold").decide(_ctx(1))

    assert decision is not None
    assert BENCHMARK not in decision.weights


def test_benchmark_or_foreign_position_does_not_count_as_invested() -> None:
    """`H(t)` ne contient que des candidats : une position hors univers (liquidée par le moteur)
    ou sur le benchmark laisse le portefeuille « vide » pour `buy_hold` (spec, décision Q7)."""
    decision = BuyHold("buy_hold").decide(_ctx(1, {BENCHMARK: 4, "OLD": 2}))

    assert decision is not None
    assert set(decision.weights) == {"AAPL", "MSFT", "NVDA"}


def test_reason_buy_hold() -> None:
    decision = BuyHold("buy_hold").decide(_ctx(1))

    assert decision is not None
    assert set(decision.reasons.values()) == {"buy_hold"}


# --- buy_hold_spy (R6) ---------------------------------------------------------------------------


def test_spy_identity_and_protocol() -> None:
    strategy: Strategy = BuyHoldBenchmark("buy_hold_spy")

    assert isinstance(strategy, Strategy)
    assert (strategy.id, strategy.seed) == ("buy_hold_spy", None)


def test_spy_full_weight_when_empty() -> None:
    decision = BuyHoldBenchmark("buy_hold_spy").decide(_ctx(1))

    assert decision == TargetWeights({BENCHMARK: 1.0}, {BENCHMARK: "buy_hold"})


def test_spy_none_when_benchmark_not_quoted() -> None:
    assert BuyHoldBenchmark("buy_hold_spy").decide(_ctx(3)) is None


def test_spy_none_when_any_position_held() -> None:
    strategy = BuyHoldBenchmark("buy_hold_spy")

    assert strategy.decide(_ctx(1, {BENCHMARK: 10})) is None
    assert strategy.decide(_ctx(1, {"OLD": 1})) is None  # toute position, même hors univers
    assert strategy.decide(_ctx(1, {BENCHMARK: 0})) is not None  # quantité nulle : vide


# --- Dans le moteur (T15) -------------------------------------------------------------------------

ENGINE_CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0
)
ENGINE_MARKET = baseline_market()
BASELINE_ENTRIES = (
    StrategyEntry(id="buy_hold", type="buy_hold"),
    StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42}),
    StrategyEntry(id="sma_cross", type="sma_cross"),
)


@dataclass
class Recorder:
    """Délègue à une stratégie et enregistre ses décisions (date, décision, poids courants)."""

    inner: Strategy
    log: list[tuple[date, TargetWeights | None, dict[str, float]]] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.inner.id

    @property
    def seed(self) -> int | None:
        return self.inner.seed

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        decision = self.inner.decide(ctx)
        self.log.append((ctx.date, decision, dict(ctx.weights)))
        return decision


def _run(strategy: Strategy) -> PortfolioState:
    return run(strategy, ENGINE_MARKET, BASELINE_DAYS[0], BASELINE_DAYS[-1], ENGINE_CONFIG)


def test_missing_first_day_ticker_never_bought() -> None:
    recorder = Recorder(BuyHold("buy_hold"))
    state = _run(recorder)

    first_date, first_decision, _ = recorder.log[0]
    assert first_date == BASELINE_DAYS[0]
    assert first_decision is not None
    assert dict(first_decision.weights) == {"AAA": 0.5, "BBB": 0.5}  # 1/(N-1)
    assert {t.symbol for t in state.trades} == {"AAA", "BBB"}
    assert all(t.side == "BUY" and t.date == BASELINE_DAYS[1] for t in state.trades)
    assert BASELINE_LATE not in {p.symbol for p in state.positions}


def test_none_once_invested_despite_drift() -> None:
    recorder = Recorder(BuyHold("buy_hold"))
    _run(recorder)

    later = recorder.log[1:]
    assert len(later) == len(BASELINE_DAYS) - 1
    assert all(decision is None for _, decision, _ in later)
    # Les poids ont dérivé loin de l'équipondération, sans rééquilibrage.
    drift = max(abs(w["AAA"] - w["BBB"]) for _, _, w in later[1:])
    assert drift > 0.1


def test_dividend_kept_in_cash() -> None:
    state = _run(BuyHold("buy_hold"))

    dividends = [e for e in state.events if e.type == "dividend"]
    assert [(e.date, e.symbol) for e in dividends] == [(BASELINE_EX_DATE, "AAA")]
    assert dividends[0].value is not None
    assert dividends[0].value > 0
    curve = {day: cash for day, _, cash in state.equity_curve}
    eve = BASELINE_DAYS[BASELINE_DAYS.index(BASELINE_EX_DATE) - 1]
    assert curve[BASELINE_EX_DATE] == round(curve[eve] + dividends[0].value, 2)
    assert curve[BASELINE_DAYS[-1]] == curve[BASELINE_EX_DATE]  # reste en cash
    assert all(t.date == BASELINE_DAYS[1] for t in state.trades)  # aucun réinvestissement


def test_no_other_baseline_holds_benchmark() -> None:
    states = {entry.id: _run(build(entry)) for entry in BASELINE_ENTRIES}

    spy = states.pop("buy_hold_spy")
    assert {t.symbol for t in spy.trades} == {BENCHMARK}
    assert [p.symbol for p in spy.positions] == [BENCHMARK]
    for strategy_id, state in states.items():
        assert state.trades, strategy_id
        assert BENCHMARK not in {t.symbol for t in state.trades}, strategy_id
        assert BENCHMARK not in {p.symbol for p in state.positions}, strategy_id
