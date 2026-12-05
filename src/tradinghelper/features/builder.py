"""Matrice de features (F03 R2 à R5).

Calcul en numpy, symbole par symbole, sur les barres en prix ajustés (`features.adjusted`).
Toutes les colonnes sont sans unité de prix (ratios, rendements, oscillateurs) et ne lisent que
les barres `<= t` (P1, R3) : aucune normalisation calculée hors de la fenêtre passée.
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np

from tradinghelper.data.market import FloatArray
from tradinghelper.features.adjusted import AdjustedBars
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

#: Version du jeu de features (décision Q6) : incrémentée à tout changement de la liste
#: `FEATURE_COLUMNS` ou d'une définition. F06 l'enregistre dans `model_card.json`.
FEATURE_SET_VERSION: Final = 1

#: Colonnes du benchmark (R2, décision Q8), jointes par date aux lignes des symboles.
BENCHMARK_COLUMNS: Final[tuple[str, ...]] = ("spy_ret_1", "spy_ret_5", "spy_ret_20", "spy_vol_20")

#: Les 28 colonnes de la matrice, dans l'ordre de R2 : 24 propres au symbole, puis le benchmark.
FEATURE_COLUMNS: Final[tuple[str, ...]] = (
    "ret_1", "ret_5", "ret_20", "logret_1", "logret_5", "logret_20",
    "close_sma_10", "close_sma_20", "close_sma_50", "close_sma_200",
    "close_ema_10", "close_ema_20", "close_ema_50", "close_ema_200",
    "rsi_14", "macd", "macd_signal", "macd_hist", "bb_pctb_20", "bb_width_20",
    "atr_14", "vol_20", "volume_rel_20", "drawdown_252",
    *BENCHMARK_COLUMNS,
)  # fmt: skip

#: Horizons des rendements (`ret_n`, `logret_n`) et fenêtres des ratios SMA / EMA (R2).
RETURN_HORIZONS = (1, 5, 20)
AVERAGE_WINDOWS = (10, 20, 50, 200)

#: Amendement A1 : bandes de Bollinger « confondues » si `haut - bas <= 1e-9 * milieu`.
#: L'écart-type numpy d'une fenêtre constante n'est pas exactement nul (20 * 0,1 → 1,4e-17).
BB_FLAT_TOLERANCE: Final = 1e-9

#: Annualisation de la volatilité réalisée (`vol_20`).
SESSIONS_PER_YEAR: Final = 252


def _lag_ratio(x: FloatArray, n: int) -> FloatArray:
    """`x_t / x_{t-n}`, `NaN` pour `t < n`."""
    out: FloatArray = np.full(x.shape, np.nan)
    if x.size > n:
        out[n:] = x[n:] / x[:-n]
    return out


def symbol_features(bars: AdjustedBars) -> dict[str, FloatArray]:
    """Colonnes propres au symbole, dans l'ordre de R2 (`c` = clôture ajustée) :

    - `ret_n = c_t / c_{t-n} - 1` et `logret_n = ln(c_t / c_{t-n})`, `n` ∈ {1, 5, 20} ;
    - `close_sma_n = c_t / sma(c, n)_t - 1` et `close_ema_n = c_t / ema(c, n)_t - 1`,
      `n` ∈ {10, 20, 50, 200} ;
    - `rsi_14 = rsi_wilder(c, 14)` ;
    - `macd`, `macd_signal`, `macd_hist` : sorties de `macd(c, 12, 26, 9)` divisées par `c_t` ;
    - `bb_pctb_20 = (c_t - bas) / (haut - bas)` et `bb_width_20 = (haut - bas) / milieu` de
      `bollinger(c, 20, 2)` ; `0.5` et `0` si les bandes sont confondues (`BB_FLAT_TOLERANCE`) ;
    - `atr_14 = atr_wilder(a_high, a_low, c, 14)_t / c_t` ;
    - `vol_20` : écart-type (`ddof=1`) de `logret_1` sur `t-19..t`, * `√252` ;
    - `volume_rel_20 = volume_t / moyenne(volume_{t-19..t})`, `NaN` si la moyenne est nulle ;
    - `drawdown_252 = c_t / max(c_{t-251..t}) - 1`.

    Chaque tableau a la longueur des barres ; `NaN` pendant le warm-up.
    """
    c = bars.close
    features: dict[str, FloatArray] = {}
    ratios = {n: _lag_ratio(c, n) for n in RETURN_HORIZONS}
    for n in RETURN_HORIZONS:
        features[f"ret_{n}"] = ratios[n] - 1.0
    for n in RETURN_HORIZONS:
        features[f"logret_{n}"] = np.log(ratios[n])
    for n in AVERAGE_WINDOWS:
        features[f"close_sma_{n}"] = c / sma(c, n) - 1.0
    for n in AVERAGE_WINDOWS:
        features[f"close_ema_{n}"] = c / ema(c, n) - 1.0
    features["rsi_14"] = rsi_wilder(c, 14)
    for name, series in zip(("macd", "macd_signal", "macd_hist"), macd(c, 12, 26, 9), strict=True):
        features[name] = series / c
    features.update(_bollinger_features(c))
    features["atr_14"] = atr_wilder(bars.high, bars.low, c, 14) / c
    features["vol_20"] = _realized_volatility(features["logret_1"])
    features["volume_rel_20"] = _relative_volume(bars.volume, 20)
    features["drawdown_252"] = c / rolling_max(c, 252) - 1.0
    return features


def benchmark_features(bars: AdjustedBars) -> dict[str, FloatArray]:
    """Colonnes `spy_*` calculées sur les barres du benchmark, mêmes définitions que `ret_1`,
    `ret_5`, `ret_20` et `vol_20` (R2) ; `NaN` pendant le warm-up."""
    c = bars.close
    features = {f"spy_ret_{n}": _lag_ratio(c, n) - 1.0 for n in RETURN_HORIZONS}
    features["spy_vol_20"] = _realized_volatility(np.log(_lag_ratio(c, 1)))
    return features


def _realized_volatility(logret_1: FloatArray) -> FloatArray:
    """Écart-type (`ddof=1`) de `logret_1` sur 20 séances, annualisé par `√252`."""
    return rolling_std(logret_1, 20, ddof=1) * math.sqrt(SESSIONS_PER_YEAR)


def _bollinger_features(c: FloatArray) -> dict[str, FloatArray]:
    middle, upper, lower = bollinger(c, 20, 2.0)
    width = upper - lower
    flat = width <= BB_FLAT_TOLERANCE * middle  # faux pendant le warm-up (NaN)
    with np.errstate(divide="ignore", invalid="ignore"):
        pctb = np.where(flat, 0.5, (c - lower) / width)
        relative_width = np.where(flat, 0.0, width / middle)
    return {"bb_pctb_20": pctb, "bb_width_20": relative_width}


def _relative_volume(volume: FloatArray, n: int) -> FloatArray:
    mean = sma(volume, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        relative: FloatArray = np.where(mean > 0, volume / mean, np.nan)
    return relative
