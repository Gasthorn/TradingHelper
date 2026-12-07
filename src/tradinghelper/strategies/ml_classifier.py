"""Stratégie `ml_classifier` (F06 R11 à R13) : décisions tirées d'un classifieur ML.

Une entrée `ml_classifier` de `config/strategies.yaml` désigne une famille de `models.FAMILIES`
(`params.family`, égal à l'`id` de l'entrée). La stratégie lit ses features dans le cache
partagé (ADR 0004) : `decide(ctx)` seulement `rows_on(ctx.date)`, `fit(history, until)` seulement
`rows_between(history.since, until)`.

`fit` (mode walk-forward, R2, R3) : lignes du cache de `[history.since, until]` jointes aux
labels calculés sur la vue `history`, découpage temporel purgé, puis `family.fit`. La politique
de décision (`decide`) arrive en T15.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tradinghelper.features.builder import FEATURE_COLUMNS
from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models.dataset import FeatureCache, temporal_split, training_rows
from tradinghelper.strategies._common import candidates, held
from tradinghelper.strategies.base import SignalAnnotation, TargetWeights

if TYPE_CHECKING:
    from tradinghelper.data.market import FloatArray, MarketDataView, PriceHistory
    from tradinghelper.models.family import FittedModel, ModelFamily
    from tradinghelper.strategies.base import DecisionContext

Status = Literal["BUY", "SELL", "HOLD"]

#: Nombre de contributions de l'explication d'un signal (R13, contrat §4 `MAX_EXPLANATION`).
EXPLANATION_SIZE = 5


@dataclass(frozen=True)
class Prediction:
    """Prédiction d'un candidat à une séance (R12, R13).

    `confidence = max(p, 1 - p)` (F07, P8) ; `explanation` : les 5 contributions de plus grande
    valeur absolue (log-odds, biais exclu), triées par `(-|valeur|, nom)`, vide si non demandée.
    """

    symbol: str
    p: float
    status: Status
    confidence: float
    explanation: tuple[tuple[str, float], ...] = ()


#: Labels d'entraînement d'une vue (point d'injection des tests d'apprentissage, critère 1).
#: Par défaut : `direction_arrays(history, until, params.h, params.threshold)`.
LabelFn = Callable[["PriceHistory", date, FeatureCache], DirectionArrays]


class MlClassifierParams(BaseModel):
    """Paramètres d'une entrée `ml_classifier` (R11), validés strictement.

    Seuils : `0 < sell_threshold <= 0.5 <= buy_threshold < 1`. `hyperparams` est validé par la
    famille (`ModelFamily.validate_hyperparams`).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    family: str
    seed: Annotated[int, Field(ge=0)]
    h: Annotated[int, Field(ge=1)] = 5
    threshold: Annotated[float, Field(allow_inf_nan=False)] = 0.0
    buy_threshold: Annotated[float, Field(ge=0.5, lt=1)] = 0.55
    sell_threshold: Annotated[float, Field(gt=0, le=0.5)] = 0.45
    max_weight: Annotated[float, Field(gt=0, le=1)] = 0.15
    test_months: Annotated[int, Field(ge=1)] = 3
    val_months: Annotated[int, Field(ge=1)] = 6
    hyperparams: dict[str, JsonValue] = Field(default_factory=dict)


