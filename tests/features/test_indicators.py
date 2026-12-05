"""Tests des indicateurs techniques purs (F08 — R7, R8 ; F03 — R1, R3)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.extra.numpy import arrays

from tradinghelper.features.indicators import (
    atr_wilder,
    bollinger,
    ema,
    macd,
    rolling_max,
    rolling_std,
    rsi_wilder,
    sma,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "export" / "indicators_reference.json"
TOL = 1e-4


@pytest.fixture(scope="module")
def reference() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


def _close(reference: dict[str, Any]) -> np.ndarray[Any, np.dtype[np.float64]]:
    return np.asarray(reference["close"], dtype=np.float64)


def _assert_matches(actual: np.ndarray[Any, Any], expected: list[float | None]) -> None:
    assert actual.shape == (len(expected),)
    for index, (value, wanted) in enumerate(zip(actual.tolist(), expected, strict=True)):
        if wanted is None:
            assert math.isnan(value), f"index {index} : NaN attendu, obtenu {value}"
        else:
            assert value == pytest.approx(wanted, abs=TOL), f"index {index}"


@pytest.mark.parametrize("n", [5, 20])
def test_sma_reference_values(reference: dict[str, Any], n: int) -> None:
    _assert_matches(sma(_close(reference), n), reference[f"sma{n}"])


def test_bollinger_reference_values(reference: dict[str, Any]) -> None:
    middle, upper, lower = bollinger(_close(reference), n=20, k=2.0)

    _assert_matches(middle, reference["sma20"])
    _assert_matches(upper, reference["bb20_upper"])
    _assert_matches(lower, reference["bb20_lower"])


def test_bollinger_population_std() -> None:
    """Écart-type de population (ddof=0) : sur [1, 3], il vaut 1 (et non √2 avec ddof=1)."""
    _middle, upper, lower = bollinger(np.array([1.0, 3.0]), n=2, k=1.0)

    assert upper[1] == pytest.approx(3.0)
    assert lower[1] == pytest.approx(1.0)


@pytest.mark.parametrize("n", [1, 5, 20])
def test_sma_warmup_is_nan(n: int) -> None:
    result = sma(np.arange(1.0, 31.0), n)

    assert np.isnan(result[: n - 1]).all()
    assert not np.isnan(result[n - 1 :]).any()


def test_sma_window_one_is_identity() -> None:
    x = np.array([3.5, 1.25, 7.0])

    np.testing.assert_array_equal(sma(x, 1), x)


#: Séries de longueur 1 à 400 et d'échelles variées (centimes à 1e6) pour le chemin rapide.
full_window_series = arrays(
    np.float64,
    st.integers(min_value=1, max_value=400),
    elements=st.floats(min_value=0.0001, max_value=1e6, allow_nan=False, allow_infinity=False),
)


@given(x=full_window_series)
def test_sma_full_window_bit_identical_to_sliding_path(x: np.ndarray[Any, Any]) -> None:
    """F05 décision 7 : quand `len(x) == n`, le chemin rapide donne bit à bit la valeur du chemin
    par fenêtres (`sliding_window_view(x, n).mean(axis=1)`), avec le même warm-up NaN."""
    from numpy.lib.stride_tricks import sliding_window_view

    n = x.size
    result = sma(x, n)

    assert np.isnan(result[:-1]).all()
    assert result[-1] == sliding_window_view(x, n).mean(axis=1)[0]
    assert sma(np.concatenate(([1.0], x)), n)[-1] == result[-1]  # chemin par fenêtres


def test_sma_full_window_skips_sliding_view(monkeypatch: pytest.MonkeyPatch) -> None:
    """Le chemin rapide n'appelle pas `_windows` (coût fixe dominant de `sma_cross`, R11)."""
    import tradinghelper.features.indicators as indicators

    def forbidden(series: np.ndarray[Any, Any], n: int) -> np.ndarray[Any, Any]:
        raise AssertionError("chemin par fenêtres emprunté")

    monkeypatch.setattr(indicators, "_windows", forbidden)

    assert indicators.sma(np.array([1.0, 2.0, 4.5]), 3)[-1] == 2.5


@pytest.mark.parametrize("length", [0, 1, 19])
def test_short_series_all_nan(length: int) -> None:
    x = np.linspace(10.0, 20.0, length)

    assert sma(x, 20).shape == (length,)
    assert np.isnan(sma(x, 20)).all()
    for band in bollinger(x, n=20):
        assert band.shape == (length,)
        assert np.isnan(band).all()


