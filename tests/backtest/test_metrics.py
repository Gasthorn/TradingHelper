"""F04 : métriques de performance `metrics.compute` (R18, R19).

Les valeurs de référence sont recalculées ici indépendamment, en arithmétique exacte
(`fractions.Fraction`), puis comparées à 1e-9 près.
"""

from __future__ import annotations

import math
from datetime import date
from fractions import Fraction
from itertools import pairwise

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from market_fixtures import sessions
from tradinghelper.backtest.metrics import Metrics, compute, drawdown_series
from tradinghelper.backtest.state import Trade

DAYS = sessions(date(2025, 1, 2), 8)
EQUITY = [10_000.0, 10_200.0, 9_900.0, 10_500.0, 10_400.0, 10_800.0, 10_650.0, 11_100.0]
CASH = [10_000.0, 2_000.0, 1_500.0, 3_000.0, 3_000.0, 500.0, 500.0, 11_100.0]
CURVE = list(zip(DAYS, EQUITY, CASH, strict=True))
RF = 0.05
BENCHMARK_CLOSES = [400.0, 404.0, 398.0, 410.0, 409.0, 415.0, 412.0, 420.0]
BENCHMARK = dict(zip(DAYS, BENCHMARK_CLOSES, strict=True))
REFERENCE_EQUITY = [10_000.0, 10_100.0, 10_050.0, 10_300.0, 10_250.0, 10_400.0, 10_380.0, 10_500.0]
BUY_HOLD = [(d, e, 0.0) for d, e in zip(DAYS, REFERENCE_EQUITY, strict=True)]
TRADES = [
    Trade(DAYS[1], "AAA", "BUY", 40, 200.0, 1.0, "entry", None),
    Trade(DAYS[3], "AAA", "SELL", 10, 210.0, 1.0, "trim", 99.0),
    Trade(DAYS[5], "AAA", "SELL", 10, 190.0, 1.0, "trim", -101.0),
    Trade(DAYS[7], "AAA", "SELL", 20, 220.0, 1.0, "exit", 399.0),
]


def _exact_beta_alpha(
    equity: dict[date, float], benchmark: dict[date, float]
) -> tuple[float, float]:
    """Bêta et alpha exacts sur les dates communes (rendements entre dates communes successives)."""
    common = sorted(set(equity) & set(benchmark))
    e = [Fraction(equity[d]) for d in common]
    m = [Fraction(benchmark[d]) for d in common]
    r = [b / a - 1 for a, b in pairwise(e)]
    b = [y / x - 1 for x, y in pairwise(m)]
    n = len(r)
    rf_d = Fraction(RF) / 252
    mean_r, mean_b = sum(r, Fraction(0)) / n, sum(b, Fraction(0)) / n
    cov = sum(((x - mean_r) * (y - mean_b) for x, y in zip(r, b, strict=True)), Fraction(0))
    var = sum(((y - mean_b) ** 2 for y in b), Fraction(0))
    beta = cov / var
    alpha = (mean_r - rf_d - beta * (mean_b - rf_d)) * 252
    return float(beta), float(alpha)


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
    beta, alpha = _exact_beta_alpha(dict(zip(DAYS, EQUITY, strict=True)), BENCHMARK)
    reference_ratio = Fraction(REFERENCE_EQUITY[-1]) / Fraction(REFERENCE_EQUITY[0])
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
        "beta": beta,
        "alpha": alpha,
        "excess_vs_buy_hold": cagr - (float(reference_ratio) ** (252 / n) - 1),
    }


REFERENCE = _exact_reference()


@pytest.mark.parametrize("name", list(REFERENCE))
def test_reference_fixture(name: str) -> None:
    metrics = compute(CURVE, TRADES, BENCHMARK, reference=BUY_HOLD, rf=RF)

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


def test_metrics_is_schemas_model() -> None:
    """F05 (plan, décision 1) : `Metrics` appartient au contrat (§8) et reste importable ici."""
    from tradinghelper import schemas

    assert Metrics is schemas.Metrics
    assert list(Metrics.model_fields) == [
        "total_return", "cagr", "volatility", "sharpe", "sortino", "max_drawdown",
        "max_drawdown_duration", "calmar", "hit_rate", "turnover", "exposure", "beta",
        "alpha", "excess_vs_buy_hold",
    ]  # fmt: skip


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


def test_turnover_none_when_mean_equity_underflows() -> None:
    """Régression (trouvée par `test_never_nan`) : la moyenne de `[5e-324, 0.0]` vaut `0.0` en
    flottant (sous-dépassement) ; le turnover est alors indéfini, pas une `ZeroDivisionError`."""
    days = sessions(date(2024, 1, 2), 2)
    curve = [(days[0], 5e-324, 0.0), (days[1], 0.0, 0.0)]

    metrics = compute(curve, [], {})

    assert metrics.turnover is None


# --- T23 : bêta, alpha, excès vs Buy & Hold, jamais NaN ---------------------------------------


def test_beta_alpha_on_common_dates() -> None:
    """Benchmark sans cours à DAYS[2] et DAYS[5] : rendements calculés entre dates communes."""
    partial = {d: v for d, v in BENCHMARK.items() if d not in (DAYS[2], DAYS[5])}
    beta, alpha = _exact_beta_alpha(dict(zip(DAYS, EQUITY, strict=True)), partial)

    metrics = compute(CURVE, [], partial, rf=RF)

    assert metrics.beta == pytest.approx(beta, rel=0, abs=1e-9)
    assert metrics.alpha == pytest.approx(alpha, rel=0, abs=1e-9)
    assert metrics.beta != pytest.approx(REFERENCE["beta"])


