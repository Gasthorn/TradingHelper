"""Données des tests de `portfolio/` et de `th paper` (F07) : marché synthétique tronquable,
config, fabrique d'entrées."""

from __future__ import annotations

from datetime import date
from typing import Any

from market_fixtures import sessions, synthetic_market
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData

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
