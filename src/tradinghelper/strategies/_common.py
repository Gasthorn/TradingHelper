"""Briques communes aux baselines (spec F05, Définitions) : fonctions pures de `DecisionContext`.

Les baselines n'ont aucun état (R9) : tout ce qu'elles savent du portefeuille vient de `ctx`.
- `candidates` : symboles de l'univers chargés, triés, benchmark exclu ;
- `held` : `H(t)`, candidats détenus (quantité > 0) ;
- `quoted` : le symbole a une barre à `ctx.date` ;
- `equal_weights` : poids `1/n` sur des symboles, avec la même raison pour chacun.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from tradinghelper.strategies.base import DecisionContext, TargetWeights


def candidates(ctx: DecisionContext) -> tuple[str, ...]:
    """Symboles de l'univers chargés, triés, benchmark exclu (`MarketData.universe`)."""
    return ctx.data.universe


def held(ctx: DecisionContext) -> frozenset[str]:
    """`H(t)` : candidats dont la quantité détenue est strictement positive."""
    universe = set(candidates(ctx))
    return frozenset(s for s, qty in ctx.positions.items() if qty > 0 and s in universe)


def quoted(ctx: DecisionContext, symbol: str) -> bool:
    """Vrai si `symbol` a une barre à `ctx.date` (faux s'il est absent des données).

    La vue s'arrête à `ctx.date` : il suffit de comparer sa dernière date, sans construire de
    barre (budget R11).
    """
    if symbol not in ctx.data.symbols:
        return False
    dates = ctx.data.dates(symbol)
    return bool(dates.size) and bool(dates[-1] == np.datetime64(ctx.date, "D"))


def equal_weights(symbols: Iterable[str], reason: str) -> TargetWeights:
    """Poids `1/n` pour chacun des `n` symboles distincts, triés ; aucun poids (tout en cash) si
    `symbols` est vide."""
    chosen = sorted(set(symbols))
    if not chosen:
        return TargetWeights({})
    weight = 1 / len(chosen)
    return TargetWeights({s: weight for s in chosen}, {s: reason for s in chosen})