@pytest.mark.parametrize("n", [0, -1])
def test_invalid_window_raises(n: int) -> None:
    with pytest.raises(ValueError, match="fenêtre"):
        sma(np.arange(5.0), n)
    with pytest.raises(ValueError, match="fenêtre"):
        bollinger(np.arange(5.0), n=n)


def test_two_dimensional_input_raises() -> None:
    with pytest.raises(ValueError, match="1 dimension"):
        sma(np.ones((3, 3)), 2)


def test_input_not_modified() -> None:
    x = np.array([1.0, 2.0, 3.0, 4.0])
    before = x.copy()

    sma(x, 2)
    bollinger(x, n=2)

    np.testing.assert_array_equal(x, before)


# --- RSI de Wilder (T3) ------------------------------------------------------------------------


def test_rsi_reference_values(reference: dict[str, Any]) -> None:
    _assert_matches(rsi_wilder(_close(reference), 14), reference["rsi14"])


def test_rsi_warmup_is_14_nan() -> None:
    result = rsi_wilder(np.linspace(100.0, 130.0, 40), 14)

    assert np.isnan(result[:14]).all()
    assert not np.isnan(result[14:]).any()


def test_rsi_flat_series_is_50() -> None:
    """Gain et perte moyens nuls → 50 (R7)."""
    result = rsi_wilder(np.full(30, 42.0), 14)

    np.testing.assert_array_equal(result[14:], 50.0)


def test_rsi_strictly_increasing_is_100() -> None:
    """Perte moyenne nulle → 100 (R7)."""
    result = rsi_wilder(np.arange(1.0, 31.0), 14)

    np.testing.assert_array_equal(result[14:], 100.0)


def test_rsi_strictly_decreasing_is_0() -> None:
    result = rsi_wilder(np.arange(30.0, 0.0, -1.0), 14)

    np.testing.assert_allclose(result[14:], 0.0, atol=1e-12)


def test_rsi_bounds() -> None:
    rng = np.random.default_rng(8)
    prices = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.02, 500)))

    values = rsi_wilder(prices, 14)[14:]

    assert ((values >= 0.0) & (values <= 100.0)).all()


@pytest.mark.parametrize("length", [0, 1, 14])
def test_rsi_short_series_all_nan(length: int) -> None:
    """Il faut `n` variations, donc `n + 1` prix, pour la première valeur."""
    result = rsi_wilder(np.linspace(10.0, 20.0, length), 14)

    assert result.shape == (length,)
    assert np.isnan(result).all()


@pytest.mark.parametrize("n", [0, -3])
def test_rsi_invalid_window_raises(n: int) -> None:
    with pytest.raises(ValueError, match="fenêtre"):
        rsi_wilder(np.arange(20.0), n)


def test_rsi_input_not_modified() -> None:
    x = np.linspace(1.0, 2.0, 20)
    before = x.copy()

    rsi_wilder(x, 14)

    np.testing.assert_array_equal(x, before)


# --- Anti-look-ahead et warm-up des indicateurs exportés (T4) ------------------------------------

Indicator = Callable[[np.ndarray[Any, np.dtype[np.float64]]], np.ndarray[Any, Any]]

#: Indicateurs exportés par F08 (R6), sous forme « série → série ».
EXPORTED: dict[str, Indicator] = {
    "sma20": lambda x: sma(x, 20),
    "sma50": lambda x: sma(x, 50),
    "sma200": lambda x: sma(x, 200),
    "bb_upper": lambda x: bollinger(x, n=20, k=2.0)[1],
    "bb_lower": lambda x: bollinger(x, n=20, k=2.0)[2],
    "rsi14": lambda x: rsi_wilder(x, 14),
}

#: Nombre de `NaN` de warm-up attendus (critère d'acceptation R8).
WARMUP = {"sma20": 19, "sma50": 49, "sma200": 199, "bb_upper": 19, "bb_lower": 19, "rsi14": 14}

#: Indicateurs ajoutés par F03 (R1), soumis aux mêmes propriétés (R3).
F03_INDICATORS: dict[str, Indicator] = {
    "ema10": lambda x: ema(x, 10),
    "ema200": lambda x: ema(x, 200),
    "macd_line": lambda x: macd(x)[0],
    "macd_signal": lambda x: macd(x)[1],
    "macd_hist": lambda x: macd(x)[2],
    # Haut, bas et clôture dérivés de la même série : tronquer `x` les tronque ensemble.
    "atr14": lambda x: atr_wilder(x * 1.01, x * 0.99, x, 14),
    "rolling_max252": lambda x: rolling_max(x, 252),
    "rolling_std20": lambda x: rolling_std(x, 20, ddof=1),
}
F03_WARMUP = {
    "ema10": 9,
    "ema200": 199,
    "macd_line": 25,
    "macd_signal": 33,
    "macd_hist": 33,
    "atr14": 14,
    "rolling_max252": 251,
    "rolling_std20": 19,
}

