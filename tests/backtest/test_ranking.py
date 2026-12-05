"""Classement d'une stratégie dans la distribution des random traders (F05 R17, T5)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradinghelper.backtest.ranking import HIGHER_IS_BETTER, random_percentile
from tradinghelper.schemas import Metrics

DISTRIBUTION = [0.1, 0.2, 0.3, 0.4]


def test_above_all_is_1() -> None:
    assert random_percentile(0.5, DISTRIBUTION) == 1.0


def test_below_all_is_0() -> None:
    assert random_percentile(0.0, DISTRIBUTION) == 0.0


def test_strictly_between() -> None:
    assert random_percentile(0.25, DISTRIBUTION) == 0.5


def test_ties_half_weight() -> None:
    # 1 valeur strictement inférieure, 2 égales : (1 + 0,5 * 2) / 4.
    assert random_percentile(0.2, [0.1, 0.2, 0.2, 0.3]) == 0.5
    assert random_percentile(0.2, [0.2, 0.2]) == 0.5


def test_lower_is_better_inverted() -> None:
    assert random_percentile(0.05, DISTRIBUTION, higher_is_better=False) == 1.0
    assert random_percentile(0.5, DISTRIBUTION, higher_is_better=False) == 0.0
    # 1 valeur strictement supérieure (0,4), 1 égale (0,3) : (1 + 0,5) / 4.
    assert random_percentile(0.3, DISTRIBUTION, higher_is_better=False) == 0.375


def test_none_values_ignored() -> None:
    assert random_percentile(0.25, [None, 0.1, None, 0.2, 0.3, 0.4]) == 0.5


@pytest.mark.parametrize(
    ("value", "distribution"),
    [(None, DISTRIBUTION), (0.1, []), (0.1, [None, None])],
    ids=["value_none", "empty", "all_none"],
)
def test_none_or_empty_returns_none(value: float | None, distribution: list[float | None]) -> None:
    assert random_percentile(value, distribution) is None


finite = st.floats(allow_nan=False, allow_infinity=False, width=64)


@given(
    value=finite,
    distribution=st.lists(st.one_of(st.none(), finite), max_size=50),
    higher_is_better=st.booleans(),
)
def test_result_in_unit_interval(
    value: float, distribution: list[float | None], higher_is_better: bool
) -> None:
    result = random_percentile(value, distribution, higher_is_better=higher_is_better)

    if all(x is None for x in distribution):
        assert result is None
    else:
        assert result is not None
        assert 0.0 <= result <= 1.0
        mirrored = random_percentile(value, distribution, higher_is_better=not higher_is_better)
        assert mirrored is not None
        assert math.isclose(result + mirrored, 1.0)


def test_direction_table_matches_spec() -> None:
    """Spec F05, Définitions : 11 métriques classables ; `turnover`, `exposure`, `beta` non."""
    assert dict(HIGHER_IS_BETTER) == {
        "total_return": True, "cagr": True, "sharpe": True, "sortino": True,
        "max_drawdown": True, "calmar": True, "hit_rate": True, "alpha": True,
        "excess_vs_buy_hold": True, "volatility": False, "max_drawdown_duration": False,
    }  # fmt: skip
    assert set(HIGHER_IS_BETTER) <= set(Metrics.model_fields)
    assert not {"turnover", "exposure", "beta"} & set(HIGHER_IS_BETTER)


def test_direction_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        HIGHER_IS_BETTER["turnover"] = True  # type: ignore[index]
