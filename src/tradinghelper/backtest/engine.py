"""Moteur de backtest (F04 R6-R14) : une seule boucle, séance par séance, pour le backtest et le
paper trading (P2).

Pour chaque séance NYSE `t` simulée :
1. dividendes dont la date ex est `t` (R12) ;
2. exécution à l'ouverture des ordres décidés à la séance précédente (R9) ;
3. valorisation à la clôture de référence et ajout de `(t, E_t, cash_t)` à la courbe (R7) ;
4. décision de la stratégie sur une vue limitée à `t` (P1), transformée en ordres (R8), puis
   appel de l'observateur facultatif `on_decision` (F04 A7, ADR 0005).

Les données sont alignées une fois sur la grille des séances (matrices `séances x symboles`) :
la boucle ne fait que des lectures indexées (R21).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from typing import TYPE_CHECKING, Final

import numpy as np

from tradinghelper.backtest.costs import (
    CASH_DECIMALS,
    cash_after_buy,
    cash_after_sell,
    execution_price,
    fees,
    fit_buys_to_cash,
)
from tradinghelper.backtest.state import Event, PendingOrder, PortfolioState, Position, Trade
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.strategies.base import DecisionContext, validate_weights

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from tradinghelper.config import BacktestConfig
    from tradinghelper.data.market import FloatArray, MarketData
    from tradinghelper.strategies.base import Strategy, TargetWeights

#: Observateur de décision (F04 A7, ADR 0005) : appelé à la fin de l'étape 4 de chaque séance
#: simulée avec le contexte, le résultat de `decide` et les ordres en attente créés à cette séance
#: (`()` si `decide` renvoie `None`). En lecture seule : il ne modifie ni l'état ni la décision.
type DecisionObserver = Callable[
    [DecisionContext, TargetWeights | None, tuple[PendingOrder, ...]], None
]

#: Seuil de détection d'un dividende : `1 - f_{t-1} / f_t` (R12).
DIVIDEND_MIN_RATIO: Final = 5e-4
#: Écart relatif de `last_close` toléré à la reprise avant de conclure à un split (R14).
SPLIT_REVISION_TOLERANCE: Final = 0.01


class EngineError(ValueError):
    """Arguments ou état incompatibles avec une simulation (R6, R8, R13, R14)."""


def _dividends_per_share(market: MarketData, symbol: str) -> FloatArray:
    """Dividende par action à chaque ligne du symbole (R12, ADR 0002).

    Avec `f = adj_close / close` et `k - 1` la ligne précédente du symbole (quel que soit l'écart
    de séances) : `D_k = close_{k-1} * (1 - f_{k-1} / f_k)` si `1 - f_{k-1} / f_k >
    DIVIDEND_MIN_RATIO`, 0 sinon (bruit d'arrondi d'`adj_close`). Première ligne : 0.
    """
    close = market.column(symbol, "close")
    factor = market.column(symbol, "adj_close") / close
    per_share = np.zeros(close.size)
    if close.size > 1:
        ratio = 1.0 - factor[:-1] / factor[1:]
        per_share[1:] = np.where(ratio > DIVIDEND_MIN_RATIO, close[:-1] * ratio, 0.0)
    return per_share


@dataclass(frozen=True)
class _Aligned:
    """Prix alignés sur les séances simulées : une ligne par séance, une colonne par symbole.

    - `open` : ouverture du symbole à la séance, `NaN` s'il n'a pas de barre ce jour-là ;
    - `close` : clôture de référence `c_s(t)` (dernière clôture de date `<= t`, y compris
      antérieure à la première séance simulée), `NaN` si aucune barre `<= t` ;
    - `dividend` : dividende par action dont la date ex est la séance (R12), 0 sinon.
    """

    column: Mapping[str, int]
    open: FloatArray
    close: FloatArray
    dividend: FloatArray

    @classmethod
    def build(cls, market: MarketData, days: Sequence[date]) -> _Aligned:
        grid = np.array(days, dtype="datetime64[D]")
        symbols = market.symbols
        opens = np.full((len(days), len(symbols)), np.nan)
        closes = np.full((len(days), len(symbols)), np.nan)
        dividends = np.zeros((len(days), len(symbols)))
        for j, symbol in enumerate(symbols):
            dates = market.dates(symbol)
            if dates.size == 0:
                continue
            last = np.searchsorted(dates, grid, side="right") - 1
            known = last >= 0
            closes[known, j] = market.column(symbol, "close")[last[known]]
            exact = known & (dates[np.maximum(last, 0)] == grid)
            opens[exact, j] = market.column(symbol, "open")[last[exact]]
            dividends[exact, j] = _dividends_per_share(market, symbol)[last[exact]]
        return cls(
            column={s: j for j, s in enumerate(symbols)},
            open=opens,
            close=closes,
            dividend=dividends,
        )

    def reference_close(self, row: int, symbol: str) -> float | None:
        """`c_s(t)` à la ligne `row` ; `None` si indéfinie (aucune barre `<= t`, aucun fichier)."""
        column = self.column.get(symbol)
        if column is None:
            return None
        close = float(self.close[row, column])
        return None if math.isnan(close) else close

    def opening(self, row: int, symbol: str) -> float | None:
        """Ouverture à la ligne `row` ; `None` si le symbole n'a pas de barre ce jour-là."""
        column = self.column.get(symbol)
        if column is None:
            return None
        price = float(self.open[row, column])
        return None if math.isnan(price) else price


