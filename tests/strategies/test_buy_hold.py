"""Baselines `buy_hold` et `buy_hold_spy` (F05 R5, R6) : décisions sur des contextes construits."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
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
