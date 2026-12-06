"""F06 R4 : métriques ML en numpy (`models.evaluate`)."""

from __future__ import annotations

import math
from itertools import product

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from tradinghelper.models.evaluate import accuracy, auc, calibration, log_loss, ml_metrics
from tradinghelper.schemas import CalibrationBin, MlMetrics


def _a(values: list[float]) -> np.ndarray:
    return np.asarray(values, dtype=np.float64)


# --- AUC -----------------------------------------------------------------------------------------


def test_auc_hand_computed() -> None:
    """Positifs p = 0.8, 0.4 ; négatifs p = 0.6, 0.2. Paires (pos > neg) : (0.8, 0.6),
    (0.8, 0.2), (0.4, 0.2) gagnées, (0.4, 0.6) perdue → 3/4."""
    assert auc(_a([1, 0, 1, 0]), _a([0.8, 0.6, 0.4, 0.2])) == pytest.approx(0.75)
    assert auc(_a([1, 1, 0, 0]), _a([0.9, 0.8, 0.3, 0.1])) == pytest.approx(1.0)
    assert auc(_a([0, 0, 1, 1]), _a([0.9, 0.8, 0.3, 0.1])) == pytest.approx(0.0)


def test_auc_ties() -> None:
    """Ex aequo entre un positif et un négatif : demi-paire (rangs moyens).
    Positifs 0.5, 0.7 ; négatifs 0.5, 0.3 : (0.5, 0.5) = 1/2, (0.5, 0.3) = 1, (0.7, 0.5) = 1,
    (0.7, 0.3) = 1 → 3.5/4."""
    assert auc(_a([1, 0, 1, 0]), _a([0.5, 0.5, 0.7, 0.3])) == pytest.approx(0.875)
    assert auc(_a([1, 0, 1, 0]), _a([0.5, 0.5, 0.5, 0.5])) == pytest.approx(0.5)


@pytest.mark.parametrize("label", [0.0, 1.0])
def test_auc_single_class_none(label: float) -> None:
    assert auc(_a([label] * 3), _a([0.1, 0.5, 0.9])) is None


def _pairwise_auc(y: np.ndarray, p: np.ndarray) -> float | None:
    positives = p[y == 1.0]
    negatives = p[y == 0.0]
    if positives.size == 0 or negatives.size == 0:
        return None
    score = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a, b in product(positives, negatives))
    return score / (positives.size * negatives.size)


@given(
    st.lists(
        st.tuples(st.sampled_from([0.0, 1.0]), st.sampled_from([0.0, 0.1, 0.25, 0.5, 0.75, 1.0])),
        min_size=1,
        max_size=40,
    )
)
def test_auc_matches_pairwise_definition(rows: list[tuple[float, float]]) -> None:
    y = _a([r[0] for r in rows])
    p = _a([r[1] for r in rows])

    expected = _pairwise_auc(y, p)
    result = auc(y, p)

    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected, abs=1e-12)


# --- log-loss ------------------------------------------------------------------------------------


def test_log_loss_hand_computed() -> None:
    """-(ln 0.8 + ln (1 - 0.4) + ln 0.5) / 3."""
    expected = -(math.log(0.8) + math.log(0.6) + math.log(0.5)) / 3

    assert log_loss(_a([1, 0, 1]), _a([0.8, 0.4, 0.5])) == pytest.approx(expected, rel=1e-12)


def test_log_loss_clipped() -> None:
    """`p` borné à `[1e-15, 1 - 1e-15]` : une erreur certaine coûte `-ln(1e-15)`, jamais `inf`."""
    wrong = log_loss(_a([1, 0]), _a([0.0, 1.0]))
    right = log_loss(_a([1, 0]), _a([1.0, 0.0]))

    assert math.isfinite(wrong)
    # `1 - 1e-15` n'est pas représentable exactement : `1 - p` vaut 9,992e-16, d'où rel=1e-4.
    assert wrong == pytest.approx(-math.log(1e-15), rel=1e-4)
    assert right == pytest.approx(0.0, abs=1e-12)


# --- accuracy ------------------------------------------------------------------------------------


def test_accuracy() -> None:
    """`1[p > 0.5] == y` : `p = 0.5` compte comme une prédiction 0."""
    y = _a([1, 0, 1, 0, 1, 0])
    p = _a([0.9, 0.1, 0.5, 0.5, 0.4, 0.6])

    # Justes : 0.9→1, 0.1→0, 0.5→0 (faux pour y=1), 0.5→0 (juste), 0.4→0 (faux), 0.6→1 (faux).
    assert accuracy(y, p) == pytest.approx(3 / 6)


# --- entrées invalides ---------------------------------------------------------------------------


