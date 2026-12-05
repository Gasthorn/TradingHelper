"""Indicateurs techniques purs (F08 R7, R8 ; repris et étendus par F03 R1, R3).

Conventions communes :
- entrée : série 1-D de prix (`float64`), du plus ancien au plus récent, jamais modifiée ;
- sortie : tableau de même longueur, `NaN` tant que la fenêtre est incomplète (warm-up) ;
- la valeur à l'index `t` ne dépend que des valeurs d'index `<= t` (fenêtres passées, P1).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
from numpy.lib.stride_tricks import sliding_window_view

FloatArray = npt.NDArray[np.float64]


def _as_series(x: npt.ArrayLike) -> FloatArray:
    series: FloatArray = np.asarray(x, dtype=np.float64)
    if series.ndim != 1:
        raise ValueError(f"série à 1 dimension attendue (reçu {series.ndim} dimensions)")
    return series


def _check_window(n: int) -> None:
    if n < 1:
        raise ValueError(f"taille de fenêtre invalide : {n} (doit être >= 1)")


def _windows(series: FloatArray, n: int) -> npt.NDArray[Any]:
    """Vue (sans copie) des fenêtres `series[t-n+1 .. t]` pour `t >= n-1`."""
    return sliding_window_view(series, n)


def sma(x: npt.ArrayLike, n: int) -> FloatArray:
    """Moyenne mobile simple sur `n` valeurs : `NaN` pour `t < n-1`.

    Moyenne de chaque fenêtre (et non somme cumulée) pour éviter toute dérive flottante.
    Chemin rapide quand la série compte exactement `n` valeurs (une seule fenêtre : moyenne de la
    série entière, identique bit à bit, sans le coût fixe de `sliding_window_view` ; F05 R11).
    """
    _check_window(n)
    series = _as_series(x)
    out: FloatArray = np.full(series.shape, np.nan)
    if series.size == n:
        out[-1] = series.mean()
    elif series.size > n:
        out[n - 1 :] = _windows(series, n).mean(axis=1)
    return out


def bollinger(
    x: npt.ArrayLike, n: int = 20, k: float = 2.0
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Bandes de Bollinger `(milieu, haut, bas)` : milieu = `sma(x, n)`, bandes à `± k * std`,
    `std` = écart-type de **population** (`ddof=0`) sur la même fenêtre. `NaN` pour `t < n-1`."""
    _check_window(n)
    series = _as_series(x)
    middle = sma(series, n)
    std: FloatArray = np.full(series.shape, np.nan)
    if series.size >= n:
        std[n - 1 :] = _windows(series, n).std(axis=1, ddof=0)
    return middle, middle + k * std, middle - k * std


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0.0:
        return 50.0 if avg_gain == 0.0 else 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def rsi_wilder(x: npt.ArrayLike, n: int = 14) -> FloatArray:
    """RSI de Wilder sur `n` variations : `NaN` pour `t < n` (il faut `n + 1` prix).

    À `t = n` : moyennes simples des `n` premières hausses et baisses ; ensuite lissage de
    Wilder `moyenne = (moyenne_précédente * (n - 1) + valeur) / n`. Perte moyenne nulle → 100 ;
    gain et perte moyens nuls → 50. La récurrence ne lit que le passé (P1).
    """
    _check_window(n)
    series = _as_series(x)
    out: FloatArray = np.full(series.shape, np.nan)
    if series.size <= n:
        return out
    delta = np.diff(series)
    gains = np.clip(delta, 0.0, None)
    losses = np.clip(-delta, 0.0, None)
    avg_gain = float(gains[:n].mean())
    avg_loss = float(losses[:n].mean())
    out[n] = _rsi_value(avg_gain, avg_loss)
    for t in range(n + 1, series.size):
        avg_gain = (avg_gain * (n - 1) + float(gains[t - 1])) / n
        avg_loss = (avg_loss * (n - 1) + float(losses[t - 1])) / n
        out[t] = _rsi_value(avg_gain, avg_loss)
    return out