@dataclass
class _Book:
    """Portefeuille en cours de simulation (mutable, propre à un appel de `run`)."""

    cash: float
    quantities: dict[str, int]
    avg_costs: dict[str, float]
    trades: list[Trade] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    def credit_dividends(self, day: date, per_share: Mapping[str, float]) -> None:
        """Crédite `round(qty * D, 2)` pour chaque position détenue à la clôture précédente
        (avant l'exécution) et journalise un événement `dividend` ; montant nul ignoré (R12)."""
        for symbol, qty in sorted(self.quantities.items()):
            amount = round(qty * per_share[symbol], CASH_DECIMALS)
            if amount > 0:
                self.cash = round(self.cash + amount, CASH_DECIMALS)
                self.events.append(Event(date=day, type="dividend", symbol=symbol, value=amount))

    def cancel(self, day: date, symbol: str) -> None:
        self.events.append(Event(date=day, type="order_cancelled", symbol=symbol, value=None))

    def execute(
        self,
        day: date,
        orders: Sequence[PendingOrder],
        opens: Mapping[str, float | None],
        config: BacktestConfig,
    ) -> None:
        """Ventes puis achats à l'ouverture de `day` (R9, R10, R11).

        Ordre sans barre à `day` : annulé, journalisé, non reporté. Vente limitée à la quantité
        détenue ; une vente qui rendrait le cash négatif (frais > produit) est annulée (R11).
        Achats ajustés au cash par `fit_buys_to_cash` ; un achat ramené à 0 n'est pas facturé.
        """
        executable: list[tuple[PendingOrder, float]] = []
        for order in orders:
            open_ = opens.get(order.symbol)
            if open_ is None:
                self.cancel(day, order.symbol)
            else:
                executable.append((order, open_))
        for order, open_ in executable:
            if order.side == "SELL":
                self._sell(day, order, execution_price(open_, "SELL", config.slippage_bps), config)
        buys = {
            order.symbol: (order, execution_price(open_, "BUY", config.slippage_bps))
            for order, open_ in executable
            if order.side == "BUY"
        }
        requested = [(symbol, order.qty, price) for symbol, (order, price) in buys.items()]
        for symbol, qty in fit_buys_to_cash(requested, self.cash, config):
            order, price = buys[symbol]
            self._buy(day, order, qty, price, config)

    def _sell(self, day: date, order: PendingOrder, price: float, config: BacktestConfig) -> None:
        held = self.quantities.get(order.symbol, 0)
        qty = min(order.qty, held)
        if qty == 0:
            return
        cash = cash_after_sell(self.cash, qty, price, config)
        if cash < 0:
            self.cancel(day, order.symbol)
            return
        cost = fees(qty, price, config)
        avg_cost = self.avg_costs[order.symbol]
        self.trades.append(
            Trade(
                date=day,
                symbol=order.symbol,
                side="SELL",
                qty=qty,
                price=price,
                fees=cost,
                reason=order.reason,
                realized_pnl=round((price - avg_cost) * qty - cost, 2),
            )
        )
        self.cash = cash
        if qty == held:
            del self.quantities[order.symbol], self.avg_costs[order.symbol]
        else:
            self.quantities[order.symbol] = held - qty

    def _buy(
        self, day: date, order: PendingOrder, qty: int, price: float, config: BacktestConfig
    ) -> None:
        held = self.quantities.get(order.symbol, 0)
        previous = self.avg_costs.get(order.symbol, 0.0)
        self.trades.append(
            Trade(
                date=day,
                symbol=order.symbol,
                side="BUY",
                qty=qty,
                price=price,
                fees=fees(qty, price, config),
                reason=order.reason,
                realized_pnl=None,
            )
        )
        self.cash = cash_after_buy(self.cash, qty, price, config)
        self.quantities[order.symbol] = held + qty
        self.avg_costs[order.symbol] = (held * previous + qty * price) / (held + qty)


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


