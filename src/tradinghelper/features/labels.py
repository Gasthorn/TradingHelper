"""Label de direction `dir_h` (F03 R6, R7).

Un ordre décidé à la clôture de `t` s'exécute à l'ouverture de `t+1` (P1) : le label mesure le
rendement capturable `a_open[t+1+h] / a_open[t+1] - 1` sur les ouvertures ajustées
(`features.adjusted`). `t+1` et `t+1+h` sont des lignes du symbole (décision Q7). Seules les
barres `<= until` sont lues : un label dont la ligne `t+1+h` est postérieure à `until` vaut
`NaN`, même si les données vont au-delà (walk-forward sans fuite vers la période de test).

Les labels lisent le futur de `t` par construction : ils ne servent qu'à l'entraînement
(`Strategy.fit`) et ne sont jamais exposés à `decide` (R7). Rien n'est écrit sur disque (R8).
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from tradinghelper.data.market import FloatArray, PriceHistory
from tradinghelper.features.adjusted import adjusted_bars


def label_name(h: int) -> str:
    """Nom de la série de labels pour l'horizon `h` (`dir_5`)."""
    return f"dir_{h}"


def direction(
    market_data: PriceHistory, until: date, h: int = 5, threshold: float = 0.0
) -> pd.Series:
    """Label `dir_h` de chaque barre `<= until` des symboles de l'univers (benchmark exclu).

    `1.0` si `a_open[t+1+h] / a_open[t+1] - 1 > threshold`, `0.0` sinon ; `NaN` si la ligne
    `t+1+h` n'existe pas avant `until` (les `h+1` dernières séances du symbole). Index
    `(date, symbol)` trié comme `features.builder.build`, warm-up compris : l'appelant joint
    labels et features. `ValueError` si `h < 1` ou si `threshold` n'est pas fini.
    """
    if h < 1:
        raise ValueError(f"horizon h invalide : {h} (doit être >= 1)")
    if not math.isfinite(threshold):
        raise ValueError(f"threshold non fini : {threshold!r}")

    dates: list[np.ndarray] = []
    symbols: list[np.ndarray] = []
    values: list[FloatArray] = []
    for symbol in sorted(market_data.universe):
        bars = adjusted_bars(market_data, symbol, until)
        dates.append(bars.dates)
        symbols.append(np.full(bars.dates.size, symbol, dtype=object))
        values.append(_direction(bars.open, h, threshold))

    all_dates = np.concatenate(dates) if dates else np.array([], dtype="datetime64[D]")
    all_symbols = np.concatenate(symbols) if symbols else np.array([], dtype=object)
    all_values = np.concatenate(values) if values else np.array([], dtype=np.float64)
    order = np.lexsort((all_symbols.astype(str), all_dates))  # date puis symbole, stable
    index = pd.MultiIndex.from_arrays(
        [all_dates[order].astype(object), all_symbols[order]], names=["date", "symbol"]
    )
    return pd.Series(all_values[order], index=index, name=label_name(h), dtype=np.float64)


def _direction(adjusted_open: FloatArray, h: int, threshold: float) -> FloatArray:
    """Labels d'un symbole : `NaN` pour les `h+1` dernières lignes."""
    labels: FloatArray = np.full(adjusted_open.shape, np.nan)
    count = adjusted_open.size - (h + 1)
    if count > 0:
        entry = adjusted_open[1 : 1 + count]
        exit_ = adjusted_open[1 + h : 1 + h + count]
        labels[:count] = np.where(exit_ / entry - 1.0 > threshold, 1.0, 0.0)
    return labels
