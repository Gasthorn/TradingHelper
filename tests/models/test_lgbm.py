"""F06 R3, R16 : famille `lgbm_dir5` (`models.lgbm`)."""

from __future__ import annotations

from typing import Any

import lightgbm as lgb
import numpy as np
import pytest
from pydantic import ValidationError

from tradinghelper.features.builder import FEATURE_COLUMNS
from tradinghelper.models import lgbm as lgbm_module
from tradinghelper.models.dataset import TrainingSet
from tradinghelper.models.evaluate import log_loss
from tradinghelper.models.family import FAMILIES, FittedModel, ModelFamily
from tradinghelper.models.lgbm import LgbmDir5, LgbmModel, LgbmParams

N_FEATURES = len(FEATURE_COLUMNS)
FAST = {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 80, "num_threads": 2}


def _rows(n: int, seed: int, *, noise: float = 1.0, start: int = 0) -> TrainingSet:
    """`n` lignes chronologiques (2 symboles par séance) ; label = signe de `x0 + bruit`."""
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, N_FEATURES))
    y = (x[:, 0] + noise * rng.normal(size=n) > 0).astype(np.float64)
    day = np.datetime64("2018-01-01") + (start + np.arange(n) // 2).astype("timedelta64[D]")
    return TrainingSet(
        dates=day,
        symbols=np.tile(np.array(["AAA", "BBB"]), n // 2 + 1)[:n],
        x=x,
        y=y,
        horizon_end=day + np.timedelta64(6, "D"),
    )


def _concat(a: TrainingSet, b: TrainingSet) -> TrainingSet:
    return TrainingSet(
        dates=np.concatenate([a.dates, b.dates]),
        symbols=np.concatenate([a.symbols, b.symbols]),
        x=np.vstack([a.x, b.x]),
        y=np.concatenate([a.y, b.y]),
        horizon_end=np.concatenate([a.horizon_end, b.horizon_end]),
    )


@pytest.fixture(scope="module")
def data() -> tuple[TrainingSet, TrainingSet, TrainingSet]:
    train = _rows(1200, seed=1)
    valid = _rows(400, seed=2, start=700)
    return train, valid, _concat(train, valid)


def _fit(
    data: tuple[TrainingSet, TrainingSet, TrainingSet], seed: int = 7, **overrides: Any
) -> LgbmModel:
    family = LgbmDir5()
    params = family.validate_hyperparams({**FAST, **overrides})
    return family.fit(*data, params, seed)


# --- hyperparamètres -----------------------------------------------------------------------------


def test_params_defaults() -> None:
    """Décision 4 du plan."""
    params = LgbmParams()

    assert params.num_leaves == 31
    assert params.learning_rate == 0.05
    assert params.min_data_in_leaf == 100
    assert params.num_boost_round == 1000
    assert params.early_stopping_rounds == 50
    assert params.num_threads == 4
    assert LgbmDir5().validate_hyperparams({}) == params


@pytest.mark.parametrize(
    "raw",
    [
        {"inconnu": 1},
        {"num_leaves": "31"},
        {"num_leaves": 31.0},
        {"learning_rate": "0.1"},
        {"num_leaves": 1},
        {"learning_rate": 0.0},
        {"num_boost_round": 0},
        {"early_stopping_rounds": 0},
        {"num_threads": 0},
        {"min_data_in_leaf": 0},
    ],
)
def test_params_reject_unknown_and_wrong_types(raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LgbmDir5().validate_hyperparams(raw)


def test_family_registered() -> None:
    family = FAMILIES["lgbm_dir5"]

    assert isinstance(family, LgbmDir5)
    assert isinstance(family, ModelFamily)
    assert family.name == "lgbm_dir5"


# --- apprentissage -------------------------------------------------------------------------------


def _reference_best_iteration(
    train: TrainingSet, valid: TrainingSet, seed: int, rounds: int
) -> int:
    """Meilleure itération (1re atteinte du minimum de log-loss de validation) d'un modèle
    entraîné sans early stopping, mêmes paramètres."""
    booster = lgb.train(
        lgbm_module.booster_params(LgbmParams(**FAST), seed),
        lgb.Dataset(train.x, label=train.y),
        num_boost_round=rounds,
    )
    losses = [
        log_loss(valid.y, np.asarray(booster.predict(valid.x, num_iteration=k)))
        for k in range(1, rounds + 1)
    ]
    return int(np.argmin(losses)) + 1


def test_early_stopping_then_refit_with_n_iter(
    data: tuple[TrainingSet, TrainingSet, TrainingSet],
) -> None:
    train, valid, all_rows = data
    rounds = FAST["num_boost_round"]

    # Patience = nombre maximal d'itérations : l'early stopping voit toute la courbe.
    model = _fit(data, early_stopping_rounds=rounds)

    assert isinstance(model, FittedModel)
    assert 1 <= model.n_iter < rounds
    assert model.n_iter == _reference_best_iteration(train, valid, 7, rounds)
    # Modèle final : réentraîné sur toutes les lignes avec exactement `n_iter` arbres.
    assert model.booster.num_trees() == model.n_iter
    refit = lgb.train(
        lgbm_module.booster_params(LgbmParams(**FAST), 7),
        lgb.Dataset(all_rows.x, label=all_rows.y, feature_name=list(FEATURE_COLUMNS)),
        num_boost_round=model.n_iter,
    )
    np.testing.assert_array_equal(refit.predict(all_rows.x), model.booster.predict(all_rows.x))


def test_n_iter_is_max_when_validation_keeps_improving() -> None:
    """Signal fort, peu d'itérations : la log-loss de validation baisse jusqu'au bout."""
    train = _rows(1200, seed=3, noise=0.0)
    valid = _rows(400, seed=4, noise=0.0, start=700)

    model = _fit((train, valid, _concat(train, valid)), num_boost_round=10)

    assert model.n_iter == 10


def test_training_order_preserved(
    monkeypatch: pytest.MonkeyPatch, data: tuple[TrainingSet, TrainingSet, TrainingSet]
) -> None:
    """Aucun mélange : les jeux LightGBM reçoivent les lignes dans l'ordre temporel, sans
    sous-échantillonnage (bagging désactivé)."""
    seen: list[np.ndarray] = []
    original = lgb.Dataset

    def spy(data_: np.ndarray, *args: Any, **kwargs: Any) -> lgb.Dataset:
        seen.append(np.array(data_, copy=True))
        return original(data_, *args, **kwargs)

    monkeypatch.setattr(lgbm_module.lgb, "Dataset", spy)
    train, valid, all_rows = data

    model = _fit(data)

    assert len(seen) == 3
    np.testing.assert_array_equal(seen[0], train.x)
    np.testing.assert_array_equal(seen[1], valid.x)
    np.testing.assert_array_equal(seen[2], all_rows.x)
    text = model.to_text()
    assert "[bagging_fraction: 1]" in text
    assert "[feature_fraction: 1]" in text


def test_same_seed_same_model_text(data: tuple[TrainingSet, TrainingSet, TrainingSet]) -> None:
    first = _fit(data, seed=11).to_text()
    second = _fit(data, seed=11).to_text()

    assert first == second
    assert "\r" not in first
    assert first.endswith("\n")


def test_deterministic_params_set(data: tuple[TrainingSet, TrainingSet, TrainingSet]) -> None:
    text = _fit(data, seed=13).to_text()

    assert "[deterministic: 1]" in text
    assert "[force_col_wise: 1]" in text
    assert "[num_threads: 2]" in text
    assert "[seed: 13]" in text
    assert "[objective: binary]" in text
    assert "feature_names=" + " ".join(FEATURE_COLUMNS) in text


def test_fit_rejects_wrong_width(data: tuple[TrainingSet, TrainingSet, TrainingSet]) -> None:
    train, valid, all_rows = data
    narrow = TrainingSet(train.dates, train.symbols, train.x[:, :3], train.y, train.horizon_end)

    with pytest.raises(ValueError, match="colonnes"):
        LgbmDir5().fit(narrow, valid, all_rows, LgbmParams(**FAST), 0)
