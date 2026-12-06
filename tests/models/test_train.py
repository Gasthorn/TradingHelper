"""F06 R1, R4, R6, R16 : entraînement d'une famille (`models.train`)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

import pytest

from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.features.builder import FEATURE_SET_VERSION
from tradinghelper.models import train
from tradinghelper.models.train import model_id, recipe_hash
from tradinghelper.strategies.ml_classifier import MlClassifierParams

CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)
PARAMS: dict[str, object] = {
    "family": "lgbm_dir5",
    "seed": 42,
    "hyperparams": {"num_leaves": 15, "learning_rate": 0.1},
}
DATA_HASH = "sha256:" + "ab" * 32
RECIPE = "sha256:" + "9c" * 32
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
SESSION = date(2026, 12, 4)


def _recipe(params: dict[str, object] = PARAMS, *, active: bool = True,
            config: BacktestConfig = CONFIG) -> str:  # fmt: skip
    entry = StrategyEntry(id="lgbm_dir5", type="ml_classifier", active=active, params=params)
    return recipe_hash(entry, MlClassifierParams.model_validate(params), config)


# --- recipe_hash ---------------------------------------------------------------------------------


def test_recipe_hash_canonical() -> None:
    """JSON canonique (clés triées, séparateurs `,` `:`) : l'ordre des clés est indifférent."""
    reordered = {"hyperparams": {"learning_rate": 0.1, "num_leaves": 15}, "seed": 42,
                 "family": "lgbm_dir5"}  # fmt: skip

    value = _recipe()

    assert re.fullmatch(r"sha256:[0-9a-f]{64}", value)
    assert _recipe(reordered) == value
    expected = {
        "type": "ml_classifier",
        "params": MlClassifierParams.model_validate(PARAMS).model_dump(mode="json"),
        "feature_set_version": FEATURE_SET_VERSION,
        "backtest_config": CONFIG.model_dump(mode="json"),
    }
    text = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert value == "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_recipe_hash_changes_with_params_fsv_and_config(monkeypatch: pytest.MonkeyPatch) -> None:
    base = _recipe()
    changed = {
        _recipe({**PARAMS, "seed": 43}),
        _recipe({**PARAMS, "buy_threshold": 0.6}),
        _recipe({**PARAMS, "hyperparams": {"num_leaves": 16, "learning_rate": 0.1}}),
        _recipe(config=CONFIG.model_copy(update={"slippage_bps": 6.0})),
        _recipe(config=CONFIG.model_copy(update={"train_years": 4})),
    }
    monkeypatch.setattr(train, "FEATURE_SET_VERSION", FEATURE_SET_VERSION + 1)
    changed.add(_recipe())

    assert base not in changed
    assert len(changed) == 6


def test_recipe_hash_ignores_active_and_git_sha() -> None:
    """`active` n'est pas dans la recette ; le code (`git_sha`) non plus (seul `model_id` le
    prend en compte). Une valeur par défaut explicite ou omise donne la même recette."""
    assert _recipe(active=False) == _recipe()
    assert _recipe({**PARAMS, "h": 5, "max_weight": 0.15}) == _recipe()


# --- model_id ------------------------------------------------------------------------------------


def test_model_id_format() -> None:
    value = model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, SHA)

    assert re.fullmatch(r"lgbm_dir5_20261204_[0-9a-f]{6}", value)
    h6 = hashlib.sha256((DATA_HASH + RECIPE + SHA).encode("utf-8")).hexdigest()[:6]
    assert value == f"lgbm_dir5_20261204_{h6}"


def test_model_id_changes_with_data_recipe_or_sha() -> None:
    base = model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, SHA)
    others = {
        model_id("lgbm_dir5", SESSION, "sha256:" + "cd" * 32, RECIPE, SHA),
        model_id("lgbm_dir5", SESSION, DATA_HASH, "sha256:" + "9d" * 32, SHA),
        model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, "0" * 40),
        model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, None),
    }

    assert base not in others
    assert len(others) == 4
    # Sans `git_sha` (hors dépôt git), la chaîne vide le remplace : identifiant stable.
    h6 = hashlib.sha256((DATA_HASH + RECIPE).encode("utf-8")).hexdigest()[:6]
    assert model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, None).endswith(h6)
    assert model_id("lgbm_dir5", date(2026, 12, 7), DATA_HASH, RECIPE, SHA) != base
