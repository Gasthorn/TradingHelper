"""Famille de modèles factice, déterministe et sans dépendance (F06 R14, tests T10, T29, T30).

Modèle « écart des moyennes » : poids `w = moyenne(x | y=1) - moyenne(x | y=0)` sur toutes les
lignes d'entraînement, biais `logit(part des positifs)`, `p = sigmoïde(biais + scale * x·w)`.
Aucun tirage aléatoire ; `n_iter` est un hyperparamètre fixe (pas d'early stopping).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tradinghelper.data.market import FloatArray
from tradinghelper.models.dataset import TrainingSet
from tradinghelper.models.family import ModelLoadError, TrainingError


class DummyParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    n_iter: int = Field(default=7, ge=1)
    scale: float = Field(default=1.0, gt=0)


@dataclass(frozen=True)
class DummyModel:
    weights: tuple[float, ...]
    bias: float
    scale: float
    n_iter: int

    def _contributions(self, x: FloatArray) -> FloatArray:
        out: FloatArray = self.scale * x * np.asarray(self.weights)
        return out

    def predict(self, x: FloatArray) -> FloatArray:
        z = self.bias + self._contributions(x).sum(axis=1)
        p: FloatArray = 1.0 / (1.0 + np.exp(-z))
        return p

    def contributions(self, x: FloatArray) -> FloatArray:
        return self._contributions(x)

    def to_text(self) -> str:
        payload = {
            "weights": list(self.weights),
            "bias": self.bias,
            "scale": self.scale,
            "n_iter": self.n_iter,
        }
        return json.dumps(payload, sort_keys=True) + "\n"


@dataclass
class DummyFamily:
    """Famille factice ; `fits` garde la taille des ensembles de chaque appel à `fit`."""

    name: str = "dummy_dir5"
    fits: list[tuple[int, int, int]] = field(default_factory=list)

    def validate_hyperparams(self, raw: Mapping[str, JsonValue]) -> DummyParams:
        return DummyParams.model_validate(dict(raw))

    def fit(
        self,
        train: TrainingSet,
        valid: TrainingSet,
        all_rows: TrainingSet,
        hyperparams: BaseModel,
        seed: int,
    ) -> DummyModel:
        del seed  # déterministe sans tirage
        assert isinstance(hyperparams, DummyParams)
        self.fits.append((len(train), len(valid), len(all_rows)))
        positive = all_rows.y == 1.0
        if positive.all() or not positive.any():
            raise TrainingError("dummy : une seule classe")
        weights = all_rows.x[positive].mean(axis=0) - all_rows.x[~positive].mean(axis=0)
        rate = float(positive.mean())
        return DummyModel(
            weights=tuple(float(w) for w in weights),
            bias=math.log(rate / (1.0 - rate)),
            scale=hyperparams.scale,
            n_iter=hyperparams.n_iter,
        )

    def load(self, text: str) -> DummyModel:
        try:
            payload = json.loads(text)
            return DummyModel(
                weights=tuple(float(w) for w in payload["weights"]),
                bias=float(payload["bias"]),
                scale=float(payload["scale"]),
                n_iter=int(payload["n_iter"]),
            )
        except (ValueError, KeyError, TypeError) as error:
            raise ModelLoadError(f"model.txt illisible : {error}") from error