def _orders(
    day: date,
    target: TargetWeights,
    *,
    quantities: Mapping[str, int],
    weights: Mapping[str, float],
    equity: float,
    closes: Mapping[str, float | None],
    tradable: frozenset[str],
    min_rebalance: float,
) -> tuple[PendingOrder, ...]:
    """Ordres en attente décidés à la clôture de `day` (R8), triés par symbole (R16).

    Quantité cible `floor(w_cible * E_t / c_s(t))`, ordre `cible - qty`. Un écart de poids
    `< min_rebalance` est ignoré, sauf entrée (position 0, cible > 0) ou sortie complète
    (cible 0, position > 0). Un symbole sans clôture de référence est ignoré ; un symbole détenu
    non négociable a une cible 0 (liquidation).
    """
    orders: list[PendingOrder] = []
    for symbol in sorted(set(target.weights) | set(quantities)):
        close = closes.get(symbol)
        if close is None:
            continue
        wanted = target.weights.get(symbol, 0.0) if symbol in tradable else 0.0
        held = quantities.get(symbol, 0)
        goal = math.floor(wanted * equity / close)
        if goal == held:
            continue
        entry_or_exit = held == 0 or goal == 0
        if not entry_or_exit and abs(wanted - weights.get(symbol, 0.0)) < min_rebalance:
            continue
        orders.append(
            PendingOrder(
                decided_on=day,
                symbol=symbol,
                side="BUY" if goal > held else "SELL",
                qty=abs(goal - held),
                reason=target.reasons.get(symbol, "rebalance"),
            )
        )
    return tuple(orders)


#: A6 : un ratio de split est rapproché de la fraction `p/q` la plus proche (`q <=
#: SPLIT_MAX_DENOMINATOR`) si l'écart relatif est `< SPLIT_SNAP_TOLERANCE` ; avec des prix à 4
#: décimales, `last_close / close` n'est pas exact (100,07 / 33,3567 = 2,999997 pour 3 pour 1).
SPLIT_MAX_DENOMINATOR: Final = 100
SPLIT_SNAP_TOLERANCE: Final = 1e-4


