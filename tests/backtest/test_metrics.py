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
from tradinghelper.backtest.state import Trade

DAYS = sessions(date(2025, 1, 2), 8)
EQUITY = [10_000.0, 10_200.0, 9_900.0, 10_500.0, 10_400.0, 10_800.0, 10_650.0, 11_100.0]
CASH = [10_000.0, 2_000.0, 1_500.0, 3_000.0, 3_000.0, 500.0, 500.0, 11_100.0]
CURVE = list(zip(DAYS, EQUITY, CASH, strict=True))
RF = 0.05
BENCHMARK = {day: 400.0 + i for i, day in enumerate(DAYS)}
TRADES = [
    Trade(DAYS[1], "AAA", "BUY", 40, 200.0, 1.0, "entry", None),
    Trade(DAYS[3], "AAA", "SELL", 10, 210.0, 1.0, "trim", 99.0),
    Trade(DAYS[5], "AAA", "SELL", 10, 190.0, 1.0, "trim", -101.0),
    Trade(DAYS[7], "AAA", "SELL", 20, 220.0, 1.0, "exit", 399.0),
]


def _exact_reference() -> dict[str, float]:
    e = [Fraction(x) for x in EQUITY]
    r = [b / a - 1 for a, b in pairwise(e)]
    n = len(r)
    rf_d = Fraction(RF) / 252
    mean = sum(r, Fraction(0)) / n
    variance = sum(((x - mean) ** 2 for x in r), Fraction(0)) / (n - 1)
    downside = sum((min(x - rf_d, Fraction(0)) ** 2 for x in r), Fraction(0)) / n
    ratio = e[-1] / e[0]
    cagr = float(ratio) ** (252 / n) - 1
    peaks = [max(e[: i + 1]) for i in range(len(e))]
    drawdown = min(x / peak - 1 for x, peak in zip(e, peaks, strict=True))
    durations, run = [0], 0
    for x, peak in zip(e, peaks, strict=True):
        run = run + 1 if x < peak else 0
        durations.append(run)
    sells = [t for t in TRADES if t.side == "SELL"]
    traded = sum((Fraction(t.qty) * Fraction(t.price) for t in TRADES), Fraction(0))
    mean_equity = sum(e, Fraction(0)) / len(e)
    exposure = sum(
        ((x - Fraction(c)) / x for x, c in zip(e, CASH, strict=True)), Fraction(0)
    ) / len(e)
    return {
        "total_return": float(ratio - 1),
        "cagr": float(ratio) ** (252 / n) - 1,
        "volatility": math.sqrt(variance) * math.sqrt(252),
        "sharpe": float(mean - rf_d) / math.sqrt(variance) * math.sqrt(252),
        "sortino": float(mean - rf_d) / math.sqrt(downside) * math.sqrt(252),
        "max_drawdown": float(drawdown),
        "max_drawdown_duration": max(durations),
        "calmar": cagr / abs(float(drawdown)),
        "hit_rate": float(Fraction(sum(1 for t in sells if (t.realized_pnl or 0) > 0), len(sells))),
        "turnover": float(traded / 2 / mean_equity * Fraction(252, n)),
        "exposure": float(exposure),
    }


REFERENCE = _exact_reference()


@pytest.mark.parametrize("name", list(REFERENCE))
def test_reference_fixture(name: str) -> None:
    metrics = compute(CURVE, TRADES, BENCHMARK, rf=RF)

    value = getattr(metrics, name)
    assert value is not None
    assert value == pytest.approx(REFERENCE[name], rel=0, abs=1e-9)


def test_reference_values_sane() -> None:
    """Garde-fou du calcul de référence lui-même (ordres de grandeur attendus)."""
    assert REFERENCE["total_return"] == pytest.approx(0.11)
    assert REFERENCE["volatility"] > 0
    assert REFERENCE["sortino"] > REFERENCE["sharpe"]  # peu de baisses
    assert REFERENCE["max_drawdown"] == pytest.approx(9_900 / 10_200 - 1)
    assert REFERENCE["max_drawdown_duration"] == 1
    assert REFERENCE["hit_rate"] == pytest.approx(2 / 3)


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


# --- T22 : drawdown, Calmar, hit rate, turnover, exposition ----------------------------------


def _curve(values: list[float]) -> list[tuple[date, float, float]]:
    days = sessions(date(2025, 1, 2), len(values))
    return [(day, value, value) for day, value in zip(days, values, strict=True)]


def test_drawdown_duration_until_recovery_or_end() -> None:
    # 100 -> sous le plus haut 2 séances (90, 95), retour à 100 ; puis 110 et 4 séances sous
    # 110 jusqu'à la fin (plus longue suite : 4).
    values = [100.0, 90.0, 95.0, 100.0, 110.0, 105.0, 99.0, 101.0, 108.0]

    metrics = compute(_curve(values), [], {})

    assert metrics.max_drawdown == pytest.approx(99.0 / 110.0 - 1)
    assert metrics.max_drawdown_duration == 4


def test_drawdown_recovery_resets_duration() -> None:
    values = [100.0, 90.0, 95.0, 99.0, 100.0, 101.0, 100.5, 102.0]

    metrics = compute(_curve(values), [], {})

    assert metrics.max_drawdown_duration == 3  # 90, 95, 99 ; 100,5 ne dure qu'une séance
    assert metrics.max_drawdown == pytest.approx(-0.1)


def test_degenerate_no_drawdown() -> None:
    metrics = compute(_curve([100.0, 101.0, 102.0, 104.0]), [], {})

    assert metrics.max_drawdown == 0.0
    assert metrics.max_drawdown_duration == 0
    assert metrics.calmar is None  # max_drawdown == 0


def test_degenerate_no_sell() -> None:
    buys = [TRADES[0]]

    metrics = compute(CURVE, buys, BENCHMARK)

    assert metrics.hit_rate is None
    assert metrics.turnover == pytest.approx(8000 / 2 / (sum(EQUITY) / 8) * 252 / 7)


def test_no_trade_turnover_zero() -> None:
    metrics = compute(CURVE, [], BENCHMARK)

    assert metrics.turnover == 0.0
    assert metrics.hit_rate is None


def test_exposure_bounds() -> None:
    all_cash = compute(_curve([100.0, 101.0, 99.0]), [], {})
    invested = [(d, e, 0.0) for d, e, _ in _curve([100.0, 101.0, 99.0])]

    assert all_cash.exposure == 0.0
    assert compute(invested, [], {}).exposure == 1.0


def test_exposure_none_when_last_equity_zero() -> None:
    days = sessions(date(2025, 1, 2), 3)
    curve = [(days[0], 100.0, 0.0), (days[1], 50.0, 0.0), (days[2], 0.0, 0.0)]

    metrics = compute(curve, [], {})

    assert metrics.exposure is None
    assert metrics.max_drawdown == -1.0
    assert metrics.calmar == -1.0  # cagr = -1, |max_drawdown| = 1
