"""F04 : métriques de performance `metrics.compute` (R18, R19).

Les valeurs de référence sont recalculées ici indépendamment, en arithmétique exacte
(`fractions.Fraction`), puis comparées à 1e-9 près.
"""

from __future__ import annotations

import math
from datetime import date
from fractions import Fraction
from itertools import pairwise

import pytest

from market_fixtures import sessions
from tradinghelper.backtest.metrics import Metrics, compute

DAYS = sessions(date(2025, 1, 2), 8)
EQUITY = [10_000.0, 10_200.0, 9_900.0, 10_500.0, 10_400.0, 10_800.0, 10_650.0, 11_100.0]
CASH = [10_000.0, 2_000.0, 1_500.0, 3_000.0, 3_000.0, 500.0, 500.0, 11_100.0]
CURVE = list(zip(DAYS, EQUITY, CASH, strict=True))
RF = 0.05
BENCHMARK = {day: 400.0 + i for i, day in enumerate(DAYS)}


def _exact_reference() -> dict[str, float]:
    e = [Fraction(x) for x in EQUITY]
    r = [b / a - 1 for a, b in pairwise(e)]
    n = len(r)
    rf_d = Fraction(RF) / 252
    mean = sum(r, Fraction(0)) / n
    variance = sum(((x - mean) ** 2 for x in r), Fraction(0)) / (n - 1)
    downside = sum((min(x - rf_d, Fraction(0)) ** 2 for x in r), Fraction(0)) / n
    ratio = e[-1] / e[0]
    return {
        "total_return": float(ratio - 1),
        "cagr": float(ratio) ** (252 / n) - 1,
        "volatility": math.sqrt(variance) * math.sqrt(252),
        "sharpe": float(mean - rf_d) / math.sqrt(variance) * math.sqrt(252),
        "sortino": float(mean - rf_d) / math.sqrt(downside) * math.sqrt(252),
    }


REFERENCE = _exact_reference()


@pytest.mark.parametrize("name", list(REFERENCE))
def test_reference_fixture(name: str) -> None:
    metrics = compute(CURVE, [], BENCHMARK, rf=RF)

    value = getattr(metrics, name)
    assert value is not None
    assert value == pytest.approx(REFERENCE[name], rel=0, abs=1e-9)


def test_reference_values_sane() -> None:
    """Garde-fou du calcul de référence lui-même (ordres de grandeur attendus)."""
    assert REFERENCE["total_return"] == pytest.approx(0.11)
    assert REFERENCE["volatility"] > 0
    assert REFERENCE["sortino"] > REFERENCE["sharpe"]  # peu de baisses


def test_rf_lowers_sharpe() -> None:
    with_rf = compute(CURVE, [], BENCHMARK, rf=RF)
    without = compute(CURVE, [], BENCHMARK)

    assert without.sharpe is not None
    assert with_rf.sharpe is not None
    assert with_rf.sharpe < without.sharpe
    assert with_rf.volatility == without.volatility


def test_degenerate_single_point() -> None:
    metrics = compute(CURVE[:1], [], BENCHMARK)

    assert metrics.total_return is None
    assert metrics.cagr is None
    assert metrics.volatility is None
    assert metrics.sharpe is None
    assert metrics.sortino is None


def test_degenerate_two_points() -> None:
    """Un seul rendement : rendement et CAGR définis ; écart-type (ddof=1) indéfini."""
    metrics = compute(CURVE[:2], [], BENCHMARK)

    assert metrics.total_return == pytest.approx(0.02)
    assert metrics.cagr == pytest.approx(1.02**252 - 1)
    assert metrics.volatility is None
    assert metrics.sharpe is None
    assert metrics.sortino is None


def test_degenerate_flat() -> None:
    flat = [(day, 10_000.0, 10_000.0) for day in DAYS]

    metrics = compute(flat, [], BENCHMARK)

    assert metrics.total_return == 0.0
    assert metrics.cagr == 0.0
    assert metrics.volatility == 0.0
    assert metrics.sharpe is None  # écart-type nul
    assert metrics.sortino is None  # aucun rendement sous rf


def test_sortino_none_without_downside() -> None:
    rising = [(day, 100.0 * 1.01**i, 0.0) for i, day in enumerate(DAYS)]

    metrics = compute(rising, [], BENCHMARK)

    assert metrics.sharpe is not None
    assert metrics.sortino is None


def test_overflowing_cagr_is_none() -> None:
    """CAGR non représentable (rendement énorme sur une séance) : `None`, jamais l'infini."""
    curve = [(DAYS[0], 1.0, 0.0), (DAYS[1], 1e10, 0.0)]

    metrics = compute(curve, [], BENCHMARK)

    assert metrics.total_return == pytest.approx(1e10 - 1)
    assert metrics.cagr is None


def test_zero_equity_returns_undefined() -> None:
    curve = [(DAYS[0], 0.0, 0.0), (DAYS[1], 0.0, 0.0), (DAYS[2], 0.0, 0.0)]

    metrics = compute(curve, [], BENCHMARK)

    assert metrics == Metrics()


def test_metrics_reject_nan() -> None:
    with pytest.raises(ValueError, match="finite"):
        Metrics(sharpe=math.nan)
    with pytest.raises(ValueError, match="frozen"):
        Metrics().sharpe = 1.0  # type: ignore[misc]
