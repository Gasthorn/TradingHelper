"""Tests de `strategies/base.py` (F04 — R3, R4, R5)."""

from __future__ import annotations

import dataclasses
import inspect
import math
from datetime import date
from typing import Any

import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
from tradinghelper.data.market import MarketData, MarketDataView
from tradinghelper.strategies.base import (
    DecisionContext,
    InvalidTargetWeights,
    Strategy,
    TargetWeights,
    validate_weights,
)

TRADABLE = frozenset({"AAPL", "MSFT", "SPY"})


# --- TargetWeights et validate_weights (T8 — R5) -------------------------------------------------


def test_valid_weights_accepted() -> None:
    validate_weights(TargetWeights({"AAPL": 0.5, "MSFT": 0.3}), TRADABLE)
    validate_weights(TargetWeights({}), TRADABLE)  # tout en cash
    validate_weights(TargetWeights({"SPY": 1.0}), TRADABLE)  # benchmark négociable


INVALID_WEIGHTS: dict[str, dict[str, float]] = {
    "negative": {"AAPL": -0.1},
    "nan": {"AAPL": math.nan},
    "inf": {"AAPL": math.inf},
    "sum_gt_1": {"AAPL": 0.6, "MSFT": 0.5},
    "unknown_symbol": {"TSLA": 0.1},
}


@pytest.mark.parametrize("weights", list(INVALID_WEIGHTS.values()), ids=list(INVALID_WEIGHTS))
def test_invalid_weights(weights: dict[str, float]) -> None:
    with pytest.raises(InvalidTargetWeights):
        validate_weights(TargetWeights(weights), TRADABLE)


def test_invalid_weights_message_names_symbol() -> None:
    with pytest.raises(InvalidTargetWeights, match="TSLA"):
        validate_weights(TargetWeights({"TSLA": 0.1}), TRADABLE)


def test_invalid_target_weights_is_value_error() -> None:
    assert issubclass(InvalidTargetWeights, ValueError)


def test_sum_equal_one_plus_tolerance_accepted() -> None:
    validate_weights(TargetWeights({"AAPL": 0.5, "MSFT": 0.5 + 1e-10}), TRADABLE)
    with pytest.raises(InvalidTargetWeights):
        validate_weights(TargetWeights({"AAPL": 0.5, "MSFT": 0.5 + 1e-8}), TRADABLE)


def test_weights_immutable() -> None:
    source = {"AAPL": 0.5}
    reasons = {"AAPL": "signal p=0.67"}
    target = TargetWeights(source, reasons)

    source["AAPL"] = 0.9
    source["MSFT"] = 0.1
    reasons["AAPL"] = "autre"

    assert dict(target.weights) == {"AAPL": 0.5}
    assert dict(target.reasons) == {"AAPL": "signal p=0.67"}
    with pytest.raises(TypeError):
        target.weights["AAPL"] = 0.1  # type: ignore[index]
    with pytest.raises(AttributeError):
        target.weights = {}  # type: ignore[misc]


def test_reasons_optional() -> None:
    target = TargetWeights({"AAPL": 0.5})

    assert dict(target.reasons) == {}


def test_weights_are_floats() -> None:
    target = TargetWeights({"AAPL": 1})

    assert isinstance(target.weights["AAPL"], float)


def test_target_weights_equality() -> None:
    assert TargetWeights({"AAPL": 0.5}) == TargetWeights({"AAPL": 0.5})
    assert TargetWeights({"AAPL": 0.5}) != TargetWeights({"AAPL": 0.5}, {"AAPL": "x"})


# --- DecisionContext et protocole Strategy (T9 — R3, R4) -----------------------------------------

DAYS = sessions(date(2026, 11, 2), 5)


def _context(**changes: Any) -> DecisionContext:
    market = make_market({"AAPL": flat_bars(DAYS), BENCHMARK: flat_bars(DAYS)})
    values: dict[str, Any] = {
        "date": DAYS[2],
        "data": market.view(DAYS[2]),
        "cash": 5000.0,
        "positions": {"AAPL": 50},
        "weights": {"AAPL": 0.5},
        "equity": 10000.0,
    }
    values.update(changes)
    return DecisionContext(**values)


def test_context_has_exactly_six_attributes() -> None:
    context = _context()

    assert [f.name for f in dataclasses.fields(context)] == [
        "date", "data", "cash", "positions", "weights", "equity",
    ]  # fmt: skip
    assert DecisionContext.__slots__ == ("date", "data", "cash", "positions", "weights", "equity")
    assert not hasattr(context, "__dict__")


def test_context_exposes_no_labels_nor_full_data() -> None:
    """F03 R7 : aucun label ; P1 : aucune référence à des données non tronquées."""
    context = _context()

    names = [f.name for f in dataclasses.fields(context)]
    assert not [n for n in names if n.startswith(("label", "dir_", "target", "future"))]
    for name in names:
        assert not isinstance(getattr(context, name), MarketData)
    assert isinstance(context.data, MarketDataView)
    assert context.data.until == context.date


def test_context_rejects_view_beyond_date() -> None:
    market = make_market({"AAPL": flat_bars(DAYS), BENCHMARK: flat_bars(DAYS)})

    with pytest.raises(ValueError, match="vue"):
        _context(data=market.view(DAYS[3]))
    with pytest.raises(TypeError, match="MarketDataView"):
        _context(data=market)


def test_context_frozen() -> None:
    context = _context()

    with pytest.raises(dataclasses.FrozenInstanceError):
        context.cash = 0.0  # type: ignore[misc]


def test_context_mappings_are_read_only_copies() -> None:
    positions = {"AAPL": 50}
    weights = {"AAPL": 0.5}
    context = _context(positions=positions, weights=weights)

    positions["AAPL"] = 1
    weights["MSFT"] = 0.1

    assert dict(context.positions) == {"AAPL": 50}
    assert dict(context.weights) == {"AAPL": 0.5}
    with pytest.raises(TypeError):
        context.positions["AAPL"] = 0  # type: ignore[index]


class _MinimalStrategy:
    id = "minimal"
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return None


def test_minimal_strategy_satisfies_protocol() -> None:
    strategy: Strategy = _MinimalStrategy()

    assert isinstance(strategy, Strategy)
    assert strategy.decide(_context()) is None


@dataclasses.dataclass(frozen=True)
class _FrozenStrategy:
    id: str
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return None


def test_protocol_identity_members_are_read_only() -> None:
    """F05 (plan, décision 6) : `id` et `seed` sont des propriétés en lecture seule du protocole,
    pour qu'une stratégie figée (baselines sans état, R9) le satisfasse."""
    assert isinstance(inspect.getattr_static(Strategy, "id"), property)
    assert isinstance(inspect.getattr_static(Strategy, "seed"), property)


def test_frozen_strategy_satisfies_protocol() -> None:
    strategy: Strategy = _FrozenStrategy("frozen", seed=3)

    assert isinstance(strategy, Strategy)
    assert (strategy.id, strategy.seed) == ("frozen", 3)


def test_incomplete_strategy_does_not_satisfy_protocol() -> None:
    class NoDecide:
        id = "x"
        seed = None

        def fit(self, history: MarketDataView, until: date) -> None:
            return None

    assert not isinstance(NoDecide(), Strategy)
