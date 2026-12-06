"""Données des tests de `portfolio/` et de `th paper` (F07) : marché synthétique tronquable,
config, fabrique d'entrées."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

from market_fixtures import BENCHMARK, bars_from_closes, make_market, sessions, synthetic_market
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.schemas import Bar

CALENDAR = NyseCalendar()
PAPER_SYMBOLS = ("AAA", "BBB", "CCC")
#: 30 séances NYSE ; `market_until(day)` donne les données dont `last_date` (la date `D`) est
#: `day`.
PAPER_DAYS = sessions(date(2026, 11, 2), 30)
PAPER_MARKET = synthetic_market(PAPER_SYMBOLS, PAPER_DAYS, seed=11)
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)


def market_until(day: date) -> MarketData:
    """Copie physique des données jusqu'à `day` (inclus) : `D = day`."""
    return PAPER_MARKET.truncated(day)


def entry(kind: str = "buy_hold", *, id: str | None = None, **fields: Any) -> StrategyEntry:
    """Entrée de `config/strategies.yaml` ; `random_trader` reçoit `seed: 42` (id `random_s42`)
    par défaut."""
    params: dict[str, Any] = {"seed": 42} if kind == "random_trader" else {}
    default_id = "random_s42" if kind == "random_trader" else kind
    return StrategyEntry(
        id=id or default_id, type=kind, params=fields.pop("params", params), **fields
    )


# --- Marché de l'incrémental == backtest (F07 T18, R5, R15) --------------------------------------

#: Historique long (warm-up des features et entraînement du champion ML), jusqu'au 4 déc. 2026.
INCREMENTAL_DAYS = CALENDAR.sessions(date(2024, 10, 1), date(2026, 12, 4))
#: 10 séances de signal successives ; Thanksgiving (26 nov. 2026) est férié.
INCREMENTAL_WINDOW = CALENDAR.sessions(date(2026, 11, 20), date(2026, 12, 4))
HOLIDAY = date(2026, 11, 26)
#: BBB n'a pas de barre ce jour-là (séance NYSE ouverte).
GAP = ("BBB", date(2026, 11, 24))
#: AAA verse un dividende de 2 % à cette date ex (`adj_close = 0,98 * close` avant).
EX_DATE = date(2026, 12, 1)


def incremental_market() -> MarketData:
    """3 candidats + benchmark sur `INCREMENTAL_DAYS` : marches aléatoires seedées, un jour
    férié, une barre manquante (`GAP`) et un dividende (`EX_DATE`) dans `INCREMENTAL_WINDOW`."""
    rng = np.random.default_rng(23)
    n = len(INCREMENTAL_DAYS)
    prices: dict[str, list[Bar]] = {}
    for k, symbol in enumerate((*PAPER_SYMBOLS, BENCHMARK)):
        closes = 40.0 * (k + 1) * np.exp(np.cumsum(rng.normal(0.0004, 0.015, n)))
        opens = closes * np.exp(rng.normal(0.0, 0.004, n))
        factor = [0.98 if symbol == "AAA" and day < EX_DATE else 1.0 for day in INCREMENTAL_DAYS]
        bars = bars_from_closes(
            INCREMENTAL_DAYS,
            [float(c) for c in closes],
            opens=[float(o) for o in opens],
            adj_closes=[float(c) * f for c, f in zip(closes, factor, strict=True)],
        )
        prices[symbol] = [bar for bar in bars if (symbol, bar[0]) != GAP]
    return make_market(prices, universe=PAPER_SYMBOLS)
