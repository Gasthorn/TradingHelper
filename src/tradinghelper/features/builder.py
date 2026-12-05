"""Matrice de features (F03 R2 à R5).

Calcul en numpy, symbole par symbole, sur les barres en prix ajustés (`features.adjusted`).
Toutes les colonnes sont sans unité de prix (ratios, rendements, oscillateurs) et ne lisent que
les barres `<= t` (P1, R3) : aucune normalisation calculée hors de la fenêtre passée.
"""

from __future__ import annotations

import numpy as np

from tradinghelper.data.market import FloatArray
from tradinghelper.features.adjusted import AdjustedBars
from tradinghelper.features.indicators import ema, rsi_wilder, sma

#: Horizons des rendements (`ret_n`, `logret_n`) et fenêtres des ratios SMA / EMA (R2).
RETURN_HORIZONS = (1, 5, 20)
AVERAGE_WINDOWS = (10, 20, 50, 200)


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
    - `rsi_14 = rsi_wilder(c, 14)`.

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
    return features
