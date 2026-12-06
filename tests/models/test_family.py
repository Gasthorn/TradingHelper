"""F06 R14 : protocole `ModelFamily` et registre `FAMILIES` (`models.family`)."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pytest
from pydantic import ValidationError

from support.dummy_family import DummyFamily, DummyParams
from tradinghelper.models.dataset import TrainingSet
from tradinghelper.models.family import FAMILIES, FittedModel, ModelFamily, ModelLoadError


def _rows(n: int = 40, seed: int = 0) -> TrainingSet:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, 3))
    y = (x[:, 0] > 0).astype(np.float64)
    dates = np.datetime64("2020-01-01") + np.arange(n).astype("timedelta64[D]")
    end = dates + np.timedelta64(6, "D")
    return TrainingSet(dates=dates, symbols=np.full(n, "AAA"), x=x, y=y, horizon_end=end)


def test_families_registry_is_read_only_mapping() -> None:
    """Registre nom → famille, en lecture seule ; chaque famille porte son nom (`lgbm_dir5`
    est ajoutée en T11)."""
    assert isinstance(FAMILIES, Mapping)
    with pytest.raises(TypeError):
        FAMILIES["x"] = DummyFamily()  # type: ignore[index]
    for name, family in FAMILIES.items():
        assert isinstance(family, ModelFamily)
        assert family.name == name


def test_family_protocol_runtime_checkable() -> None:
    family = DummyFamily()
    rows = _rows()

    model = family.fit(rows, rows, rows, family.validate_hyperparams({}), seed=0)

    assert isinstance(family, ModelFamily)
    assert isinstance(model, FittedModel)
    p = model.predict(rows.x)
    assert p.shape == (len(rows),)
    assert ((p > 0) & (p < 1)).all()
    assert model.contributions(rows.x).shape == rows.x.shape
    assert model.n_iter == 7
    reloaded = family.load(model.to_text())
    np.testing.assert_array_equal(reloaded.predict(rows.x), p)
    assert reloaded.to_text() == model.to_text()


def test_non_family_is_rejected() -> None:
    class Incomplete:
        name = "incomplete"

        def fit(self) -> None: ...

    assert not isinstance(Incomplete(), ModelFamily)


def test_validate_hyperparams_strict() -> None:
    family = DummyFamily()

    assert family.validate_hyperparams({"n_iter": 3}) == DummyParams(n_iter=3)
    with pytest.raises(ValidationError, match="extra"):
        family.validate_hyperparams({"inconnu": 1})
    with pytest.raises(ValidationError):
        family.validate_hyperparams({"n_iter": "3"})  # strict : pas de conversion


def test_load_garbage_raises_model_load_error() -> None:
    with pytest.raises(ModelLoadError):
        DummyFamily().load("pas un modèle")