@dataclass(frozen=True)
class _SplitRatio:
    """Ratio de split `r` : fraction exacte `p/q` (A6) ou, à défaut, quotient de prix brut."""

    raw: float
    exact: Fraction | None

    @classmethod
    def of(cls, last_close: float, close: float) -> _SplitRatio:
        raw = last_close / close
        snapped = Fraction(raw).limit_denominator(SPLIT_MAX_DENOMINATOR)
        exact = snapped if abs(raw - float(snapped)) / raw < SPLIT_SNAP_TOLERANCE else None
        return cls(raw=raw, exact=exact)

    @property
    def value(self) -> float:
        return self.raw if self.exact is None else float(self.exact)

    def scale(self, qty: int) -> tuple[int, float]:
        """`(floor(qty * r), reliquat en actions)` ; calcul en entiers si `r = p/q`."""
        if self.exact is None:
            scaled = qty * self.raw
            return math.floor(scaled), scaled - math.floor(scaled)
        whole, rest = divmod(qty * self.exact.numerator, self.exact.denominator)
        return whole, rest / self.exact.denominator


def _reference_close(market: MarketData, symbol: str, as_of: date) -> float:
    """`close` de la dernière barre de `symbol` `<= as_of` : la barre d'`as_of`, ou à défaut la
    précédente (clôture de référence de R7, amendement A8). `EngineError` sans aucune barre."""
    hi = int(np.searchsorted(market.dates(symbol), np.datetime64(as_of, "D"), side="right"))
    if hi == 0:
        raise EngineError(
            f"{symbol} détenu : aucune barre jusqu'à as_of {as_of.isoformat()}, "
            "impossible de vérifier un split"
        )
    return market.bar_at(symbol, hi - 1)[4]


def _adjust_for_splits(state: PortfolioState, market: MarketData, day: date) -> PortfolioState:
    """Ajustements de reprise (R14), journalisés à `day`, première séance reprise.

    Pour chaque position, `r = last_close / close` de la barre actuelle à `as_of`, ou à défaut
    de la dernière barre antérieure (A8 ; aucune barre jusqu'à `as_of` : erreur).
    `|r - 1| <= SPLIT_REVISION_TOLERANCE` : révision, rien à ajuster (seule la valorisation des
    séances suivantes change). Sinon split, `r` rapproché de `p/q` (A6) : `floor(qty * r)`
    actions, reliquat crédité en cash sans frais, `avg_cost / r`, ordres en attente du symbole
    multipliés par `r` (arrondi par défaut ; ramenés à 0, ils disparaissent), événement `split`
    de valeur `r`.
    `equity_curve` et `trades` passés ne sont pas réécrits.
    """
    if state.as_of is None:
        return state
    as_of = state.as_of
    cash = state.cash
    positions: list[Position] = []
    ratios: dict[str, _SplitRatio] = {}
    events = list(state.events)
    for position in state.positions:
        close = _reference_close(market, position.symbol, as_of)
        ratio = _SplitRatio.of(position.last_close, close)
        if abs(ratio.raw - 1) <= SPLIT_REVISION_TOLERANCE:
            positions.append(position)
            continue
        qty, rest = ratio.scale(position.qty)
        cash = round(cash + round(rest * close, CASH_DECIMALS), CASH_DECIMALS)
        if qty > 0:
            positions.append(
                Position(position.symbol, qty, position.avg_cost / ratio.value, last_close=close)
            )
        ratios[position.symbol] = ratio
        events.append(Event(date=day, type="split", symbol=position.symbol, value=ratio.value))
    if not ratios:
        return state
    pending: list[PendingOrder] = []
    for order in state.pending_orders:
        split = ratios.get(order.symbol)
        qty = order.qty if split is None else split.scale(order.qty)[0]
        if qty > 0:
            pending.append(dataclasses.replace(order, qty=qty))
    return dataclasses.replace(
        state,
        cash=cash,
        positions=tuple(positions),
        pending_orders=tuple(pending),
        events=tuple(events),
    )


