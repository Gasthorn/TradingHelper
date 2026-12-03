"""État du portefeuille fictif (F04 R15, R16, R13) : objets immuables, sans E/S.

`PortfolioState` est la forme en mémoire du contrat §3 (`PortfolioFile`). La conversion est
exacte dans les deux sens, y compris après un aller-retour JSON : c'est ce qui permet de
reprendre un run à partir du fichier (R13). `to_file` valide les invariants du contrat et lève
`pydantic.ValidationError` (un `ValueError`) si l'état est incohérent.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Self

from tradinghelper.schemas import (
    PendingOrderModel,
    PortfolioEvent,
    PortfolioEventType,
    PortfolioFile,
    PortfolioPosition,
    PortfolioTrade,
    Side,
)

type EquityRow = tuple[date, float, float]


@dataclass(frozen=True, slots=True)
class Position:
    """Position détenue ; `last_close` : clôture de référence (valorisation, splits)."""

    symbol: str
    qty: int
    avg_cost: float
    last_close: float


@dataclass(frozen=True, slots=True)
class Trade:
    """Ordre exécuté à l'ouverture ; `realized_pnl` pour une vente, `None` pour un achat."""

    date: date
    symbol: str
    side: Side
    qty: int
    price: float
    fees: float
    reason: str
    realized_pnl: float | None


@dataclass(frozen=True, slots=True)
class PendingOrder:
    """Ordre décidé à `decided_on`, exécuté à l'ouverture de la séance suivante (P1)."""

    decided_on: date
    symbol: str
    side: Side
    qty: int
    reason: str


@dataclass(frozen=True, slots=True)
class Event:
    """Événement : dividende (montant), split (ratio), ordre annulé, changement de modèle."""

    date: date
    type: PortfolioEventType
    symbol: str | None
    value: float | None
    from_model_id: str | None = None
    to_model_id: str | None = None


@dataclass(frozen=True, slots=True)
class PortfolioState:
    """Portefeuille d'une stratégie à la clôture de `as_of` (`None` : aucune séance simulée).

    `positions` est toujours trié par symbole (R16) ; `equity_curve` : `(séance, equity, cash)`.
    """

    strategy_id: str
    inception: date
    initial_capital: float
    seed: int | None
    as_of: date | None
    cash: float
    positions: tuple[Position, ...]
    equity_curve: tuple[EquityRow, ...]
    trades: tuple[Trade, ...]
    pending_orders: tuple[PendingOrder, ...]
    events: tuple[Event, ...]

    def __post_init__(self) -> None:
        sorted_positions = tuple(sorted(self.positions, key=lambda p: p.symbol))
        object.__setattr__(self, "positions", sorted_positions)
        for name in ("equity_curve", "trades", "pending_orders", "events"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    @classmethod
    def initial(
        cls, strategy_id: str, inception: date, initial_capital: float, seed: int | None
    ) -> Self:
        """Portefeuille tout juste créé : tout le capital en cash, aucune séance simulée."""
        return cls(
            strategy_id=strategy_id,
            inception=inception,
            initial_capital=initial_capital,
            seed=seed,
            as_of=None,
            cash=initial_capital,
            positions=(),
            equity_curve=(),
            trades=(),
            pending_orders=(),
            events=(),
        )

    def to_file(self) -> PortfolioFile:
        """Contrat §3, validé (invariants compris)."""
        return PortfolioFile(
            schema_version=1,
            strategy_id=self.strategy_id,
            inception=self.inception,
            initial_capital=self.initial_capital,
            seed=self.seed,
            as_of=self.as_of,
            cash=self.cash,
            positions=[
                PortfolioPosition(
                    symbol=p.symbol, qty=p.qty, avg_cost=p.avg_cost, last_close=p.last_close
                )
                for p in self.positions
            ],
            equity_curve=list(self.equity_curve),
            trades=[
                PortfolioTrade(
                    date=t.date,
                    symbol=t.symbol,
                    side=t.side,
                    qty=t.qty,
                    price=t.price,
                    fees=t.fees,
                    reason=t.reason,
                    realized_pnl=t.realized_pnl,
                )
                for t in self.trades
            ],
            pending_orders=[
                PendingOrderModel(
                    decided_on=o.decided_on,
                    symbol=o.symbol,
                    side=o.side,
                    qty=o.qty,
                    reason=o.reason,
                )
                for o in self.pending_orders
            ],
            events=[
                PortfolioEvent(
                    date=e.date,
                    type=e.type,
                    symbol=e.symbol,
                    value=e.value,
                    from_model_id=e.from_model_id,
                    to_model_id=e.to_model_id,
                )
                for e in self.events
            ],
        )

    @classmethod
    def from_file(cls, file: PortfolioFile) -> Self:
        """État exact correspondant au fichier (reprise, R13)."""
        return cls(
            strategy_id=file.strategy_id,
            inception=file.inception,
            initial_capital=file.initial_capital,
            seed=file.seed,
            as_of=file.as_of,
            cash=file.cash,
            positions=tuple(
                Position(symbol=p.symbol, qty=p.qty, avg_cost=p.avg_cost, last_close=p.last_close)
                for p in file.positions
            ),
            equity_curve=tuple((day, equity, cash) for day, equity, cash in file.equity_curve),
            trades=tuple(
                Trade(
                    date=t.date,
                    symbol=t.symbol,
                    side=t.side,
                    qty=t.qty,
                    price=t.price,
                    fees=t.fees,
                    reason=t.reason,
                    realized_pnl=t.realized_pnl,
                )
                for t in file.trades
            ),
            pending_orders=tuple(
                PendingOrder(
                    decided_on=o.decided_on,
                    symbol=o.symbol,
                    side=o.side,
                    qty=o.qty,
                    reason=o.reason,
                )
                for o in file.pending_orders
            ),
            events=tuple(
                Event(
                    date=e.date,
                    type=e.type,
                    symbol=e.symbol,
                    value=e.value,
                    from_model_id=e.from_model_id,
                    to_model_id=e.to_model_id,
                )
                for e in file.events
            ),
        )