#: Tous les indicateurs testés : F08 (noms d'export inchangés) puis F03.
INDICATORS: dict[str, Indicator] = {**EXPORTED, **F03_INDICATORS}
ALL_WARMUP = {**WARMUP, **F03_WARMUP}

#: Longueur tirée explicitement : `st.lists` ne dépasse guère une dizaine d'éléments, ce qui
#: laisserait tous les indicateurs en warm-up et rendrait la propriété vide (vérifié par mutation).
prices = arrays(
    np.float64,
    st.integers(min_value=2, max_value=400),
    elements=st.floats(min_value=0.01, max_value=10_000.0, allow_nan=False, allow_infinity=False),
)


def _lookahead_free_at(indicator: Indicator, x: np.ndarray[Any, Any], t: int) -> bool:
    """La valeur à `t` calculée sur `x[: t + 1]` est identique (NaN compris) à celle sur `x`."""
    truncated = indicator(x[: t + 1])[t]
    full = indicator(x)[t]
    return bool(np.array_equal(truncated, full, equal_nan=True))


@pytest.mark.parametrize("name", sorted(INDICATORS))
@given(x=prices, data=st.data())
def test_no_lookahead(name: str, x: np.ndarray[Any, Any], data: st.DataObject) -> None:
    """P1 / R8 : un indicateur à la date `t` ne dépend que des barres `<= t`.

    `t` < dernière barre : sinon la série tronquée est la série complète et le test est vide.
    """
    t = data.draw(st.integers(min_value=0, max_value=x.size - 2), label="t")

    assert _lookahead_free_at(INDICATORS[name], x, t)


def test_lookahead_detector_catches_centered_window() -> None:
    """Garde-fou : une moyenne centrée (qui lit le futur) est bien détectée."""

    def centered(x: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        out = np.full(x.shape, np.nan)
        for t in range(1, x.size - 1):
            out[t] = x[t - 1 : t + 2].mean()
        return out

    x = np.array([1.0, 2.0, 4.0, 8.0, 16.0])

    assert not _lookahead_free_at(centered, x, 2)


@pytest.mark.parametrize("name", sorted(INDICATORS))
def test_warmup_lengths(name: str) -> None:
    result = INDICATORS[name](np.linspace(50.0, 150.0, 300))

    assert np.isnan(result[: ALL_WARMUP[name]]).all()
    assert not np.isnan(result[ALL_WARMUP[name] :]).any()


# --- Indicateurs ajoutés par F03 (R1) : références sans numpy ------------------------------------

F03_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "features" / "indicators_reference.json"
)
F03_TOL = 1e-9


@pytest.fixture(scope="module")
def f03_reference() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(F03_FIXTURE.read_text(encoding="utf-8"))
    return data


def _assert_close_to(actual: np.ndarray[Any, Any], expected: list[float | None]) -> None:
    assert actual.shape == (len(expected),)
    for index, (value, wanted) in enumerate(zip(actual.tolist(), expected, strict=True)):
        if wanted is None:
            assert math.isnan(value), f"index {index} : NaN attendu, obtenu {value}"
        else:
            assert value == pytest.approx(wanted, abs=F03_TOL), f"index {index}"


@pytest.mark.parametrize("n", [10, 12, 26])
def test_ema_reference_values(f03_reference: dict[str, Any], n: int) -> None:
    _assert_close_to(ema(np.asarray(f03_reference["close"]), n), f03_reference[f"ema{n}"])


def test_ema_warmup() -> None:
    """`NaN` pour `t < n-1` ; à `n-1`, moyenne des `n` premières valeurs ; puis récurrence."""
    x = np.array([1.0, 2.0, 3.0, 4.0, 10.0])

    result = ema(x, 3)

    assert np.isnan(result[:2]).all()
    assert result[2] == pytest.approx(2.0)
    assert result[3] == pytest.approx(0.5 * 4.0 + 0.5 * 2.0)
    assert result[4] == pytest.approx(0.5 * 10.0 + 0.5 * 3.0)


