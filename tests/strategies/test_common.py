"""Fonctions communes aux baselines (F05 T7 — Définitions de la spec, R9)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date

import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
from tradinghelper.data.market import MarketDataView
from tradinghelper.strategies._common import candidates, equal_weights, held, quoted
from tradinghelper.strategies.base import DecisionContext, TargetWeights

DAYS = sessions(date(2024, 1, 2), 5)

# MSFT n'a pas de barre à DAYS[2] (trou de données) ; OLD est chargé hors univers (F07).
MARKET = make_market(
    {
        "MSFT": [bar for bar in flat_bars(DAYS) if bar[0] != DAYS[2]],
        "AAPL": flat_bars(DAYS),
        "NVDA": flat_bars(DAYS),
        "OLD": flat_bars(DAYS),
        BENCHMARK: flat_bars(DAYS),
    },
    universe=["MSFT", "AAPL", "NVDA"],
)


def _ctx(day_index: int, positions: Mapping[str, int] | None = None) -> DecisionContext:
    day = DAYS[day_index]
    return DecisionContext(
        date=day, data=MARKET.view(day), cash=1000.0, positions=positions or {}, weights={},
        equity=1000.0,
    )  # fmt: skip


def test_candidates_exclude_benchmark_sorted() -> None:
    assert candidates(_ctx(0)) == ("AAPL", "MSFT", "NVDA")


def test_held_only_positive_candidates() -> None:
    ctx = _ctx(1, {"NVDA": 3, "AAPL": 0, "OLD": 5, BENCHMARK: 2, "MSFT": 1})

    assert held(ctx) == frozenset({"MSFT", "NVDA"})


def test_held_empty_portfolio() -> None:
    assert held(_ctx(1)) == frozenset()


def test_quoted_requires_bar_at_date() -> None:
    assert quoted(_ctx(2), "AAPL")
    assert not quoted(_ctx(2), "MSFT")  # trou de données
    assert quoted(_ctx(3), "MSFT")
    assert not quoted(_ctx(2), "TSLA")  # symbole inconnu des données


def test_quoted_reads_dates_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """`quoted` se contente des dates, sans construire de barre (budget R11, décision 7)."""
    expected = {
        (day, symbol): symbol in MARKET.symbols and MARKET.bar(symbol, day) is not None
        for day in DAYS
        for symbol in (*MARKET.symbols, "TSLA")
    }

    def forbidden(self: MarketDataView, symbol: str, day: date) -> None:
        raise AssertionError("quoted ne doit pas construire de barre")

    monkeypatch.setattr(MarketDataView, "bar", forbidden)

    for i, day in enumerate(DAYS):
        for symbol in (*MARKET.symbols, "TSLA"):
            assert quoted(_ctx(i), symbol) is expected[day, symbol], (day, symbol)


def test_equal_weights_sum_to_one_sorted() -> None:
    weights = equal_weights(["NVDA", "AAPL", "MSFT"], "test")

    assert list(weights.weights) == ["AAPL", "MSFT", "NVDA"]
    assert all(w == 1 / 3 for w in weights.weights.values())
    assert math.isclose(math.fsum(weights.weights.values()), 1.0)
    assert dict(weights.reasons) == {"AAPL": "test", "MSFT": "test", "NVDA": "test"}


def test_equal_weights_deduplicates() -> None:
    assert equal_weights({"AAPL", "MSFT"}, "x") == equal_weights(["MSFT", "AAPL"], "x")


def test_equal_weights_empty() -> None:
    """Aucun symbole : poids vides (tout en cash), et non `None` (qui ne changerait rien)."""
    assert equal_weights([], "x") == TargetWeights({})