@pytest.mark.parametrize("metric", [auc, log_loss, accuracy])
@pytest.mark.parametrize(
    ("y", "p"),
    [
        ([], []),
        ([1.0, 0.0], [0.5]),
        ([1.0, 0.5], [0.5, 0.5]),
        ([1.0, 0.0], [0.5, 1.5]),
        ([1.0, 0.0], [0.5, float("nan")]),
    ],
    ids=["vide", "tailles", "label_non_binaire", "p_hors_bornes", "p_nan"],
)
def test_invalid_inputs_raise(metric: object, y: list[float], p: list[float]) -> None:
    with pytest.raises(ValueError, match=r"y|p"):
        metric(_a(y), _a(p))  # type: ignore[operator]


# --- T9 : calibration et `ml_metrics` -----------------------------------------------------------


def _days(n: int) -> np.ndarray:
    return np.datetime64("2020-01-01") + np.arange(n).astype("timedelta64[D]")


def test_calibration_equal_count_deciles() -> None:
    """100 prédictions p = 0.00 … 0.99 ; label 1 pour les 5 premières de chaque décile."""
    n = 100
    p = np.arange(n) / 100.0
    y = np.array([1.0 if i % 10 < 5 else 0.0 for i in range(n)])
    perm = np.random.default_rng(0).permutation(n)  # ordre d'entrée indifférent

    bins = calibration(y[perm], p[perm], _days(n)[perm], np.full(n, "AAA")[perm])

    assert [b.n for b in bins] == [10] * 10
    for k, b in enumerate(bins):
        assert isinstance(b, CalibrationBin)
        assert b.p_mean == pytest.approx((10 * k + 4.5) / 100.0)
        assert b.observed == pytest.approx(0.5)


def test_calibration_uneven_split() -> None:
    n = 103
    p = np.linspace(0.0, 1.0, n)
    y = (np.arange(n) % 2).astype(np.float64)

    bins = calibration(y, p, _days(n), np.full(n, "AAA"))

    sizes = [b.n for b in bins]
    assert sizes == [11, 11, 11, 10, 10, 10, 10, 10, 10, 10]
    assert sum(sizes) == n
    assert max(sizes) - min(sizes) <= 1
    assert bins[0].p_mean == pytest.approx(float(p[:11].mean()))
    means = [b.p_mean for b in bins]
    assert means == sorted(means)


def test_calibration_tie_break() -> None:
    """Toutes les probabilités égales : l'ordre `(date, symbol)` fixe le contenu des classes."""
    days = np.repeat(_days(10), 2)  # 10 séances x 2 symboles
    symbols = np.tile(np.array(["AAA", "BBB"]), 10)
    y = np.tile(np.array([1.0, 0.0]), 10)  # AAA = 1, BBB = 0
    y[days >= np.datetime64("2020-01-06")] = 1.0  # 5 dernières séances : tout à 1
    perm = np.random.default_rng(1).permutation(20)

    bins = calibration(y[perm], np.full(20, 0.5), days[perm], symbols[perm])

    # Chaque classe de 2 = une séance (AAA puis BBB) : 0.5 sur 5 séances, puis 1.0.
    assert [b.observed for b in bins] == [0.5] * 5 + [1.0] * 5
    assert all(b.p_mean == 0.5 for b in bins)


@pytest.mark.parametrize("n", [1, 3, 9, 10])
def test_calibration_fewer_than_10(n: int) -> None:
    bins = calibration(np.ones(n), np.linspace(0.1, 0.9, n), _days(n), np.full(n, "AAA"))

    assert len(bins) == min(10, n)
    assert all(b.n == 1 for b in bins)


def test_calibration_rejects_mismatched_keys() -> None:
    with pytest.raises(ValueError, match="dates"):
        calibration(_a([1, 0]), _a([0.2, 0.8]), _days(3), np.full(2, "AAA"))


def test_ml_metrics_fields() -> None:
    y = _a([1, 0, 1, 0])
    p = _a([0.8, 0.6, 0.4, 0.2])

    metrics = ml_metrics(y, p)

    assert isinstance(metrics, MlMetrics)
    assert metrics.auc == pytest.approx(0.75)
    assert metrics.log_loss == pytest.approx(log_loss(y, p))
    assert metrics.accuracy == pytest.approx(0.5)
    assert metrics.n_predictions == 4
    assert metrics.positive_rate == pytest.approx(0.5)


def test_ml_metrics_single_class_auc_null() -> None:
    metrics = ml_metrics(_a([1, 1, 1]), _a([0.7, 0.6, 0.4]))

    assert metrics.auc is None
    assert metrics.positive_rate == 1.0
    assert metrics.accuracy == pytest.approx(2 / 3)
