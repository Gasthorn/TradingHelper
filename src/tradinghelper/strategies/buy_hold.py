"""Baselines Buy & Hold (F05 R5, R6) : investissent une fois quand le portefeuille est vide.

Sans état (R9) : « vide » se lit dans `ctx.positions`. Ensuite, `decide` renvoie `None` : aucun
rééquilibrage, les dividendes restent en cash (F04 R12).
- `BuyHold` : poids `1/N` sur les `N` candidats cotés à la séance (benchmark exclu) ; un candidat
  non coté ce jour-là, ou ajouté plus tard à l'univers, n'est jamais acheté.
- `BuyHoldBenchmark` : 100 % benchmark, seule baseline qui le détient (F00 Q3 amendé).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

from tradinghelper.data.market import MarketDataView
from tradinghelper.strategies._common import candidates, equal_weights, held, quoted
from tradinghelper.strategies.base import DecisionContext, TargetWeights

#: Raison des ordres des deux baselines (champ `reason` des trades, contrat §3).
REASON: Final = "buy_hold"


@dataclass(frozen=True)
class BuyHold:
    """Achète l'univers coté en équipondéré quand aucun candidat n'est détenu, puis ne fait
    plus rien (R5)."""

    id: str
    seed: None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        if held(ctx):
            return None
        chosen = [s for s in candidates(ctx) if quoted(ctx, s)]
        return equal_weights(chosen, REASON) if chosen else None


@dataclass(frozen=True)
class BuyHoldBenchmark:
    """Achète 100 % du benchmark quand aucune position n'est détenue, puis ne fait plus rien
    (R6)."""

    id: str
    seed: None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        if any(qty > 0 for qty in ctx.positions.values()):
            return None
        benchmark = ctx.data.benchmark
        if not quoted(ctx, benchmark):
            return None
        return TargetWeights({benchmark: 1.0}, {benchmark: REASON})
