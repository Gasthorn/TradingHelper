"""Famille `lgbm_dir5` : classifieur LightGBM poolé sur `FEATURE_COLUMNS`, label `dir_5` (F06).

Seul module qui importe `lightgbm` (API native `lightgbm.train` / `Booster`, pas l'enveloppe
scikit-learn). Apprentissage (R3) : early stopping sur la log-loss de validation → `n_iter`,
puis réentraînement sur toutes les lignes d'entraînement avec `n_iter` itérations, lignes dans
l'ordre temporel, sans bagging. Déterminisme (R16, P4) : `deterministic`, `force_col_wise`,
`num_threads` fixé et `seed` entier (seule source de hasard, exception documentée à la règle du
`numpy.random.Generator`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import lightgbm as lgb
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tradinghelper.data.market import FloatArray
from tradinghelper.features.builder import FEATURE_COLUMNS
from tradinghelper.models.dataset import TrainingSet
from tradinghelper.models.errors import ModelLoadError


class LgbmParams(BaseModel):
    """Hyperparamètres fixes de `lgbm_dir5` (décision 4 du plan), validés strictement."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    num_leaves: int = Field(default=31, ge=2)
    learning_rate: float = Field(default=0.05, gt=0, allow_inf_nan=False)
    min_data_in_leaf: int = Field(default=100, ge=1)
    num_boost_round: int = Field(default=1000, ge=1)
    early_stopping_rounds: int = Field(default=50, ge=1)
    num_threads: int = Field(default=4, ge=1)


def booster_params(params: LgbmParams, seed: int) -> dict[str, Any]:
    """Paramètres LightGBM de l'apprentissage : objectif binaire, déterminisme imposé, aucun
    sous-échantillonnage (lignes et colonnes)."""
    return {
        "objective": "binary",
        "metric": "binary_logloss",
        "num_leaves": params.num_leaves,
        "learning_rate": params.learning_rate,
        "min_data_in_leaf": params.min_data_in_leaf,
        "num_threads": params.num_threads,
        "seed": seed,
        "deterministic": True,
        "force_col_wise": True,
        "bagging_fraction": 1.0,
        "bagging_freq": 0,
        "feature_fraction": 1.0,
        "verbosity": -1,
    }


@dataclass(frozen=True)
class LgbmModel:
    """Modèle entraîné : `booster` LightGBM de `n_iter` arbres."""

    booster: lgb.Booster
    n_iter: int

    def predict(self, x: FloatArray) -> FloatArray:
        p: FloatArray = np.asarray(self.booster.predict(x), dtype=np.float64)
        return p

    def contributions(self, x: FloatArray) -> FloatArray:
        """`pred_contrib` sans la dernière colonne (biais) : une colonne par feature."""
        raw = np.asarray(self.booster.predict(x, pred_contrib=True), dtype=np.float64)
        out: FloatArray = raw[:, :-1]
        return out

    def to_text(self) -> str:
        """Texte LightGBM du modèle (paramètres compris), fins de ligne LF."""
        text = str(self.booster.model_to_string()).replace("\r\n", "\n")
        return text if text.endswith("\n") else text + "\n"


class LgbmDir5:
    """Famille `lgbm_dir5` (R14)."""

    name = "lgbm_dir5"

    def validate_hyperparams(self, raw: Mapping[str, JsonValue]) -> LgbmParams:
        return LgbmParams.model_validate(dict(raw))

    def fit(
        self,
        train: TrainingSet,
        valid: TrainingSet,
        all_rows: TrainingSet,
        hyperparams: BaseModel,
        seed: int,
    ) -> LgbmModel:
        """Early stopping sur `(train, valid)` → `n_iter` (meilleure itération), puis modèle
        réentraîné sur `all_rows` avec `n_iter` itérations (R3)."""
        if not isinstance(hyperparams, LgbmParams):
            raise TypeError(f"hyperparamètres {type(hyperparams).__name__} (attendu LgbmParams)")
        for part in (train, valid, all_rows):
            if part.x.ndim != 2 or part.x.shape[1] != len(FEATURE_COLUMNS):
                raise ValueError(
                    f"matrice de {part.x.shape} : {len(FEATURE_COLUMNS)} colonnes attendues"
                )
        params = booster_params(hyperparams, seed)
        names = list(FEATURE_COLUMNS)
        train_set = lgb.Dataset(train.x, label=train.y, feature_name=names, free_raw_data=False)
        valid_set = lgb.Dataset(
            valid.x, label=valid.y, feature_name=names, reference=train_set, free_raw_data=False
        )
        stopped = lgb.train(
            params,
            train_set,
            num_boost_round=hyperparams.num_boost_round,
            valid_sets=[valid_set],
            callbacks=[lgb.early_stopping(hyperparams.early_stopping_rounds, verbose=False)],
        )
        n_iter = int(stopped.best_iteration) or hyperparams.num_boost_round
        all_set = lgb.Dataset(all_rows.x, label=all_rows.y, feature_name=names)
        final = lgb.train(params, all_set, num_boost_round=n_iter)
        return LgbmModel(booster=final, n_iter=n_iter)

    def load(self, text: str) -> LgbmModel:
        """Modèle relu depuis `model.txt` ; `ModelLoadError` si le texte est illisible.

        La structure est vérifiée avant LightGBM (`check_model_text`) : un texte tronqué fait
        avorter le processus dans le code natif de LightGBM, sans exception Python."""
        check_model_text(text)
        try:
            booster = lgb.Booster(model_str=text)
        except lgb.basic.LightGBMError as error:
            raise ModelLoadError(f"model.txt illisible : {error}") from error
        return LgbmModel(booster=booster, n_iter=int(booster.num_trees()))


def check_model_text(text: str) -> None:
    """Structure d'un modèle texte LightGBM : en-tête `tree`, `tree_sizes=` donnant la taille en
    octets de chaque bloc `Tree=i` (blocs consécutifs, numérotés à partir de 0), puis
    `end of trees` et `end of parameters`. `ModelLoadError` sinon. Ne détecte pas une valeur
    altérée sans changement de taille (LightGBM la rejette ou la lit telle quelle)."""
    data = text.encode("utf-8")
    header_end = data.find(b"\n\n")
    header = data[:header_end].split(b"\n") if header_end >= 0 else []
    if not header or header[0] != b"tree":
        raise ModelLoadError("model.txt illisible : en-tête `tree` absent")
    sizes_line = next((line for line in header if line.startswith(b"tree_sizes=")), None)
    try:
        sizes = [int(size) for size in (sizes_line or b"").removeprefix(b"tree_sizes=").split()]
    except ValueError:
        sizes = []
    if not sizes:
        raise ModelLoadError("model.txt illisible : `tree_sizes` absent ou invalide")
    position = header_end + 2
    for index, size in enumerate(sizes):
        if not data.startswith(b"Tree=%d\n" % index, position) or position + size > len(data):
            raise ModelLoadError(f"model.txt illisible : arbre {index} absent ou tronqué")
        position += size
    tail = data[position:]
    if not tail.startswith(b"end of trees\n") or b"\nend of parameters\n" not in tail:
        raise ModelLoadError("model.txt illisible : fin des arbres ou des paramètres absente")
