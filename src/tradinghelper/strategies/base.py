"""Protocole des stratégies et types échangés avec le moteur (F04 R3 à R5).

Une stratégie reçoit un `DecisionContext` (vue tronquée des données, P1) et renvoie des poids
cibles (`TargetWeights`) ou `None` pour ne rien changer. Le moteur (`backtest.engine`) valide les
poids avec `validate_weights` avant d'en déduire des ordres.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Final, Protocol, runtime_checkable

from tradinghelper.data.market import MarketDataView

#: Tolérance sur la somme des poids (erreurs d'arrondi des stratégies), R5.
WEIGHT_SUM_TOLERANCE: Final = 1e-9


class InvalidTargetWeights(ValueError):  # noqa: N818 (nom imposé par la spec F04 R5)
    """Poids cibles invalides : non finis, négatifs, somme > 1 ou symbole non négociable (R5)."""


@dataclass(frozen=True)
class TargetWeights:
    """Poids cibles d'une stratégie, immuables (R5).

    `weights` : `symbol → poids` dans `[0, 1]`, somme `<= 1` (le reste en cash) ; un symbole
    absent a une cible 0. `reasons` : explication facultative par symbole, reprise dans le champ
    `reason` des ordres et des trades (contrat §3). Les deux mappings sont copiés à la
    construction : modifier les dictionnaires source n'a aucun effet.
    """

    weights: Mapping[str, float]
    reasons: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        weights = {symbol: float(value) for symbol, value in self.weights.items()}
        object.__setattr__(self, "weights", MappingProxyType(weights))
        object.__setattr__(self, "reasons", MappingProxyType(dict(self.reasons)))


def validate_weights(target: TargetWeights, tradable: frozenset[str]) -> None:
    """Lève `InvalidTargetWeights` si un poids est non fini ou négatif, si la somme dépasse
    `1 + WEIGHT_SUM_TOLERANCE`, ou si un symbole n'est pas négociable (R5)."""
    unknown = sorted(set(target.weights) - tradable)
    if unknown:
        raise InvalidTargetWeights(f"symboles non négociables : {', '.join(unknown)}")
    for symbol, weight in sorted(target.weights.items()):
        if not math.isfinite(weight) or weight < 0:
            raise InvalidTargetWeights(f"{symbol} : poids {weight!r} (fini et >= 0 attendu)")
    total = math.fsum(target.weights.values())
    if total > 1 + WEIGHT_SUM_TOLERANCE:
        raise InvalidTargetWeights(f"somme des poids {total!r} > 1")


@dataclass(frozen=True, slots=True)
class DecisionContext:
    """Ce qu'une stratégie voit à la séance `date` (R4) — exactement ces six attributs.

    `data` : vue des prix limitée à `date` (toute lecture au-delà lève `LookAheadError`, P1).
    `positions` (`symbol → quantité`), `weights` (poids courants à la clôture de `date`), `cash`
    et `equity` décrivent le portefeuille. Aucun label (F03 R7), aucune donnée non tronquée.
    """

    date: date
    data: MarketDataView
    cash: float
    positions: Mapping[str, int]
    weights: Mapping[str, float]
    equity: float

    def __post_init__(self) -> None:
        if not isinstance(self.data, MarketDataView):
            raise TypeError(f"`data` doit être une MarketDataView, reçu {type(self.data).__name__}")
        if self.data.until != self.date or self.data.since is not None:
            raise ValueError(
                f"la vue doit couvrir tout l'historique jusqu'à {self.date.isoformat()} "
                f"(reçu since={self.data.since}, until={self.data.until.isoformat()})"
            )
        object.__setattr__(self, "positions", MappingProxyType(dict(self.positions)))
        object.__setattr__(self, "weights", MappingProxyType(dict(self.weights)))


@runtime_checkable
class Strategy(Protocol):
    """Stratégie de trading (R3). `fit` reçoit une vue limitée à `until` (jamais les données
    complètes) ; `decide` renvoie des poids cibles, ou `None` pour ne passer aucun ordre.

    `id` et `seed` sont en lecture seule : un simple attribut les satisfait, une dataclass figée
    aussi (baselines sans état, F05 R9 ; plan F05, décision 6). Le moteur ne fait que les lire.
    """

    @property
    def id(self) -> str: ...

    @property
    def seed(self) -> int | None: ...

    def fit(self, history: MarketDataView, until: date) -> None: ...

    def decide(self, ctx: DecisionContext) -> TargetWeights | None: ...


@dataclass(frozen=True, slots=True)
class SignalAnnotation:
    """Annotation d'un signal ML à une séance (F06 A1, F07 R10).

    `confidence = max(p, 1 - p)` ; `explanation` : les 5 contributions de plus grande valeur
    absolue (F06 R13), triées par `(-|valeur|, nom de feature)`.
    """

    confidence: float
    explanation: tuple[tuple[str, float], ...]


@runtime_checkable
class SignalAnnotator(Protocol):
    """Protocole facultatif des stratégies qui publient une confiance (F06 A1, ADR 0005).

    `model_id` : modèle chargé en mode production, `None` sans champion ou en mode walk-forward.
    `horizon_days` : horizon du label (`params.h`). `annotate(ctx)` : une annotation par candidat
    ayant une ligne de features à `ctx.date` ; ne lit que cette séance (P1) et ne change pas la
    décision. Les baselines ne l'implémentent pas (confiance `null`, F07 R10).
    """

    @property
    def model_id(self) -> str | None: ...

    @property
    def horizon_days(self) -> int: ...

    def annotate(self, ctx: DecisionContext) -> Mapping[str, SignalAnnotation]: ...
