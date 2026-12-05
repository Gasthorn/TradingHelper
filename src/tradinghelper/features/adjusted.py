"""Barres d'un symbole en prix ajustés des dividendes (F03 R2, R3). Module pur, numpy.

Facteur `f_t = adj_close_t / close_t` (contrat §2 : OHLC ajustés des splits seulement,
`adj_close` ajusté des splits et des dividendes) : `open`, `high`, `low` sont multipliés par `f`,
la clôture ajustée est `adj_close`, le volume est utilisé tel que stocké. Partagé par
`features.builder` et `features.labels` : une seule définition de l'ajustement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from tradinghelper.data.market import DateArray, FloatArray, PriceHistory


@dataclass(frozen=True)
class AdjustedBars:
    """Barres `<= until` d'un symbole, en prix ajustés (tableaux de même longueur)."""

    dates: DateArray
    open: FloatArray
    high: FloatArray
    low: FloatArray
    close: FloatArray
    volume: FloatArray


def adjusted_bars(history: PriceHistory, symbol: str, until: date) -> AdjustedBars:
    """Barres de `symbol` de date `<= until` (inclusif, pas forcément une séance), en prix ajustés.

    `history` est un `MarketData` ou une `MarketDataView` : une vue ne contient que des barres
    `<= view.until`, `until` ne peut donc que la restreindre (P1). Les colonnes source ne sont
    pas modifiées. Un symbole inconnu lève `KeyError`.
    """
    dates = history.dates(symbol)
    end = int(np.searchsorted(dates, np.datetime64(until, "D"), side="right"))
    close = history.column(symbol, "close")[:end]
    adj_close = history.column(symbol, "adj_close")[:end]
    factor = adj_close / close
    return AdjustedBars(
        dates=dates[:end].copy(),
        open=history.column(symbol, "open")[:end] * factor,
        high=history.column(symbol, "high")[:end] * factor,
        low=history.column(symbol, "low")[:end] * factor,
        close=adj_close.copy(),
        volume=history.column(symbol, "volume")[:end].copy(),
    )
