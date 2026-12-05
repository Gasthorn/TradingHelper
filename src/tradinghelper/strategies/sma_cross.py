"""Baseline `sma_cross` (F05 R10) : heuristique de tendance de référence.

À la séance `t`, un candidat coté ayant au moins `SLOW` barres `<= t` est éligible si
`SMA50 > SMA200` (strictement), calculées sur les `close` stockés (ajustés des splits seulement ;
jamais `adj_close`, qui intègre des dividendes postérieurs à `t`, spec Q5). Un candidat détenu non
coté à `t` garde son statut. Sans état (R9) : `None` si l'ensemble éligible est l'ensemble détenu
(aucun rééquilibrage de la dérive), sinon poids égaux sur l'ensemble éligible (vide : cash).

Performance (R11) : seules les `SLOW` dernières clôtures sont lues ; `indicators.sma` sur ces
fenêtres donne bit à bit la valeur de la série complète (chaque fenêtre est moyennée seule).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

from tradinghelper.data.market import MarketDataView
from tradinghelper.features.indicators import sma
from tradinghelper.strategies._common import candidates, equal_weights, held, quoted
from tradinghelper.strategies.base import DecisionContext, TargetWeights

#: Fenêtres des moyennes mobiles (séances).
FAST: Final = 50
SLOW: Final = 200

#: Raison des ordres (champ `reason` des trades, contrat §3).
REASON: Final = "sma50>sma200"


def _above(ctx: DecisionContext, symbol: str) -> bool:
    """`SMA50 > SMA200` à `ctx.date`, faux s'il y a moins de `SLOW` barres."""
    closes = ctx.data.column(symbol, "close")
    if closes.size < SLOW:
        return False
    tail = closes[-SLOW:]
    fast = float(sma(tail[-FAST:], FAST)[-1])
    slow = float(sma(tail, SLOW)[-1])
    return fast > slow


@dataclass(frozen=True)
class SmaCross:
    """Long équipondéré sur les candidats en tendance haussière (SMA50 > SMA200), sinon cash."""

    id: str
    seed: None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        current = held(ctx)
        eligible = {
            symbol
            for symbol in candidates(ctx)
            if (_above(ctx, symbol) if quoted(ctx, symbol) else symbol in current)
        }
        if eligible == current:
            return None
        return equal_weights(eligible, REASON)
