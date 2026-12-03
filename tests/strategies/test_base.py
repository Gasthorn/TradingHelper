"""Tests de `strategies/base.py` (F04 — R3, R4, R5)."""

from __future__ import annotations

import math

import pytest

from tradinghelper.strategies.base import InvalidTargetWeights, TargetWeights, validate_weights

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
