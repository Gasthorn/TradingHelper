"""F06 R11 à R13 : stratégie `ml_classifier` (`strategies.ml_classifier`)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from market_fixtures import sessions, synthetic_market
from tradinghelper.config import StrategyEntry, load_config
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import build_arrays
from tradinghelper.models.lgbm import LgbmParams
from tradinghelper.strategies import REGISTRY, StrategyConfigError, build
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.ml_classifier import MlClassifier, MlClassifierParams
from tradinghelper.strategies.registry import BuildContext

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
DAYS = sessions(date(2015, 1, 5), 300)
UNIVERSE = ("AAA", "BBB", "CCC")


@pytest.fixture(scope="module")
def market() -> MarketData:
    return synthetic_market(UNIVERSE, DAYS, seed=41)


@pytest.fixture(scope="module")
def context(market: MarketData) -> BuildContext:
    return BuildContext.for_data(market)


def _entry(**params: Any) -> StrategyEntry:
    base: dict[str, Any] = {"family": "lgbm_dir5", "seed": 42}
    return StrategyEntry(id="lgbm_dir5", type="ml_classifier", params={**base, **params})


# --- contexte de construction --------------------------------------------------------------------


def test_build_context_for_data(market: MarketData, context: BuildContext) -> None:
    """Cache construit une fois sur toutes les données chargées (ADR 0004)."""
    arrays = build_arrays(market, DAYS[-1])

    assert context.market_data is market
    assert context.models_root is None
    assert context.cache.until == DAYS[-1]
    np.testing.assert_array_equal(context.cache.matrix, arrays.matrix)
    assert BuildContext.for_data(market, Path("x")).models_root == Path("x")


def test_build_context_for_empty_data_raises() -> None:
    empty = MarketData.from_prices({"SPY": []}, benchmark="SPY", universe=())

    with pytest.raises(ValueError, match="aucune donnée"):
        BuildContext.for_data(empty)


# --- registre et paramètres (R11) ----------------------------------------------------------------


def test_registry_has_ml_classifier() -> None:
    assert "ml_classifier" in REGISTRY
    assert len(REGISTRY) == 5


def test_config_entry_builds(context: BuildContext) -> None:
    entries = {e.id: e for e in load_config(REPO_CONFIG).strategies.strategies}
    entry = entries["lgbm_dir5"]

    built = build(entry, context)

    assert isinstance(built, MlClassifier)
    assert isinstance(built, Strategy)
    assert built.id == "lgbm_dir5"
    assert built.params == MlClassifierParams(family="lgbm_dir5", seed=42)
    assert built.hyperparams == LgbmParams()
    assert built.cache is context.cache
    assert built.model is None  # mode walk-forward : non entraîné


def test_params_defaults() -> None:
    params = MlClassifierParams(family="lgbm_dir5", seed=0)

    assert (params.h, params.threshold) == (5, 0.0)
    assert (params.buy_threshold, params.sell_threshold) == (0.55, 0.45)
    assert params.max_weight == 0.15
    assert (params.test_months, params.val_months) == (3, 6)
    assert params.hyperparams == {}


INVALID = {
    "id_mismatch": ({"id": "autre"}, r"autre : id : doit valoir 'lgbm_dir5'"),
    "sell_gt_half": ({"sell_threshold": 0.51}, r"lgbm_dir5 : params.*sell_threshold"),
    "buy_lt_half": ({"buy_threshold": 0.49}, r"lgbm_dir5 : params.*buy_threshold"),
    "sell_zero": ({"sell_threshold": 0.0}, r"lgbm_dir5 : params.*sell_threshold"),
    "buy_one": ({"buy_threshold": 1.0}, r"lgbm_dir5 : params.*buy_threshold"),
    "max_weight_zero": ({"max_weight": 0.0}, r"lgbm_dir5 : params\.max_weight"),
    "max_weight_gt_1": ({"max_weight": 1.5}, r"lgbm_dir5 : params\.max_weight"),
    "unknown_hyperparam": (
        {"hyperparams": {"max_depth": 3}},
        r"lgbm_dir5 : params\.hyperparams\.max_depth",
    ),
    "wrong_hyperparam_type": (
        {"hyperparams": {"num_leaves": "31"}},
        r"lgbm_dir5 : params\.hyperparams\.num_leaves",
    ),
    "unknown_family": ({"family": "xgb_dir5", "id": "xgb_dir5"}, r"xgb_dir5 : params\.family"),
    "seed_negative": ({"seed": -1}, r"lgbm_dir5 : params\.seed"),
    "seed_bool": ({"seed": True}, r"lgbm_dir5 : params\.seed"),
    "seed_missing": ({"seed": None}, r"lgbm_dir5 : params\.seed"),
    "unknown_param": ({"horizon": 5}, r"lgbm_dir5 : params\.horizon"),
    "h_zero": ({"h": 0}, r"lgbm_dir5 : params\.h"),
    "threshold_nan": ({"threshold": float("nan")}, r"lgbm_dir5 : params\.threshold"),
    "val_months_zero": ({"val_months": 0}, r"lgbm_dir5 : params\.val_months"),
}


@pytest.mark.parametrize("case", list(INVALID))
def test_invalid_params(case: str, context: BuildContext) -> None:
    overrides, message = INVALID[case]
    overrides = dict(overrides)
    entry_id = overrides.pop("id", None)
    params: dict[str, Any] = {"family": "lgbm_dir5", "seed": 42, **overrides}
    params = {k: v for k, v in params.items() if v is not None}
    entry = StrategyEntry(
        id=entry_id or str(params.get("family")), type="ml_classifier", params=params
    )

    with pytest.raises(StrategyConfigError, match=message):
        build(entry, context)


def test_missing_context_raises() -> None:
    with pytest.raises(StrategyConfigError, match=r"lgbm_dir5 : contexte : données requises"):
        build(_entry())


def test_invalid_params_reported_before_missing_context() -> None:
    """Une erreur de configuration (code 2) est signalée même sans données chargées."""
    with pytest.raises(StrategyConfigError, match=r"params\.max_weight"):
        build(_entry(max_weight=2.0))


def test_seed_copied_to_strategy(context: BuildContext) -> None:
    built = build(_entry(seed=7), context)

    assert built.seed == 7


def test_hyperparams_validated_by_family(context: BuildContext) -> None:
    built = build(_entry(hyperparams={"num_leaves": 15, "num_threads": 1}), context)

    assert isinstance(built, MlClassifier)
    assert built.hyperparams == LgbmParams(num_leaves=15, num_threads=1)


def test_baselines_accept_context(context: BuildContext) -> None:
    """Les baselines ignorent le contexte (ADR 0004)."""
    entry = StrategyEntry(id="buy_hold", type="buy_hold")

    assert build(entry, context) == build(entry)
