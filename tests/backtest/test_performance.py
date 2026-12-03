"""F04 R21 (P6) : budget de performance du moteur — 20 tickers + benchmark x 2 520 séances,
stratégie qui rééquilibre chaque séance, en moins de 2 s (1 s visé en local)."""

from __future__ import annotations

import time
from datetime import date

import numpy as np

from market_fixtures import BENCHMARK, sessions, synthetic_market
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketDataView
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


def test_run_21_symbols_2520_sessions_under_2s() -> None:
    days = sessions(date(2016, 1, 4), 2520)
    market = synthetic_market(list(SYMBOLS), days, seed=0)
    config = BacktestConfig(
        initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0,
        min_rebalance=0.0,
    )  # fmt: skip
    calendar = NyseCalendar()
    calendar.sessions(days[0], days[-1])  # calendrier construit hors mesure (cache de processus)

    started = time.perf_counter()
    state = run(RandomRebalance(), market, days[0], days[-1], config, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(market.symbols) == 21
    assert BENCHMARK in market.symbols
    assert len(state.equity_curve) == 2520
    assert len(state.trades) > 5_000  # l'exécution est bien sollicitée
    assert elapsed < MAX_RUN_SECONDS, f"run : {elapsed:.2f} s (budget {MAX_RUN_SECONDS} s)"
