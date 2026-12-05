"""Classement d'une stratégie dans la distribution des random traders (F05 R17, T5)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradinghelper.backtest.ranking import (
    HIGHER_IS_BETTER,
    PERCENTILES,
    percentile_summary,
    random_percentile,
)
from tradinghelper.schemas import Metrics, PercentileSummary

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


# --- T6 : percentiles de la distribution (R14) ------------------------------------------------


def _as_list(summary: PercentileSummary) -> list[float | None]:
    return [summary.p5, summary.p25, summary.p50, summary.p75, summary.p95]


def test_percentiles_constant() -> None:
    assert PERCENTILES == (5, 25, 50, 75, 95)


def test_percentile_summary_equals_numpy() -> None:
    values = [0.3, -0.1, 0.7, 0.2, 0.25, 1.4, 0.05, 0.9, -0.4, 0.6, 0.33]

    summary = percentile_summary(values)

    expected = np.percentile(np.array(values), PERCENTILES, method="linear")
    assert _as_list(summary) == [float(x) for x in expected]


def test_percentile_summary_reference_values() -> None:
    """Interpolation linéaire à la main sur [0, 10, 20, 30, 40] : rang = p/100 * 4."""
    summary = percentile_summary([40.0, 0.0, 20.0, 10.0, 30.0])

    assert _as_list(summary) == pytest.approx([2.0, 10.0, 20.0, 30.0, 38.0], abs=1e-12)


def test_percentile_summary_ignores_none() -> None:
    assert percentile_summary([None, 1.0, None, 3.0]) == percentile_summary([1.0, 3.0])


def test_percentile_summary_all_none() -> None:
    assert _as_list(percentile_summary([None, None])) == [None] * 5
    assert _as_list(percentile_summary([])) == [None] * 5


def test_percentile_summary_single_value() -> None:
    assert _as_list(percentile_summary([0.42])) == [0.42] * 5


def test_percentile_summary_integers_give_floats() -> None:
    """`max_drawdown_duration` est entier : les percentiles interpolés restent des flottants."""
    summary = percentile_summary([3, 8])

    assert summary.p50 == 5.5
    assert all(isinstance(x, float) for x in _as_list(summary))


# Bornes réalistes pour des métriques : au-delà, l'interpolation de numpy peut déborder.
realistic = st.floats(min_value=-1e9, max_value=1e9, allow_nan=False)


@given(st.lists(st.one_of(st.none(), realistic), max_size=40))
def test_percentile_summary_is_valid_contract(values: list[float | None]) -> None:
    """Toujours un `PercentileSummary` valide (croissant, tout ou rien), sans `NaN`."""
    summary = percentile_summary(values)

    known = [x for x in _as_list(summary) if x is not None]
    assert len(known) in (0, 5)
    assert all(math.isfinite(x) for x in known)
