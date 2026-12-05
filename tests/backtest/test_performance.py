"""F04 R21 (P6) : budget de performance du moteur — 20 tickers + benchmark x 2 520 séances,
stratégie qui rééquilibre chaque séance, en moins de 2 s (1 s visé en local).

F05 R11 : chaque baseline du registre respecte le même budget sur la même fixture.

Les budgets visent un run normal : sous couverture (`--cov`, qui instrumente chaque ligne), les
tests de budget sont sautés ; la CI les lance dans une étape dédiée, avec `--no-cov` (plan F05,
décision 8)."""

from __future__ import annotations

import sys
import time
from datetime import date

import numpy as np
import pytest

from market_fixtures import BENCHMARK, sessions, synthetic_market
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketDataView
from tradinghelper.strategies import build
from tradinghelper.strategies.base import DecisionContext, TargetWeights

MAX_RUN_SECONDS = 2.0
SYMBOLS = tuple(f"S{i:02d}" for i in range(20))


class RandomRebalance:
    """Nouveaux poids aléatoires seedés à chaque séance (95 % investi) : un ordre par symbole
    presque chaque jour, pire cas pour l'exécution."""

    id = "random_rebalance"
    seed = 0

    def __init__(self) -> None:
        self._rng = np.random.default_rng(self.seed)

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        weights = self._rng.dirichlet(np.ones(len(SYMBOLS))) * 0.95
        return TargetWeights({s: float(w) for s, w in zip(SYMBOLS, weights, strict=True)})


def instrumented() -> bool:
    """Vrai si un traceur (`sys.settrace` : coverage `ctrace`, débogueur) ou l'outil de couverture
    de `sys.monitoring` (coverage `sysmon`) est actif : les durées ne sont pas représentatives."""
    if sys.gettrace() is not None:
        return True
    monitoring = getattr(sys, "monitoring", None)
    return monitoring is not None and monitoring.get_tool(monitoring.COVERAGE_ID) is not None


@pytest.fixture
def uninstrumented() -> None:
    if instrumented():
        pytest.skip("budget mesuré sans couverture : étape CI dédiée (--no-cov)")


def test_instrumented_detects_tracer() -> None:
    previous = sys.gettrace()

    def tracer(*args: object) -> None:
        return None

    sys.settrace(tracer)
    try:
        assert instrumented()
    finally:
        sys.settrace(previous)


def test_instrumented_detects_coverage_tool() -> None:
    monitoring = sys.monitoring
    if monitoring.get_tool(monitoring.COVERAGE_ID) is not None:
        assert instrumented()
        return
    monitoring.use_tool_id(monitoring.COVERAGE_ID, "test")
    try:
        assert instrumented()
    finally:
        monitoring.free_tool_id(monitoring.COVERAGE_ID)


DAYS = sessions(date(2016, 1, 4), 2520)
MARKET = synthetic_market(list(SYMBOLS), DAYS, seed=0)
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0,
    min_rebalance=0.0,
)  # fmt: skip


def _calendar() -> NyseCalendar:
    calendar = NyseCalendar()
    calendar.sessions(DAYS[0], DAYS[-1])  # calendrier construit hors mesure (cache de processus)
    return calendar


@pytest.mark.usefixtures("uninstrumented")
def test_run_21_symbols_2520_sessions_under_2s() -> None:
    days, market, config, calendar = DAYS, MARKET, CONFIG, _calendar()

    started = time.perf_counter()
    state = run(RandomRebalance(), market, days[0], days[-1], config, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(market.symbols) == 21
    assert BENCHMARK in market.symbols
    assert len(state.equity_curve) == 2520
    assert len(state.trades) > 5_000  # l'exécution est bien sollicitée
    assert elapsed < MAX_RUN_SECONDS, f"run : {elapsed:.2f} s (budget {MAX_RUN_SECONDS} s)"


BASELINES = {
    "buy_hold": StrategyEntry(id="buy_hold", type="buy_hold"),
    "buy_hold_spy": StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    "random_s42": StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42}),
    "sma_cross": StrategyEntry(id="sma_cross", type="sma_cross"),
}


@pytest.mark.usefixtures("uninstrumented")
@pytest.mark.parametrize("strategy_id", sorted(BASELINES))
def test_baseline_run_under_2s(strategy_id: str) -> None:
    strategy = build(BASELINES[strategy_id])
    calendar = _calendar()

    started = time.perf_counter()
    state = run(strategy, MARKET, DAYS[0], DAYS[-1], CONFIG, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(state.equity_curve) == 2520
    assert state.trades  # la baseline agit bien sur la fixture
    print(f"{strategy_id} : {elapsed:.3f} s")
    assert elapsed < MAX_RUN_SECONDS, f"{strategy_id} : {elapsed:.2f} s (budget {MAX_RUN_SECONDS})"
