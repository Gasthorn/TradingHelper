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


#: Fixture des baselines dans le moteur (F05 T15) : séances, candidats, date ex du dividende.
BASELINE_DAYS = sessions(date(2023, 1, 3), 260)
BASELINE_SYMBOLS = ("AAA", "BBB", "CCC")
BASELINE_LATE = "CCC"
BASELINE_EX_DATE = BASELINE_DAYS[120]


def baseline_market() -> MarketData:
    """Marché des baselines (F05) : 3 candidats + benchmark sur 260 séances, tendances
    sinusoïdales bruitées (croisements SMA50/SMA200 après la 200e barre).

    - `BASELINE_LATE` (CCC) n'a pas de barre à la première séance ;
    - AAA verse un dividende de 2 % à `BASELINE_EX_DATE` (`adj_close = 0,98 * close` avant).
    """
    rng = np.random.default_rng(17)
    n = len(BASELINE_DAYS)
    t = np.arange(n)
    prices: dict[str, list[Bar]] = {BENCHMARK: flat_bars(BASELINE_DAYS, 400.0)}
    for k, symbol in enumerate(BASELINE_SYMBOLS):
        trend = 0.25 * np.sin(2 * np.pi * t / (110 + 25 * k) + k)
        closes = 50.0 * (k + 1) * np.exp(trend + np.cumsum(rng.normal(0.0, 0.01, n)))
        opens = closes * np.exp(rng.normal(0.0, 0.004, n))
        factors = [
            0.98 if symbol == "AAA" and day < BASELINE_EX_DATE else 1.0 for day in BASELINE_DAYS
        ]
        bars = bars_from_closes(
            BASELINE_DAYS,
            [float(c) for c in closes],
            opens=[float(o) for o in opens],
            adj_closes=[float(c) * f for c, f in zip(closes, factors, strict=True)],
        )
        prices[symbol] = bars[1:] if symbol == BASELINE_LATE else bars
    return make_market(prices, universe=BASELINE_SYMBOLS)


def gbm_market(
    symbols: Sequence[str],
    days: Sequence[date],
    *,
    mu: float,
    sigma: float,
    seed: int,
    start: float = 100.0,
) -> MarketData:
    """Marché en marche géométrique seedée (F05 T20) : même dérive `mu` et volatilité `sigma`
    journalières pour chaque symbole de `symbols` et pour le benchmark ; ouverture = clôture de la
    veille, aucun dividende (`adj_close = close`)."""
    rng = np.random.default_rng(seed)
    n = len(days)
    prices: dict[str, list[Bar]] = {}
    for symbol in [*symbols, BENCHMARK]:
        log_returns = rng.normal(mu - sigma**2 / 2, sigma, n)
        closes = start * np.exp(np.cumsum(log_returns))
        opens = np.concatenate(([start], closes[:-1]))
        prices[symbol] = bars_from_closes(
            days, [float(c) for c in closes], opens=[float(o) for o in opens]
        )
    return make_market(prices, universe=symbols)