def test_ema_skips_leading_nan() -> None:
    """Les `NaN` de tête sont sautés : première valeur à « premier index fini + n - 1 »."""
    x = np.array([np.nan, np.nan, 1.0, 2.0, 3.0, 4.0])

    result = ema(x, 3)

    assert np.isnan(result[:4]).all()
    np.testing.assert_allclose(result[4:], ema(x[2:], 3)[2:])


def test_ema_nan_after_start_raises() -> None:
    with pytest.raises(ValueError, match="NaN"):
        ema(np.array([1.0, 2.0, np.nan, 4.0]), 2)


@pytest.mark.parametrize("x", [np.array([]), np.array([1.0, 2.0]), np.full(5, np.nan)])
def test_ema_short_or_undefined_series_all_nan(x: np.ndarray[Any, Any]) -> None:
    result = ema(x, 3)

    assert result.shape == x.shape
    assert np.isnan(result).all()


@pytest.mark.parametrize("n", [0, -1])
def test_ema_invalid_window_raises(n: int) -> None:
    with pytest.raises(ValueError, match="fenêtre"):
        ema(np.arange(10.0), n)


def test_ema_input_not_modified() -> None:
    x = np.linspace(1.0, 2.0, 30)
    before = x.copy()

    ema(x, 10)

    np.testing.assert_array_equal(x, before)


def test_macd_reference_values(f03_reference: dict[str, Any]) -> None:
    line, signal, hist = macd(np.asarray(f03_reference["close"]), fast=12, slow=26, signal=9)

    _assert_close_to(line, f03_reference["macd_line"])
    _assert_close_to(signal, f03_reference["macd_signal"])
    _assert_close_to(hist, f03_reference["macd_hist"])


def test_macd_warmup() -> None:
    """Ligne définie à partir de `slow - 1` (25), signal et histogramme à partir de
    `slow + signal - 2` (33)."""
    line, signal, hist = macd(np.linspace(50.0, 80.0, 60))

    assert np.isnan(line[:25]).all()
    assert not np.isnan(line[25:]).any()
    for series in (signal, hist):
        assert np.isnan(series[:33]).all()
        assert not np.isnan(series[33:]).any()


def test_macd_line_is_fast_minus_slow_ema() -> None:
    x = np.linspace(10.0, 30.0, 50) + np.sin(np.arange(50.0))

    line, _signal, _hist = macd(x, fast=3, slow=7, signal=4)

    np.testing.assert_allclose(line, ema(x, 3) - ema(x, 7))


def test_macd_hist_is_line_minus_signal() -> None:
    x = np.linspace(10.0, 30.0, 80) + np.cos(np.arange(80.0))

    line, signal, hist = macd(x)

    np.testing.assert_array_equal(hist, line - signal)
    np.testing.assert_allclose(signal, ema(line, 9))


@pytest.mark.parametrize(("fast", "slow"), [(26, 26), (30, 26)])
def test_macd_fast_ge_slow_raises(fast: int, slow: int) -> None:
    with pytest.raises(ValueError, match="fast"):
        macd(np.arange(1.0, 100.0), fast=fast, slow=slow)


def test_macd_short_series_all_nan() -> None:
    line, signal, hist = macd(np.arange(1.0, 26.0))

    for series in (line, signal, hist):
        assert np.isnan(series).all()


def _ohlc(reference: dict[str, Any]) -> tuple[np.ndarray[Any, Any], ...]:
    return tuple(np.asarray(reference[name]) for name in ("high", "low", "close"))


def test_atr_reference_values(f03_reference: dict[str, Any]) -> None:
    high, low, close = _ohlc(f03_reference)

    _assert_close_to(atr_wilder(high, low, close, 14), f03_reference["atr14"])


def test_atr_warmup() -> None:
    """`NaN` pour `t < n` ; à `n`, moyenne de `TR_1..TR_n` ; puis lissage de Wilder."""
    high = np.array([10.0, 12.0, 13.0, 15.0, 14.0])
    low = np.array([9.0, 10.0, 12.0, 12.0, 13.0])
    close = np.array([9.5, 11.0, 12.5, 14.0, 13.5])
    tr = [12.0 - 9.5, 13.0 - 11.0, 15.0 - 12.0, 14.0 - 13.0]  # TR_1..TR_4

    result = atr_wilder(high, low, close, 3)

    assert np.isnan(result[:3]).all()
    assert result[3] == pytest.approx(sum(tr[:3]) / 3)
    assert result[4] == pytest.approx((result[3] * 2 + tr[3]) / 3)


