"""Constructeurs de `MarketData` pour les tests de F04 (aucun réseau, aucun fichier).

Les barres respectent le contrat §2 (prix arrondis à 4 décimales, OHLC cohérents) pour pouvoir
aussi être écrites sur disque (`tests/synthetic.py`) et relues par `load_market_data`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import numpy as np

from synthetic import synthetic_bars
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.schemas import Bar

CALENDAR = NyseCalendar()
BENCHMARK = "SPY"


def sessions(start: date, count: int) -> list[date]:
    """`count` séances NYSE consécutives à partir de la première séance `>= start`."""
    first = CALENDAR.sessions(start, start + timedelta(days=10))[0]
    return [CALENDAR.shift(first, i) for i in range(count)]


def bars_from_closes(
    days: Sequence[date],
    closes: Sequence[float],
    *,
    opens: Sequence[float] | None = None,
    adj_closes: Sequence[float] | None = None,
    volume: int = 1_000_000,
) -> list[Bar]:
    """Barres construites à partir des clôtures ; `open` = clôture sauf `opens` ; `high`/`low`
    encadrent `open` et `close` ; `adj_close` = clôture sauf `adj_closes`."""
    opens = closes if opens is None else opens
    adj_closes = closes if adj_closes is None else adj_closes
    bars: list[Bar] = []
    for day, o, c, a in zip(days, opens, closes, adj_closes, strict=True):
        o, c, a = round(o, 4), round(c, 4), round(a, 4)
        bars.append((day, o, max(o, c), min(o, c), c, a, volume))
    return bars


def flat_bars(days: Sequence[date], price: float = 100.0) -> list[Bar]:
    """Cours constant : aucun rendement, aucun dividende."""
    return bars_from_closes(days, [price] * len(days))


def rewrite_split(bars: Sequence[Bar], effective: date, ratio: float) -> list[Bar]:
    """Historique réécrit après un split `ratio` pour 1 effectif à `effective` (F01 R4) : prix
    des barres antérieures divisés par `ratio` (4 décimales), volumes multipliés."""
    rewritten: list[Bar] = []
    for day, o, h, lo, c, a, volume in bars:
        if day < effective:
            o, h, lo, c, a = (round(x / ratio, 4) for x in (o, h, lo, c, a))
            volume = round(volume * ratio)
        rewritten.append((day, o, h, lo, c, a, volume))
    return rewritten


def make_market(
    prices: Mapping[str, Sequence[Bar]],
    *,
    universe: Sequence[str] | None = None,
    benchmark: str = BENCHMARK,
    missing: Sequence[str] = (),
) -> MarketData:
    """`MarketData` ; univers par défaut = symboles chargés sauf le benchmark, plus `missing`."""
    if universe is None:
        universe = [*(symbol for symbol in prices if symbol != benchmark), *missing]
    return MarketData.from_prices(prices, benchmark=benchmark, universe=universe, missing=missing)


def synthetic_market(symbols: Sequence[str], days: Sequence[date], seed: int = 0) -> MarketData:
    """Marché synthétique seedé : un fichier par symbole de `symbols` + benchmark."""
    rng = np.random.default_rng(seed)
    prices = {symbol: synthetic_bars(days, rng) for symbol in [*symbols, BENCHMARK]}
    return make_market(prices, universe=symbols)
