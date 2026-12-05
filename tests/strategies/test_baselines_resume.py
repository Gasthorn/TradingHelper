"""Baselines sans état (F05 R9) : reprise == run en une fois (P2), instance neuve à chaque séance,
`random_s42` reproductible (R7)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from market_fixtures import BASELINE_DAYS, BASELINE_EX_DATE, baseline_market
from tradinghelper.backtest.engine import run
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.schemas import PortfolioFile
from tradinghelper.strategies import build
from tradinghelper.strategies.base import DecisionContext, TargetWeights

CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0
)
MARKET = baseline_market()
START, END = BASELINE_DAYS[0], BASELINE_DAYS[-1]

ENTRIES = {
    "buy_hold": StrategyEntry(id="buy_hold", type="buy_hold"),
    "buy_hold_spy": StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    "random_trader": StrategyEntry(
        id="random_s42", type="random_trader", params={"seed": 42, "p_trade": 0.2}
    ),
    "sma_cross": StrategyEntry(id="sma_cross", type="sma_cross"),
}

_FULL: dict[str, PortfolioState] = {}


def _full(kind: str) -> PortfolioState:
    if kind not in _FULL:
        _FULL[kind] = run(build(ENTRIES[kind]), MARKET, START, END, CONFIG)
    return _FULL[kind]


def _json_roundtrip(state: PortfolioState) -> PortfolioState:
    file = PortfolioFile.model_validate_json(state.to_file().model_dump_json())
    return PortfolioState.from_file(file)


def _order_eve(kind: str) -> date:
    """Veille du dernier trade du run complet : une coupure là laisse des ordres en attente."""
    last_trade = _full(kind).trades[-1].date
    return BASELINE_DAYS[BASELINE_DAYS.index(last_trade) - 1]


CUTS = {
    "first": lambda kind: BASELINE_DAYS[0],
    "early": lambda kind: BASELINE_DAYS[7],
    "ex_eve": lambda kind: BASELINE_DAYS[BASELINE_DAYS.index(BASELINE_EX_DATE) - 1],
    "bar200": lambda kind: BASELINE_DAYS[199],
    "order_eve": _order_eve,
    "penultimate": lambda kind: BASELINE_DAYS[-2],
}


@pytest.mark.parametrize("cut", sorted(CUTS))
@pytest.mark.parametrize("kind", sorted(ENTRIES))
def test_resume_equals_single_run(kind: str, cut: str) -> None:
    cut_day = CUTS[cut](kind)
    head = run(build(ENTRIES[kind]), MARKET, START, cut_day, CONFIG)
    if cut == "order_eve":
        assert head.pending_orders  # la coupure tombe bien avec des ordres en attente

    resumed = run(build(ENTRIES[kind]), MARKET, None, END, CONFIG, _json_roundtrip(head))

    assert resumed == _full(kind)


@dataclass(frozen=True)
class FreshEachSession:
    """Construit une instance neuve de la baseline à chaque appel de `decide`."""

    entry: StrategyEntry

    @property
    def id(self) -> str:
        return self.entry.id

    @property
    def seed(self) -> int | None:
        return build(self.entry).seed

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return build(self.entry).decide(ctx)


@pytest.mark.parametrize("kind", sorted(ENTRIES))
def test_same_decision_fresh_instance(kind: str) -> None:
    fresh = run(FreshEachSession(ENTRIES[kind]), MARKET, START, END, CONFIG)

    assert fresh == _full(kind)


def test_random_s42_twice_same_curve() -> None:
    entry = StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42})

    first = run(build(entry), MARKET, START, END, CONFIG)
    second = run(build(entry), MARKET, START, END, CONFIG)

    assert first.trades
    assert first.seed == 42
    assert first.equity_curve == second.equity_curve
    assert first.to_file() == second.to_file()