def test_beta_of_benchmark_itself_is_one() -> None:
    curve = [(d, v * 10, 0.0) for d, v in BENCHMARK.items()]

    metrics = compute(curve, [], BENCHMARK)

    assert metrics.beta == pytest.approx(1.0)
    assert metrics.alpha == pytest.approx(0.0, abs=1e-12)


def test_excess_vs_buy_hold_on_common_dates() -> None:
    """Référence plus courte : les deux CAGR sont calculés sur les dates communes."""
    shorter = BUY_HOLD[2:]

    metrics = compute(CURVE, [], BENCHMARK, reference=shorter)

    e = EQUITY[2:]
    n = len(e) - 1
    own = (e[-1] / e[0]) ** (252 / n) - 1
    ref = (REFERENCE_EQUITY[-1] / REFERENCE_EQUITY[2]) ** (252 / n) - 1
    assert metrics.excess_vs_buy_hold == pytest.approx(own - ref, rel=1e-12)


def test_degenerate_no_reference() -> None:
    metrics = compute(CURVE, [], BENCHMARK)

    assert metrics.excess_vs_buy_hold is None
    assert compute(CURVE, [], BENCHMARK, reference=BUY_HOLD[:1]).excess_vs_buy_hold is None


def test_degenerate_flat_benchmark() -> None:
    flat = dict.fromkeys(DAYS, 400.0)

    metrics = compute(CURVE, [], flat)

    assert metrics.beta is None
    assert metrics.alpha is None


def test_degenerate_too_few_common_dates() -> None:
    assert compute(CURVE, [], {DAYS[0]: 400.0, DAYS[1]: 401.0}).beta is None  # 1 rendement
    assert compute(CURVE, [], {}).beta is None


_amounts = st.floats(min_value=0.0, max_value=1e12, allow_nan=False)
_prices = st.floats(min_value=1e-4, max_value=1e9, allow_nan=False)


@st.composite
def _inputs(draw: st.DrawFn) -> dict[str, object]:
    days = sessions(date(2024, 1, 2), draw(st.integers(1, 30)))
    curve = [(d, draw(_amounts), draw(_amounts)) for d in days]
    benchmark = {d: draw(_prices) for d in days if draw(st.booleans())}
    trades = [
        Trade(
            draw(st.sampled_from(days)), "AAA", side, draw(st.integers(1, 10**6)), draw(_prices),
            draw(_amounts), "x", None if side == "BUY" else draw(st.floats(-1e9, 1e9)),
        )
        for side in draw(st.lists(st.sampled_from(["BUY", "SELL"]), max_size=5))
    ]  # fmt: skip
    reference = draw(st.none() | st.just([(d, draw(_amounts), 0.0) for d in days]))
    rf = draw(st.floats(-0.1, 0.2))
    return {"curve": curve, "trades": trades, "benchmark": benchmark,
            "reference": reference, "rf": rf}  # fmt: skip


@settings(max_examples=300, deadline=None)
@given(_inputs())
def test_never_nan(inputs: dict[str, object]) -> None:
    metrics = compute(
        inputs["curve"],  # type: ignore[arg-type]
        inputs["trades"],  # type: ignore[arg-type]
        inputs["benchmark"],  # type: ignore[arg-type]
        reference=inputs["reference"],  # type: ignore[arg-type]
        rf=inputs["rf"],  # type: ignore[arg-type]
    )

    for name, value in metrics.model_dump().items():
        assert value is None or math.isfinite(value), name


# --- Courbe de drawdown (F08 R17) ---------------------------------------------------------------


def test_drawdown_series_values() -> None:
    """`equity / max(equity jusqu'à t) - 1` : 0 aux nouveaux plus hauts, négatif ensuite."""
    equity = np.array(EQUITY, dtype=np.float64)

    series = drawdown_series(equity)

    peaks = [max(EQUITY[: i + 1]) for i in range(len(EQUITY))]
    expected = [float(Fraction(e) / Fraction(p) - 1) for e, p in zip(EQUITY, peaks, strict=True)]
    assert series.tolist() == pytest.approx(expected, abs=1e-12)
    assert series[0] == 0.0
    assert series[1] == 0.0  # nouveau plus haut
    assert series[2] == pytest.approx(9_900 / 10_200 - 1, abs=1e-12)
    assert bool(np.all(series <= 0))


@pytest.mark.parametrize(
    "equity",
    [
        EQUITY,
        REFERENCE_EQUITY,
        [100.0, 90.0, 80.0, 70.0],
        [100.0, 110.0, 120.0],
        [100.0, 50.0, 150.0, 75.0, 200.0, 199.0],
    ],
)
def test_drawdown_series_min_is_max_drawdown(equity: list[float]) -> None:
    """Le minimum de la courbe exportée est `max_drawdown` de `compute` (une seule définition)."""
    curve = [(d, e, e) for d, e in zip(DAYS, equity, strict=False)]

    series = drawdown_series(np.array(equity, dtype=np.float64))

    assert float(np.min(series)) == compute(curve, (), {}).max_drawdown


def test_drawdown_series_empty_and_single_point() -> None:
    assert drawdown_series(np.array([], dtype=np.float64)).tolist() == []
    assert drawdown_series(np.array([10_000.0], dtype=np.float64)).tolist() == [0.0]
