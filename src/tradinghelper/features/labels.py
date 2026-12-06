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
from dataclasses import dataclass
from datetime import date

import numpy as np
import numpy.typing as npt
import pandas as pd

from tradinghelper.data.market import DateArray, FloatArray, PriceHistory
from tradinghelper.features.adjusted import adjusted_bars


def label_name(h: int) -> str:
    """Nom de la série de labels pour l'horizon `h` (`dir_5`)."""
    return f"dir_{h}"


@dataclass(frozen=True)
class DirectionArrays:
    """Labels `dir_h` en tableaux numpy (F06 R2, ADR 0004), triés par date puis symbole.

    - `dates` : `datetime64[D]` ; `symbols` : chaînes numpy (`<U…`) ;
    - `values` : `1.0`, `0.0` ou `NaN` (F03 R6) ;
    - `horizon_end` : date de la ligne `t+1+h` du symbole (`datetime64[D]`), `NaT` exactement là
      où le label est `NaN` (ligne absente ou postérieure à `until`). Sert à la purge (F06 R3).
    """

    dates: DateArray
    symbols: npt.NDArray[np.str_]
    values: FloatArray
    horizon_end: DateArray


def direction_arrays(
    market_data: PriceHistory, until: date, h: int = 5, threshold: float = 0.0
) -> DirectionArrays:
    """Label `dir_h` de chaque barre `<= until` des symboles de l'univers (benchmark exclu).

    `1.0` si `a_open[t+1+h] / a_open[t+1] - 1 > threshold`, `0.0` sinon ; `NaN` si la ligne
    `t+1+h` n'existe pas avant `until` (les `h+1` dernières séances du symbole). Triés comme
    `features.builder.build_arrays`, warm-up compris : l'appelant joint labels et features.
    `ValueError` si `h < 1` ou si `threshold` n'est pas fini.
    """
    if h < 1:
        raise ValueError(f"horizon h invalide : {h} (doit être >= 1)")
    if not math.isfinite(threshold):
        raise ValueError(f"threshold non fini : {threshold!r}")

    dates: list[DateArray] = [np.array([], dtype="datetime64[D]")]
    symbols: list[npt.NDArray[np.str_]] = [np.array([], dtype=np.str_)]
    values: list[FloatArray] = [np.array([], dtype=np.float64)]
    ends: list[DateArray] = [np.array([], dtype="datetime64[D]")]
    for symbol in sorted(market_data.universe):
        bars = adjusted_bars(market_data, symbol, until)
        dates.append(bars.dates)
        symbols.append(np.full(bars.dates.size, symbol))
        values.append(_direction(bars.open, h, threshold))
        ends.append(_horizon_end(bars.dates, h))

    all_dates = np.concatenate(dates).astype("datetime64[D]")
    all_symbols = np.concatenate(symbols)
    order = np.lexsort((all_symbols, all_dates))  # date puis symbole, stable
    return DirectionArrays(
        dates=all_dates[order],
        symbols=all_symbols[order],
        values=np.concatenate(values).astype(np.float64, copy=False)[order],
        horizon_end=np.concatenate(ends).astype("datetime64[D]")[order],
    )


def direction(
    market_data: PriceHistory, until: date, h: int = 5, threshold: float = 0.0
) -> pd.Series:
    """Labels de `direction_arrays` en `Series` nommée `dir_h`, index `(date, symbol)`
    (`datetime.date`, `str`) trié comme `features.builder.build`. `ValueError` si `h < 1` ou si
    `threshold` n'est pas fini.
    """
    arrays = direction_arrays(market_data, until, h, threshold)
    index = pd.MultiIndex.from_arrays(
        [arrays.dates.astype(object), arrays.symbols.astype(object)], names=["date", "symbol"]
    )
    return pd.Series(arrays.values, index=index, name=label_name(h), dtype=np.float64)


def _horizon_end(dates: DateArray, h: int) -> DateArray:
    """Date de la ligne `t+1+h` de chaque ligne `t` ; `NaT` pour les `h+1` dernières."""
    ends: DateArray = np.full(dates.shape, np.datetime64("NaT", "D"))
    count = dates.size - (h + 1)
    if count > 0:
        ends[:count] = dates[1 + h :]
    return ends


def _direction(adjusted_open: FloatArray, h: int, threshold: float) -> FloatArray:
    """Labels d'un symbole : `NaN` pour les `h+1` dernières lignes."""
    labels: FloatArray = np.full(adjusted_open.shape, np.nan)
    count = adjusted_open.size - (h + 1)
    if count > 0:
        entry = adjusted_open[1 : 1 + count]
        exit_ = adjusted_open[1 + h : 1 + h + count]
        labels[:count] = np.where(exit_ / entry - 1.0 > threshold, 1.0, 0.0)
    return labels
