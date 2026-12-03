"""F04 T18 : reprise incrémentale d'un run à partir de l'état sérialisé (R13, R15, P2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.backtest.engine import EngineError, run
from tradinghelper.backtest.state import PortfolioState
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