def run(
    strategy: Strategy,
    market_data: MarketData,
    start: date | None,
    end: date,
    config: BacktestConfig,
    state: PortfolioState | None = None,
    *,
    calendar: NyseCalendar | None = None,
    on_decision: DecisionObserver | None = None,
) -> PortfolioState:
    """Simule les séances NYSE de `[start, end]` (bornées par `market_data.last_date`).

    Sans `state` : nouveau portefeuille né à la première séance `>= start`. Avec `state` :
    reprise à la séance qui suit `state.as_of` (`start` doit valoir `None`). L'état reçu n'est
    jamais modifié : un nouvel état est renvoyé.

    `on_decision` (F04 A7) est appelé après la décision de chaque séance simulée ; sans lui, le
    résultat est identique (R16).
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
        if state.as_of is not None and end < state.as_of:
            raise EngineError(
                f"end {end.isoformat()} antérieur à as_of {state.as_of.isoformat()} de l'état"
            )
        if state.as_of is not None and end == state.as_of:
            return state
        first = state.inception if state.as_of is None else state.as_of + timedelta(days=1)
        days = _simulated_sessions(market_data, first, end, calendar)

    missing = sorted({p.symbol for p in state.positions} - set(market_data.symbols))
    if missing:
        raise EngineError(f"symboles détenus absents des données de marché : {', '.join(missing)}")
    state = _adjust_for_splits(state, market_data, days[0])

    aligned = _Aligned.build(market_data, days)
    book = _Book(
        cash=state.cash,
        quantities={p.symbol: p.qty for p in state.positions},
        avg_costs={p.symbol: p.avg_cost for p in state.positions},
        trades=list(state.trades),
        events=list(state.events),
    )
    curve = list(state.equity_curve)
    closes: dict[str, float] = {}
    pending = state.pending_orders

    for i, day in enumerate(days):
        # 1. Dividendes dont la date ex est `day`, positions de la clôture précédente (R12).
        book.credit_dividends(
            day, {s: float(aligned.dividend[i, aligned.column[s]]) for s in book.quantities}
        )
        # 2. Exécution à l'ouverture des ordres décidés à la séance précédente (R9) ; aucun report.
        if pending:
            book.execute(
                day, pending, {o.symbol: aligned.opening(i, o.symbol) for o in pending}, config
            )
            pending = ()
        # 3. Valorisation à la clôture de référence (R7).
        closes = {s: float(aligned.close[i, aligned.column[s]]) for s in book.quantities}
        undefined = sorted(s for s, c in closes.items() if np.isnan(c))
        if undefined:
            raise EngineError(
                f"{day.isoformat()} : aucune clôture de référence pour {', '.join(undefined)}"
            )
        equity = _equity(book.cash, book.quantities, closes)
        curve.append((day, equity, book.cash))
        # 4. Décision (P1 : vue limitée à `day`).
        weights = (
            {s: qty * closes[s] / equity for s, qty in book.quantities.items()}
            if equity > 0
            else {}
        )
        ctx = DecisionContext(
            date=day,
            data=market_data.view(day),
            cash=book.cash,
            positions=book.quantities,
            weights=weights,
            equity=equity,
        )
        target = strategy.decide(ctx)
        pending = ()
        if target is not None:
            validate_weights(target, market_data.tradable)
            pending = _orders(
                day,
                target,
                quantities=book.quantities,
                weights=weights,
                equity=equity,
                closes={
                    s: aligned.reference_close(i, s) for s in {*target.weights, *book.quantities}
                },
                tradable=market_data.tradable,
                min_rebalance=config.min_rebalance,
            )
        if on_decision is not None:
            on_decision(ctx, target, pending)

    return dataclasses.replace(
        state,
        as_of=days[-1],
        cash=book.cash,
        positions=tuple(
            Position(symbol=s, qty=qty, avg_cost=book.avg_costs[s], last_close=closes[s])
            for s, qty in book.quantities.items()
        ),
        equity_curve=tuple(curve),
        trades=tuple(book.trades),
        pending_orders=pending,
        events=tuple(book.events),
    )