def ema(x: npt.ArrayLike, n: int) -> FloatArray:
    """Moyenne mobile exponentielle sur `n` valeurs, `alpha = 2 / (n + 1)` (F03, Définitions).

    Les `NaN` de tête sont sautés (ligne MACD avant la signal, F03 R1) : soit `s` le premier
    index fini ; la première valeur, à `s + n - 1`, est la moyenne simple de `x[s : s + n]` ;
    ensuite `ema_t = alpha·x_t + (1 - alpha)·ema_{t-1}`. `NaN` avant, et partout si la série définie
    compte moins de `n` valeurs. Un `NaN` après `s` lève `ValueError`. La récurrence ne lit que
    le passé (P1).
    """
    _check_window(n)
    series = _as_series(x)
    out: FloatArray = np.full(series.shape, np.nan)
    finite = ~np.isnan(series)
    if not finite.any():
        return out
    start = int(np.argmax(finite))
    if not finite[start:].all():
        raise ValueError("NaN après le début de la série : EMA indéfinie")
    if series.size - start < n:
        return out
    alpha = 2.0 / (n + 1)
    current = float(series[start : start + n].mean())
    out[start + n - 1] = current
    for t in range(start + n, series.size):
        current = alpha * float(series[t]) + (1.0 - alpha) * current
        out[t] = current
    return out


def macd(
    x: npt.ArrayLike, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """MACD `(ligne, signal, histogramme)` (F03 R1).

    Ligne = `ema(x, fast) - ema(x, slow)`, définie à partir de `slow - 1` ; signal = `ema` de la
    ligne sur ses valeurs définies, à partir de `slow + signal - 2` ; histogramme = ligne - signal.
    `ValueError` si `fast >= slow`.
    """
    if fast >= slow:
        raise ValueError(f"MACD : fast ({fast}) doit être < slow ({slow})")
    series = _as_series(x)
    line: FloatArray = ema(series, fast) - ema(series, slow)
    signal_line = ema(line, signal)
    return line, signal_line, line - signal_line


def atr_wilder(
    high: npt.ArrayLike, low: npt.ArrayLike, close: npt.ArrayLike, n: int = 14
) -> FloatArray:
    """Average True Range de Wilder sur `n` séances (F03 R1).

    Vrai range `TR_t = max(h_t - l_t, |h_t - c_{t-1}|, |l_t - c_{t-1}|)`, défini à partir de
    `t = 1`. À `t = n` : moyenne simple de `TR_1..TR_n` ; ensuite
    `atr_t = (atr_{t-1} * (n - 1) + TR_t) / n`. `NaN` pour `t < n`. `ValueError` si les trois
    séries n'ont pas la même longueur.
    """
    _check_window(n)
    h, lo, c = _as_series(high), _as_series(low), _as_series(close)
    if not h.size == lo.size == c.size:
        raise ValueError(f"longueurs différentes : high {h.size}, low {lo.size}, close {c.size}")
    out: FloatArray = np.full(c.shape, np.nan)
    if c.size <= n:
        return out
    previous = c[:-1]
    true_range = np.maximum.reduce(
        [h[1:] - lo[1:], np.abs(h[1:] - previous), np.abs(lo[1:] - previous)]
    )  # true_range[i] = TR_{i+1}
    current = float(true_range[:n].mean())
    out[n] = current
    for t in range(n + 1, c.size):
        current = (current * (n - 1) + float(true_range[t - 1])) / n
        out[t] = current
    return out


def rolling_max(x: npt.ArrayLike, n: int) -> FloatArray:
    """Maximum de la fenêtre `x[t-n+1 .. t]` (F03 R1) : `NaN` pour `t < n-1`, et pour toute
    fenêtre contenant un `NaN`."""
    _check_window(n)
    series = _as_series(x)
    out: FloatArray = np.full(series.shape, np.nan)
    if series.size >= n:
        out[n - 1 :] = _windows(series, n).max(axis=1)
    return out


def rolling_std(x: npt.ArrayLike, n: int, ddof: int = 0) -> FloatArray:
    """Écart-type de la fenêtre `x[t-n+1 .. t]` avec `ddof` degrés retirés (F03 R1) : `NaN` pour
    `t < n-1`, et pour toute fenêtre contenant un `NaN`. `ValueError` si `n <= ddof`."""
    _check_window(n)
    if n <= ddof:
        raise ValueError(f"fenêtre {n} trop petite pour ddof={ddof} (n > ddof attendu)")
    series = _as_series(x)
    out: FloatArray = np.full(series.shape, np.nan)
    if series.size >= n:
        out[n - 1 :] = _windows(series, n).std(axis=1, ddof=ddof)
    return out
