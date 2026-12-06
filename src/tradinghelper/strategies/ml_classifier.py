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

from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models.dataset import FeatureCache, temporal_split, training_rows

if TYPE_CHECKING:
    from tradinghelper.data.market import MarketDataView, PriceHistory
    from tradinghelper.models.family import FittedModel, ModelFamily
    from tradinghelper.strategies.base import DecisionContext, TargetWeights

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
    - mode production (T18) : construite avec le modèle champion chargé, `fit` sans effet.

    `recorder` reçoit l'instance à chaque `fit` (ordre des segments, `th train`).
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
        label_fn: LabelFn | None = None,
        recorder: list[MlClassifier] | None = None,
    ) -> None:
        self._id = id
        self.params = params
        self.cache = cache
        self.family = family
        self.hyperparams = hyperparams
        self._model = model
        self._loaded = model is not None
        self._label_fn = label_fn
        self._recorder = recorder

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

    def fit(self, history: MarketDataView, until: date) -> None:
        """Entraîne la famille sur la fenêtre `[history.since, until]` (R2, R3).

        Sans effet si un modèle a été fourni à la construction (mode production, décision 1).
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
        raise NotImplementedError("ml_classifier.decide : F06 T15")

    def __repr__(self) -> str:
        return f"MlClassifier(id={self._id!r}, family={self.params.family!r})"
