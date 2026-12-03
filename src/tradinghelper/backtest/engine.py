"""Moteur de backtest (F04 R6-R14) : une seule boucle, séance par séance, pour le backtest et le
paper trading (P2).

Pour chaque séance NYSE `t` simulée :
1. dividendes dont la date ex est `t` (R12) ;
2. exécution à l'ouverture des ordres décidés à la séance précédente (R9) ;
3. valorisation à la clôture de référence et ajout de `(t, E_t, cash_t)` à la courbe (R7) ;
4. décision de la stratégie sur une vue limitée à `t` (P1), transformée en ordres (R8).

Les données sont alignées une fois sur la grille des séances (matrices `séances x symboles`) :
la boucle ne fait que des lectures indexées (R21).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Final

import numpy as np

from tradinghelper.backtest.state import PortfolioState, Position
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.strategies.base import DecisionContext, validate_weights

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from tradinghelper.config import BacktestConfig
    from tradinghelper.data.market import FloatArray, MarketData
    from tradinghelper.strategies.base import Strategy

#: Seuil de détection d'un dividende : `1 - f_{t-1} / f_t` (R12).
DIVIDEND_MIN_RATIO: Final = 5e-4
#: Écart relatif de `last_close` toléré à la reprise avant de conclure à un split (R14).
SPLIT_REVISION_TOLERANCE: Final = 0.01


class EngineError(ValueError):
    """Arguments ou état incompatibles avec une simulation (R6, R8, R13, R14)."""


@dataclass(frozen=True)
class _Aligned:
    """Prix alignés sur les séances simulées : une ligne par séance, une colonne par symbole.

    - `open` : ouverture du symbole à la séance, `NaN` s'il n'a pas de barre ce jour-là ;
    - `close` : clôture de référence `c_s(t)` (dernière clôture de date `<= t`, y compris
      antérieure à la première séance simulée), `NaN` si aucune barre `<= t`.
    """

    column: Mapping[str, int]
    open: FloatArray
    close: FloatArray

    @classmethod
    def build(cls, market: MarketData, days: Sequence[date]) -> _Aligned:
        grid = np.array(days, dtype="datetime64[D]")
        symbols = market.symbols
        opens = np.full((len(days), len(symbols)), np.nan)
        closes = np.full((len(days), len(symbols)), np.nan)
        for j, symbol in enumerate(symbols):
            dates = market.dates(symbol)
            if dates.size == 0:
                continue
            last = np.searchsorted(dates, grid, side="right") - 1
            known = last >= 0
            closes[known, j] = market.column(symbol, "close")[last[known]]
            exact = known & (dates[np.maximum(last, 0)] == grid)
            opens[exact, j] = market.column(symbol, "open")[last[exact]]
        return cls(column={s: j for j, s in enumerate(symbols)}, open=opens, close=closes)


def _simulated_sessions(
    market: MarketData,
    first: date,
    end: date,
    calendar: NyseCalendar,
) -> list[date]:
    last_date = market.last_date
    if last_date is None:
        raise EngineError("aucune séance simulable : données de marché vides")
    try:
        days = calendar.sessions(first, min(end, last_date))
    except ValueError as exc:
        raise EngineError(str(exc)) from exc
    if not days:
        raise EngineError(
            f"aucune séance simulable entre {first.isoformat()} et {end.isoformat()} "
            f"(dernière date des données : {last_date.isoformat()})"
        )
    return days


def _equity(cash: float, quantities: Mapping[str, int], closes: Mapping[str, float]) -> float:
    """`cash + somme(qty * clôture)`, dans l'ordre des symboles (même calcul que le contrat §3)."""
    return cash + sum(qty * closes[symbol] for symbol, qty in sorted(quantities.items()))


def run(
    strategy: Strategy,
    market_data: MarketData,
    start: date | None,
    end: date,
    config: BacktestConfig,
    state: PortfolioState | None = None,
    *,
    calendar: NyseCalendar | None = None,
) -> PortfolioState:
    """Simule les séances NYSE de `[start, end]` (bornées par `market_data.last_date`).

    Sans `state` : nouveau portefeuille né à la première séance `>= start`. Avec `state` :
    reprise à la séance qui suit `state.as_of` (`start` doit valoir `None`). L'état reçu n'est
    jamais modifié : un nouvel état est renvoyé.
    """
    calendar = calendar or NyseCalendar()
    if state is None:
        if start is None:
            raise EngineError("`start` est obligatoire sans `state`")
        if start > end:
            raise EngineError(f"start {start.isoformat()} postérieur à end {end.isoformat()}")
        days = _simulated_sessions(market_data, start, end, calendar)
        state = PortfolioState.initial(strategy.id, days[0], config.initial_capital, strategy.seed)
    else:
        if start is not None:
            raise EngineError("`start` doit valoir None à la reprise d'un `state`")
        first = state.inception if state.as_of is None else state.as_of + timedelta(days=1)
        days = _simulated_sessions(market_data, first, end, calendar)

    missing = sorted({p.symbol for p in state.positions} - set(market_data.symbols))
    if missing:
        raise EngineError(f"symboles détenus absents des données de marché : {', '.join(missing)}")
    if state.pending_orders:
        raise NotImplementedError("exécution des ordres en attente : F04 T15")

    aligned = _Aligned.build(market_data, days)
    cash = state.cash
    quantities = {p.symbol: p.qty for p in state.positions}
    avg_costs = {p.symbol: p.avg_cost for p in state.positions}
    curve = list(state.equity_curve)
    closes: dict[str, float] = {}

    for i, day in enumerate(days):
        # 1. Dividendes (R12) et 2. exécution à l'ouverture (R9) : tâches suivantes de F04.
        # 3. Valorisation à la clôture de référence (R7).
        closes = {s: float(aligned.close[i, aligned.column[s]]) for s in quantities}
        undefined = sorted(s for s, c in closes.items() if np.isnan(c))
        if undefined:
            raise EngineError(
                f"{day.isoformat()} : aucune clôture de référence pour {', '.join(undefined)}"
            )
        equity = _equity(cash, quantities, closes)
        curve.append((day, equity, cash))
        # 4. Décision (P1 : vue limitée à `day`).
        weights = (
            {s: qty * closes[s] / equity for s, qty in quantities.items()} if equity > 0 else {}
        )
        ctx = DecisionContext(
            date=day,
            data=market_data.view(day),
            cash=cash,
            positions=quantities,
            weights=weights,
            equity=equity,
        )
        target = strategy.decide(ctx)
        if target is not None:
            validate_weights(target, market_data.tradable)
            raise NotImplementedError("poids cibles -> ordres : F04 T14")

    return dataclasses.replace(
        state,
        as_of=days[-1],
        cash=cash,
        positions=tuple(
            Position(symbol=s, qty=qty, avg_cost=avg_costs[s], last_close=closes[s])
            for s, qty in quantities.items()
        ),
        equity_curve=tuple(curve),
        pending_orders=(),
    )
