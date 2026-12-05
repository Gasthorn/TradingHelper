"""F03 : matrice de features `features.builder` (R2 à R5, R8)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import numpy as np
import pytest

from market_fixtures import sessions
from tradinghelper.features.adjusted import AdjustedBars
from tradinghelper.features.builder import symbol_features
from tradinghelper.features.indicators import ema, rsi_wilder, sma

FloatArray = np.ndarray[tuple[int], np.dtype[np.float64]]


def _bars(
    close: Sequence[float],
    *,
    high: Sequence[float] | None = None,
    low: Sequence[float] | None = None,
    volume: Sequence[float] | None = None,
) -> AdjustedBars:
    """Barres ajustées construites directement (dates de séance consécutives)."""
    c = np.asarray(close, dtype=np.float64)
    days = sessions(date(2010, 1, 4), c.size)
    return AdjustedBars(
        dates=np.array(days, dtype="datetime64[D]"),
        open=c.copy(),
        high=c * 1.01 if high is None else np.asarray(high, dtype=np.float64),
        low=c * 0.99 if low is None else np.asarray(low, dtype=np.float64),
        close=c,
        volume=np.full(c.size, 1e6) if volume is None else np.asarray(volume, dtype=np.float64),
    )


def _wavy(n: int, seed: int = 0) -> FloatArray:
    """Clôtures strictement positives, non monotones (marche aléatoire seedée)."""
    rng = np.random.default_rng(seed)
    out: FloatArray = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, n)))
    return out


# --- T8 : rendements, ratios SMA / EMA, RSI --------------------------------------------------

PART1_FIRST_INDEX = {
    "ret_1": 1,
    "ret_5": 5,
    "ret_20": 20,
    "logret_1": 1,
    "logret_5": 5,
    "logret_20": 20,
    "close_sma_10": 9,
    "close_sma_20": 19,
    "close_sma_50": 49,
    "close_sma_200": 199,
    "close_ema_10": 9,
    "close_ema_20": 19,
    "close_ema_50": 49,
    "close_ema_200": 199,
    "rsi_14": 14,
}


def test_returns_and_logreturns() -> None:
    """Valeurs construites à la main sur 25 clôtures : `c_t = 100 + t`."""
    close = [100.0 + t for t in range(25)]

    features = symbol_features(_bars(close))

    assert features["ret_1"][3] == pytest.approx(103.0 / 102.0 - 1)
    assert features["ret_5"][7] == pytest.approx(107.0 / 102.0 - 1)
    assert features["ret_20"][24] == pytest.approx(124.0 / 104.0 - 1)
    assert features["logret_1"][3] == pytest.approx(math.log(103.0 / 102.0))
    assert features["logret_5"][7] == pytest.approx(math.log(107.0 / 102.0))
    assert features["logret_20"][24] == pytest.approx(math.log(124.0 / 104.0))
    assert np.isnan(features["ret_20"][19])


@pytest.mark.parametrize("n", [10, 20, 50, 200])
def test_close_sma_ratio_reuses_sma(n: int) -> None:
    close = _wavy(260)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features[f"close_sma_{n}"], close / sma(close, n) - 1)


@pytest.mark.parametrize("n", [10, 20, 50, 200])
def test_close_ema_ratio(n: int) -> None:
    close = _wavy(260, seed=1)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features[f"close_ema_{n}"], close / ema(close, n) - 1)


def test_rsi_14_is_rsi_wilder_on_adjusted_close() -> None:
    close = _wavy(80, seed=2)

    features = symbol_features(_bars(close))

    np.testing.assert_array_equal(features["rsi_14"], rsi_wilder(close, 14))


@pytest.mark.parametrize("column", sorted(PART1_FIRST_INDEX))
def test_first_defined_index(column: str) -> None:
    """`NaN` avant le premier index défini de R2, valeur finie à partir de lui."""
    values = symbol_features(_bars(_wavy(300, seed=3)))[column]
    first = PART1_FIRST_INDEX[column]

    assert values.shape == (300,)
    assert values.dtype == np.float64
    assert np.isnan(values[:first]).all()
    assert np.isfinite(values[first:]).all()
