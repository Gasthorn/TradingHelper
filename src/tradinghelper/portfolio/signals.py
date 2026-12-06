"""Signaux d'une décision du moteur capturée à la séance `D` (F07 R10, ADR 0005).

Module pur : aucune E/S, aucun appel à `decide`. `th paper` fige la décision de `D` dans un
`DecisionSnapshot` (observateur de `engine.run`), puis `signals_for` en tire les entrées du
contrat §4.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from tradinghelper.schemas import Action, FeatureContribution, Signal

if TYPE_CHECKING:
    from tradinghelper.backtest.state import PendingOrder
    from tradinghelper.strategies.base import SignalAnnotation, TargetWeights


@dataclass(frozen=True)
class DecisionSnapshot:
    """Décision d'une stratégie à la séance `D`, figée par l'observateur du moteur (R9).

    - `universe` : univers de la configuration ; `tradable` : symboles négociables du moteur ;
    - `positions` (après l'ouverture de `D`) et `weights` (`w_s(D)`) : ceux du `DecisionContext` ;
    - `target` : résultat de `decide` (`None` : rien ne change) ; `orders` : ordres décidés à `D` ;
    - `annotations` : résultat d'`annotate` (`None` si la stratégie n'est pas un
      `SignalAnnotator`) ; `model_id`, `horizon_days` : ceux du `SignalAnnotator`, `None` sinon.
    """

    strategy_id: str
    date: date
    universe: tuple[str, ...]
    tradable: frozenset[str]
    positions: Mapping[str, int]
    weights: Mapping[str, float]
    target: TargetWeights | None
    orders: tuple[PendingOrder, ...]
    annotations: Mapping[str, SignalAnnotation] | None
    model_id: str | None
    horizon_days: int | None


def signals_for(snapshot: DecisionSnapshot) -> list[Signal]:
    """Une entrée §4 par symbole de signal (univers, positions et ordres de `D`), triées par
    symbole (R10).

    - `action` : côté de l'ordre décidé à `D` sur le symbole, `HOLD` sans ordre ;
    - `target_weight` : poids cible de `decide` (0 si absent, 0 pour un symbole non négociable
      liquidé, F04 R8) ; poids courant `w_s(D)` si `decide` a renvoyé `None` ; borné à `[0, 1]` ;
    - `confidence`, `explanation` : ceux de l'annotation du symbole, `null` sans annotation
      (baseline, candidat ML sans ligne de features) ;
    - `horizon_days`, `model_id` : ceux du `SignalAnnotator` (`model_id` `null` sans champion),
      `null` pour une baseline.
    """
    sides: dict[str, Action] = {order.symbol: order.side for order in snapshot.orders}
    symbols = sorted({*snapshot.universe, *snapshot.positions, *sides})
    annotations = snapshot.annotations or {}
    signals: list[Signal] = []
    for symbol in symbols:
        annotation = annotations.get(symbol)
        signals.append(
            Signal(
                strategy_id=snapshot.strategy_id,
                symbol=symbol,
                action=sides.get(symbol, "HOLD"),
                confidence=None if annotation is None else annotation.confidence,
                target_weight=_target_weight(snapshot, symbol),
                horizon_days=snapshot.horizon_days,
                model_id=snapshot.model_id,
                explanation=None if annotation is None else _explanation(annotation),
            )
        )
    return signals


def _target_weight(snapshot: DecisionSnapshot, symbol: str) -> float:
    if snapshot.target is None:
        weight = snapshot.weights.get(symbol, 0.0)
    elif symbol in snapshot.tradable:
        weight = snapshot.target.weights.get(symbol, 0.0)
    else:
        weight = 0.0
    return min(1.0, max(0.0, weight))


def _explanation(annotation: SignalAnnotation) -> list[FeatureContribution]:
    return [
        FeatureContribution(feature=feature, contribution=value)
        for feature, value in annotation.explanation
    ]
