"""Familles de modèles ML (F06 R14) : protocoles, registre `FAMILIES` et erreurs.

Une famille est une classe qui implémente `ModelFamily` : validation stricte de ses
hyperparamètres, apprentissage avec validation temporelle (R3), chargement depuis le texte de
`model.txt`. Le modèle entraîné (`FittedModel`) prédit `p`, donne ses contributions par feature
(sans le biais, R13) et se sérialise en texte. Ajouter une famille = une classe et une entrée
de `FAMILIES`, sans toucher `backtest/`, `strategies/ml_classifier.py` ni la CLI.

`TrainingError` et `ModelLoadError` se traduisent par le code de sortie 1 de `th train`,
`th promote` et des commandes qui chargent un champion (R15).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

from pydantic import BaseModel, JsonValue

from tradinghelper.data.market import FloatArray

if TYPE_CHECKING:
    from tradinghelper.models.dataset import TrainingSet


class TrainingError(ValueError):
    """Entraînement impossible sur un segment : `segment <train_start..until> : <motif>` (R3)."""


class ModelLoadError(ValueError):
    """Modèle inutilisable : carte incompatible avec le code courant ou `model.txt` illisible."""


@runtime_checkable
class FittedModel(Protocol):
    """Modèle entraîné d'une famille."""

    @property
    def n_iter(self) -> int:
        """Nombre d'itérations retenu par l'early stopping (R3)."""
        ...

    def predict(self, x: FloatArray) -> FloatArray:
        """Probabilité `p` du label 1 pour chaque ligne de `x` (`(n, n_features)` → `(n,)`)."""
        ...

    def contributions(self, x: FloatArray) -> FloatArray:
        """Contribution de chaque feature à chaque prédiction, sans le biais (`(n, n_features)`)."""
        ...

    def to_text(self) -> str:
        """Contenu de `model.txt` ; `ModelFamily.load(to_text())` redonne le même modèle."""
        ...


@runtime_checkable
class ModelFamily(Protocol):
    """Famille de classifieurs binaires (R14)."""

    @property
    def name(self) -> str:
        """Nom de la famille, clé de `FAMILIES` et valeur de `params.family`."""
        ...

    def validate_hyperparams(self, raw: Mapping[str, JsonValue]) -> BaseModel:
        """Hyperparamètres validés par un modèle pydantic strict (clé inconnue refusée)."""
        ...

    def fit(
        self,
        train: TrainingSet,
        valid: TrainingSet,
        all_rows: TrainingSet,
        hyperparams: BaseModel,
        seed: int,
    ) -> FittedModel:
        """Early stopping sur `(train, valid)` → `n_iter`, puis réentraînement sur `all_rows`
        avec `n_iter` itérations (R3). Déterministe à `seed` fixé (R16)."""
        ...

    def load(self, text: str) -> FittedModel:
        """Modèle relu depuis `model.txt` ; `ModelLoadError` si le texte est illisible."""
        ...


#: Registre des familles (nom → instance), en lecture seule. `lgbm_dir5` y entre en T11.
FAMILIES: Final[Mapping[str, ModelFamily]] = MappingProxyType({})