def test_atr_true_range_uses_previous_close() -> None:
    """Gap haussier : `|h - c_{t-1}|` domine ; gap baissier : `|l - c_{t-1}|` domine."""
    high = np.array([101.0, 111.0, 96.0])
    low = np.array([99.0, 109.0, 94.0])
    close = np.array([100.0, 110.0, 95.0])

    up = atr_wilder(high[:2], low[:2], close[:2], 1)
    down = atr_wilder(high[1:], low[1:], close[1:], 1)

    assert up[1] == pytest.approx(111.0 - 100.0)  # et non h - l = 2
    assert down[1] == pytest.approx(110.0 - 94.0)


@pytest.mark.parametrize("sizes", [(5, 4, 5), (5, 5, 6)])
def test_atr_length_mismatch_raises(sizes: tuple[int, int, int]) -> None:
    high, low, close = (np.ones(size) for size in sizes)

    with pytest.raises(ValueError, match="longueur"):
        atr_wilder(high, low, close, 2)


@pytest.mark.parametrize("length", [0, 1, 14])
def test_atr_short_series_all_nan(length: int) -> None:
    x = np.linspace(10.0, 11.0, length)

    result = atr_wilder(x + 1, x - 1, x, 14)

    assert result.shape == (length,)
    assert np.isnan(result).all()


@pytest.mark.parametrize("n", [0, -2])
def test_atr_invalid_window_raises(n: int) -> None:
    x = np.arange(1.0, 20.0)
    with pytest.raises(ValueError, match="fenêtre"):
        atr_wilder(x + 1, x - 1, x, n)


def test_atr_inputs_not_modified() -> None:
    close = np.linspace(10.0, 20.0, 30)
    high, low = close + 1, close - 1
    before = (high.copy(), low.copy(), close.copy())

    atr_wilder(high, low, close, 14)

    for array, copy in zip((high, low, close), before, strict=True):
        np.testing.assert_array_equal(array, copy)


def test_rolling_max_reference_values(f03_reference: dict[str, Any]) -> None:
    _assert_close_to(
        rolling_max(np.asarray(f03_reference["close"]), 5), f03_reference["rolling_max5"]
    )


@pytest.mark.parametrize("ddof", [0, 1])
def test_rolling_std_reference_values(f03_reference: dict[str, Any], ddof: int) -> None:
    result = rolling_std(np.asarray(f03_reference["close"]), 5, ddof=ddof)

    _assert_close_to(result, f03_reference[f"rolling_std5_ddof{ddof}"])


def test_rolling_std_default_is_population() -> None:
    x = np.array([1.0, 3.0])

    assert rolling_std(x, 2)[1] == pytest.approx(1.0)
    assert rolling_std(x, 2, ddof=1)[1] == pytest.approx(np.sqrt(2.0))


@pytest.mark.parametrize(("n", "ddof"), [(1, 1), (2, 2), (3, 5)])
def test_rolling_std_n_le_ddof_raises(n: int, ddof: int) -> None:
    with pytest.raises(ValueError, match="ddof"):
        rolling_std(np.arange(10.0), n, ddof=ddof)


def test_rolling_std_nan_window_is_nan() -> None:
    """Une fenêtre contenant un `NaN` donne `NaN` : sur `logret_1` (`NaN` en 0), la première
    valeur sur 20 est à l'index 20 (`vol_20`, F03 R2)."""
    x = np.concatenate(([np.nan], np.linspace(0.01, 0.02, 40)))

    result = rolling_std(x, 20, ddof=1)

    assert np.isnan(result[:20]).all()
    assert not np.isnan(result[20:]).any()


def test_rolling_max_nan_window_is_nan() -> None:
    result = rolling_max(np.array([np.nan, 1.0, 3.0, 2.0]), 2)

    assert np.isnan(result[:2]).all()
    np.testing.assert_array_equal(result[2:], [3.0, 3.0])


@pytest.mark.parametrize("length", [0, 1, 4])
def test_rolling_short_series_all_nan(length: int) -> None:
    x = np.linspace(1.0, 2.0, length)

    for result in (rolling_max(x, 5), rolling_std(x, 5)):
        assert result.shape == (length,)
        assert np.isnan(result).all()


@pytest.mark.parametrize("n", [0, -1])
def test_rolling_invalid_window_raises(n: int) -> None:
    for function in (rolling_max, rolling_std):
        with pytest.raises(ValueError, match="fenêtre"):
            function(np.arange(10.0), n)


def test_rolling_inputs_not_modified() -> None:
    x = np.linspace(1.0, 2.0, 30)
    before = x.copy()

    rolling_max(x, 5)
    rolling_std(x, 5, ddof=1)

    np.testing.assert_array_equal(x, before)
