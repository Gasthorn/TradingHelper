"""F04 T17 : invariants du moteur à chaque séance et déterminisme (R7, R11, R16)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from market_fixtures import (
    BENCHMARK,
    bars_from_closes,
    flat_bars,
    make_market,
    sessions,
    synthetic_market,
)
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig
from tradinghelper.data.market import MarketData
from tradinghelper.schemas import PORTFOLIO_TOLERANCE
from tradinghelper.strategies.base import DecisionContext, TargetWeights

DAYS = sessions(date(2025, 1, 2), 40)


@dataclass
class RandomWeights:
    """Stratégie à poids aléatoires seedés ; enregistre chaque contexte reçu."""

    seed: int | None
    symbols: tuple[str, ...]
    none_rate: float = 0.3
    id: str = "random"
    seen: list[DecisionContext] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._rng = np.random.default_rng(self.seed)

    def fit(self, history: object, until: date) -> None:  # pragma: no cover - non appelé
        raise AssertionError("run n'appelle pas fit")

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        self.seen.append(ctx)
        if self._rng.random() < self.none_rate:
            return None
        count = int(self._rng.integers(0, len(self.symbols) + 1))
        chosen = self._rng.choice(self.symbols, size=count, replace=False)
        if count == 0:
            return TargetWeights({})
        weights = self._rng.dirichlet(np.ones(count)) * self._rng.uniform(0.3, 0.999)
        return TargetWeights({str(s): float(w) for s, w in zip(chosen, weights, strict=True)})


def _random_market(rng: np.random.Generator, symbols: list[str]) -> MarketData:
    """Cours aléatoires, trous, IPO tardives et dividendes (sauts du facteur `adj/close`)."""
    prices = {BENCHMARK: flat_bars(DAYS)}
    for symbol in symbols:
        first = int(rng.integers(0, 10))
        keep = [d for i, d in enumerate(DAYS) if i >= first and (i == first or rng.random() > 0.1)]
        n = len(keep)
        closes = rng.uniform(0.5, 300.0) * np.exp(np.cumsum(rng.normal(0.0, 0.03, n)))
        opens = closes * np.exp(rng.normal(0.0, 0.02, n))
        jumps = np.where(rng.random(n) < 0.08, rng.uniform(0.0, 0.03, n), 0.0)
        factors = np.cumprod(1.0 + jumps) / np.prod(1.0 + jumps)
        prices[symbol] = bars_from_closes(
            keep,
            [float(c) for c in closes],
            opens=[float(o) for o in opens],
            adj_closes=[float(c * f) for c, f in zip(closes, factors, strict=True)],
        )
    return make_market(prices)


def _reference_close(market: MarketData, symbol: str, day: date) -> float:
    closes = market.view(day).column(symbol, "close")
    assert closes.size, f"{symbol} détenu sans clôture de référence à {day}"
    return float(closes[-1])


@settings(max_examples=200, deadline=None)
@given(
    seed=st.integers(0, 2**32 - 1),
    n_symbols=st.integers(1, 4),
    commission_fixed=st.sampled_from([0.0, 1.0, 5.0]),
    commission_pct=st.sampled_from([0.0, 0.001, 0.01]),
    slippage_bps=st.sampled_from([0.0, 5.0, 50.0]),
    min_rebalance=st.sampled_from([0.0, 0.02, 0.1]),
    capital=st.sampled_from([100.0, 10_000.0, 1_000_000.0]),
)
def test_invariants_hold_every_session(
    seed: int,
    n_symbols: int,
    commission_fixed: float,
    commission_pct: float,
    slippage_bps: float,
    min_rebalance: float,
    capital: float,
) -> None:
    rng = np.random.default_rng(seed)
    symbols = ["AAA", "BBB", "CCC", "DDD"][:n_symbols]
    market = _random_market(rng, symbols)
    config = BacktestConfig(
        initial_capital=capital,
        commission_fixed=commission_fixed,
        commission_pct=commission_pct,
        slippage_bps=slippage_bps,
        min_rebalance=min_rebalance,
    )
    strategy = RandomWeights(seed, (*symbols, BENCHMARK))

    state = run(strategy, market, DAYS[0], DAYS[-1], config)

    assert [row[0] for row in state.equity_curve] == DAYS
    assert len(strategy.seen) == len(DAYS)
    for ctx, (day, equity, cash) in zip(strategy.seen, state.equity_curve, strict=True):
        assert ctx.date == day
        assert ctx.cash == cash
        assert ctx.equity == equity
        assert cash >= 0
        assert all(type(qty) is int and qty > 0 for qty in ctx.positions.values())
        invested = sum(
            qty * _reference_close(market, s, day) for s, qty in sorted(ctx.positions.items())
        )
        assert abs(cash + invested - equity) <= PORTFOLIO_TOLERANCE
        assert round(cash, 2) == cash
    assert state.cash == state.equity_curve[-1][2]
    assert all(t.qty > 0 and t.fees >= 0 for t in state.trades)
    state.to_file()  # invariants du contrat §3


@settings(max_examples=50, deadline=None)
@given(seed=st.integers(0, 2**32 - 1), n_symbols=st.integers(1, 4))
def test_observer_does_not_change_result(seed: int, n_symbols: int) -> None:
    """F04 A7 (F07 T6) : un observateur ne change aucun résultat (R16)."""
    symbols = ["AAA", "BBB", "CCC", "DDD"][:n_symbols]
    market = _random_market(np.random.default_rng(seed), symbols)
    config = BacktestConfig(
        initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0
    )
    calls: list[date] = []

    plain = run(RandomWeights(seed, (*symbols, BENCHMARK)), market, DAYS[0], DAYS[-1], config)
    observed = run(
        RandomWeights(seed, (*symbols, BENCHMARK)), market, DAYS[0], DAYS[-1], config,
        on_decision=lambda ctx, _result, _orders: calls.append(ctx.date),
    )  # fmt: skip

    assert observed == plain
    assert calls == DAYS


def test_two_runs_equal() -> None:
    market = synthetic_market(["AAA", "BBB", "CCC"], DAYS, seed=11)
    config = BacktestConfig(
        initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0
    )
    symbols = ("AAA", "BBB", "CCC", BENCHMARK)

    first = run(RandomWeights(5, symbols), market, DAYS[0], DAYS[-1], config)
    second = run(RandomWeights(5, symbols), market, DAYS[0], DAYS[-1], config)

    assert first == second
    assert first.to_file().model_dump_json() == second.to_file().model_dump_json()
    assert first.trades  # le scénario exerce bien l'exécution


def test_seed_copied_from_strategy() -> None:
    market = synthetic_market(["AAA"], DAYS[:5], seed=1)
    config = BacktestConfig(
        initial_capital=10_000.0, commission_fixed=0.0, commission_pct=0.0, slippage_bps=0.0
    )

    for seed in (1234, None):
        state = run(RandomWeights(seed, ("AAA",)), market, DAYS[0], DAYS[4], config)

        assert state.seed == seed
        assert state.to_file().seed == seed