class MlClassifier:
    """Stratégie d'une famille ML.

    - mode walk-forward : construite sans modèle, entraînée par `fit` à chaque segment ;
    - mode production (`production=True`, F07) : construite avec le modèle champion chargé, ou
      sans modèle s'il n'y a pas de champion (`decide` renvoie alors `None`) ; `fit` sans effet.

    `recorder` reçoit l'instance à chaque `fit` (ordre des segments, `th train`). `model_id` :
    identifiant du champion chargé (mode production), `None` sinon.

    Implémente `SignalAnnotator` (F06 A1) : `model_id`, `horizon_days`, `annotate`.
    """

    def __init__(
        self,
        id: str,
        params: MlClassifierParams,
        cache: FeatureCache,
        *,
        family: ModelFamily,
        hyperparams: BaseModel,
        model: FittedModel | None = None,
        production: bool = False,
        label_fn: LabelFn | None = None,
        recorder: list[MlClassifier] | None = None,
        model_id: str | None = None,
    ) -> None:
        self._id = id
        self.params = params
        self.cache = cache
        self.family = family
        self.hyperparams = hyperparams
        self._model = model
        self._loaded = production or model is not None
        self._label_fn = label_fn
        self._recorder = recorder
        self._model_id = model_id

    @property
    def id(self) -> str:
        return self._id

    @property
    def seed(self) -> int:
        """`params.seed` (P4, R11)."""
        return self.params.seed

    @property
    def model(self) -> FittedModel | None:
        """Modèle entraîné ou chargé ; `None` avant le premier `fit` en mode walk-forward."""
        return self._model

    @property
    def model_id(self) -> str | None:
        """`model_id` du champion chargé (mode production) ; `None` sinon (F06 A1)."""
        return self._model_id

    @property
    def horizon_days(self) -> int:
        """Horizon du label, `params.h` (F06 A1, contrat §4)."""
        return self.params.h

    def fit(self, history: MarketDataView, until: date) -> None:
        """Entraîne la famille sur la fenêtre `[history.since, until]` (R2, R3).

        Sans effet en mode production ou si un modèle a été fourni à la construction
        (décision 1).
        Ne lit dans le cache que `rows_between(history.since, until)` ; les labels viennent de
        la vue `history` (nuls sur les `h + 1` dernières séances). `TrainingError` si un
        ensemble est vide ou n'a qu'une classe.
        """
        if self._loaded:
            return
        labels = self._labels(history, until)
        rows = training_rows(self.cache, labels, history.since, until)
        train, valid = temporal_split(rows, self.params.val_months, until, since=history.since)
        self._model = self.family.fit(train, valid, rows, self.hyperparams, self.params.seed)
        if self._recorder is not None:
            self._recorder.append(self)

    def _labels(self, history: MarketDataView, until: date) -> DirectionArrays:
        if self._label_fn is not None:
            return self._label_fn(history, until, self.cache)
        return direction_arrays(history, until, self.params.h, self.params.threshold)

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        """Politique de décision (R12) sur les lignes du cache de `ctx.date` seulement.

        - statut par candidat (benchmark exclu) : BUY si `p > buy_threshold`, SELL si
          `p < sell_threshold`, HOLD sinon ou sans ligne de features ;
        - HOLD garde son poids courant, SELL vise 0, BUY reçoit
          `min(max_weight, B * (p - 0.5) / Σ_BUY (p - 0.5))` avec `B = 1 - Σ_HOLD w` ; l'excédent
          du plafond reste en cash ;
        - `None` sans modèle, ou s'il n'y a ni BUY ni SELL portant sur une position détenue.
        """
        predictions = self.predictions(ctx)
        universe = candidates(ctx)
        statuses = {s: predictions[s].status if s in predictions else "HOLD" for s in universe}
        buys = [s for s in universe if statuses[s] == "BUY"]
        if not buys and not any(statuses[s] == "SELL" for s in held(ctx)):
            return None
        probabilities = {s: prediction.p for s, prediction in predictions.items()}
        return TargetWeights(
            self._target_weights(ctx.weights, statuses, probabilities, buys),
            {s: f"signal p={prediction.p:.4f}" for s, prediction in predictions.items()},
        )

    def predictions(self, ctx: DecisionContext, *, explain: bool = False) -> dict[str, Prediction]:
        """Prédiction de chaque candidat (benchmark exclu) qui a une ligne de features à
        `ctx.date` ; seules ces lignes du cache sont lues (P1). Vide sans modèle. Avec
        `explain`, ajoute les 5 contributions principales (une passe `contributions`)."""
        if self._model is None:
            return {}
        symbols, matrix = self.cache.rows_on(ctx.date)
        universe = set(candidates(ctx))
        keep = np.array([s in universe for s in symbols.tolist()], dtype=bool)
        if not keep.any():
            return {}
        symbols, matrix = symbols[keep], matrix[keep]
        p = self._model.predict(matrix)
        contributions = self._model.contributions(matrix) if explain else None
        result: dict[str, Prediction] = {}
        for i, symbol in enumerate(symbols.tolist()):
            value = float(p[i])
            result[str(symbol)] = Prediction(
                symbol=str(symbol),
                p=value,
                status=self._status(value),
                confidence=max(value, 1.0 - value),
                explanation=() if contributions is None else _top_contributions(contributions[i]),
            )
        return result

    def annotate(self, ctx: DecisionContext) -> dict[str, SignalAnnotation]:
        """Annotation de chaque candidat ayant une ligne de features à `ctx.date` (F06 A1) :
        mêmes `p` que `decide` (mêmes lignes, même modèle), confiance et 5 contributions. Vide
        sans modèle. Ne lit que `rows_on(ctx.date)` (P1)."""
        return {
            symbol: SignalAnnotation(prediction.confidence, prediction.explanation)
            for symbol, prediction in self.predictions(ctx, explain=True).items()
        }

    def _status(self, p: float) -> Status:
        if p > self.params.buy_threshold:
            return "BUY"
        if p < self.params.sell_threshold:
            return "SELL"
        return "HOLD"

    def _target_weights(
        self,
        current: Mapping[str, float],
        statuses: Mapping[str, Status],
        probabilities: Mapping[str, float],
        buys: list[str],
    ) -> dict[str, float]:
        """Poids HOLD recopiés (le moteur vendrait un symbole absent, F04 R5), SELL absents,
        BUY répartis sur le budget `B` au prorata de `p - 0.5`, plafonnés à `max_weight`."""
        weights = {
            s: float(current[s])
            for s, status in statuses.items()
            if status == "HOLD" and current.get(s, 0.0) > 0
        }
        budget = max(0.0, 1.0 - math.fsum(weights.values()))
        edges = {s: probabilities[s] - 0.5 for s in buys}
        total = math.fsum(edges.values())
        for s in buys:
            weights[s] = min(self.params.max_weight, budget * edges[s] / total)
        return weights

    def __repr__(self) -> str:
        return f"MlClassifier(id={self._id!r}, family={self.params.family!r})"


def _top_contributions(row: FloatArray) -> tuple[tuple[str, float], ...]:
    """Les `EXPLANATION_SIZE` contributions de plus grande valeur absolue, triées par
    `(-|valeur|, nom de feature)`."""
    pairs = sorted(
        zip(FEATURE_COLUMNS, row.tolist(), strict=True), key=lambda item: (-abs(item[1]), item[0])
    )
    return tuple((name, float(value)) for name, value in pairs[:EXPLANATION_SIZE])
