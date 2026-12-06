"""F06 R11 à R13 : stratégie `ml_classifier` (`strategies.ml_classifier`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel

from market_fixtures import sessions, synthetic_market
from support.dummy_family import DummyFamily
from tradinghelper.backtest.walk_forward import add_months
from tradinghelper.config import StrategyEntry, load_config
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import build_arrays
from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models.dataset import FeatureCache, TrainingSet, training_rows
from tradinghelper.models.family import FAMILIES, TrainingError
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


# --- T14 : `fit` en mode walk-forward (R2, R3) ---------------------------------------------------

LONG_DAYS = sessions(date(2014, 1, 6), 700)
SINCE, UNTIL = LONG_DAYS[100], LONG_DAYS[650]
FAST_LGBM = {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 40, "num_threads": 1}


@pytest.fixture(scope="module")
def long_market() -> MarketData:
    return synthetic_market(UNIVERSE, LONG_DAYS, seed=43)


@pytest.fixture(scope="module")
def long_cache(long_market: MarketData) -> FeatureCache:
    return BuildContext.for_data(long_market).cache


class SpyFamily(DummyFamily):
    """Famille factice qui garde les ensembles reçus par `fit`."""

    def __init__(self) -> None:
        super().__init__()
        self.sets: list[tuple[TrainingSet, TrainingSet, TrainingSet]] = []

    def fit(  # type: ignore[override]
        self,
        train: TrainingSet,
        valid: TrainingSet,
        all_rows: TrainingSet,
        hyperparams: BaseModel,
        seed: int,
    ) -> Any:
        self.sets.append((train, valid, all_rows))
        return super().fit(train, valid, all_rows, hyperparams, seed)


@dataclass(frozen=True)
class SpyCache(FeatureCache):
    """Cache qui enregistre les fenêtres demandées."""

    reads: list[tuple[str, date | None, date]] = field(
        default_factory=list, compare=False, repr=False
    )

    def rows_between(self, since: date | None, until: date) -> slice:
        self.reads.append(("between", since, until))
        return super().rows_between(since, until)

    def rows_on(self, day: date) -> Any:
        self.reads.append(("on", None, day))
        return super().rows_on(day)


def _strategy(
    cache: FeatureCache,
    family: Any = None,
    *,
    params: dict[str, Any] | None = None,
    **kwargs: Any,
) -> MlClassifier:
    family = family or SpyFamily()
    raw = params or {}
    return MlClassifier(
        id=family.name,
        params=MlClassifierParams(family=family.name, seed=3, **raw),
        cache=cache,
        family=family,
        hyperparams=family.validate_hyperparams(raw.get("hyperparams", {})),
        **kwargs,
    )


def test_fit_trains_on_view_rows(long_market: MarketData, long_cache: FeatureCache) -> None:
    family = SpyFamily()
    recorder: list[MlClassifier] = []
    strategy = _strategy(long_cache, family, recorder=recorder)

    strategy.fit(long_market.view(UNTIL, SINCE), UNTIL)

    ((train, valid, all_rows),) = family.sets
    expected = training_rows(
        long_cache, direction_arrays(long_market.view(UNTIL, SINCE), UNTIL, h=5), SINCE, UNTIL
    )
    np.testing.assert_array_equal(all_rows.x, expected.x)
    np.testing.assert_array_equal(all_rows.y, expected.y)
    assert all_rows.dates.min() == np.datetime64(LONG_DAYS[251])  # warm-up porté par le cache
    assert all_rows.dates.max() == np.datetime64(LONG_DAYS[650 - 6])  # h+1 dernières sans label
    v0 = np.datetime64(add_months(UNTIL, -6))
    assert (valid.dates >= v0).all()
    assert (train.horizon_end < v0).all()
    assert strategy.model is not None
    assert recorder == [strategy]


def test_fit_since_after_warm_up(long_market: MarketData, long_cache: FeatureCache) -> None:
    """`since` borne les lignes d'entraînement, même si le cache a des lignes plus anciennes."""
    family = SpyFamily()
    since = LONG_DAYS[300]

    _strategy(long_cache, family).fit(long_market.view(UNTIL, since), UNTIL)

    assert family.sets[0][2].dates.min() == np.datetime64(since)


def test_fit_reads_no_cache_row_after_until(long_market: MarketData) -> None:
    full = BuildContext.for_data(long_market).cache
    spy = SpyCache(until=full.until, dates=full.dates, symbols=full.symbols, matrix=full.matrix)

    _strategy(spy).fit(long_market.view(UNTIL, SINCE), UNTIL)

    assert spy.reads == [("between", SINCE, UNTIL)]
    window = spy.rows_between(SINCE, UNTIL)
    assert spy.dates[window.stop - 1] <= np.datetime64(UNTIL)
    assert spy.dates[window.stop] > np.datetime64(UNTIL)  # le cache va au-delà : non lu


def test_fit_full_vs_truncated_cache_same_model(long_market: MarketData) -> None:
    """ADR 0004 : un `fit` sur le cache des données complètes et sur celui de
    `truncated(until)` produit le même `model.txt`."""
    truncated = long_market.truncated(UNTIL)
    texts = []
    for data in (long_market, truncated):
        strategy = _strategy(
            BuildContext.for_data(data).cache,
            FAMILIES["lgbm_dir5"],
            params={"hyperparams": FAST_LGBM},
        )
        strategy.fit(data.view(UNTIL, SINCE), UNTIL)
        assert strategy.model is not None
        texts.append(strategy.model.to_text())

    assert texts[0] == texts[1]


def test_label_fn_injection(long_market: MarketData, long_cache: FeatureCache) -> None:
    calls: list[tuple[date, FeatureCache]] = []

    def label_fn(history: Any, until: date, cache: FeatureCache) -> DirectionArrays:
        calls.append((until, cache))
        return direction_arrays(history, until, h=1)

    family = SpyFamily()
    _strategy(long_cache, family, label_fn=label_fn).fit(long_market.view(UNTIL, SINCE), UNTIL)

    assert calls == [(UNTIL, long_cache)]
    all_rows = family.sets[0][2]
    assert all_rows.dates.max() == np.datetime64(LONG_DAYS[650 - 2])  # h = 1 : 2 séances


def test_fit_uses_h_and_threshold(long_market: MarketData, long_cache: FeatureCache) -> None:
    family = SpyFamily()
    strategy = _strategy(long_cache, family, params={"h": 3, "threshold": 0.01})

    strategy.fit(long_market.view(UNTIL, SINCE), UNTIL)

    expected = direction_arrays(long_market.view(UNTIL, SINCE), UNTIL, h=3, threshold=0.01)
    rows = training_rows(long_cache, expected, SINCE, UNTIL)
    np.testing.assert_array_equal(family.sets[0][2].y, rows.y)


def test_fit_noop_when_model_loaded(long_market: MarketData, long_cache: FeatureCache) -> None:
    """Décision 1 du plan : en mode production, `fit` ne réentraîne pas le modèle chargé."""
    family = SpyFamily()
    loaded = _strategy(long_cache, SpyFamily())
    loaded.fit(long_market.view(UNTIL, SINCE), UNTIL)
    recorder: list[MlClassifier] = []
    strategy = _strategy(long_cache, family, model=loaded.model, recorder=recorder)

    strategy.fit(long_market.view(UNTIL, SINCE), UNTIL)

    assert family.sets == []
    assert strategy.model is loaded.model
    assert recorder == []


def test_fit_training_error_names_segment(
    long_market: MarketData, long_cache: FeatureCache
) -> None:
    """Fenêtre sans ligne d'entraînement (warm-up) : `TrainingError` nommant le segment."""
    until = LONG_DAYS[300]

    with pytest.raises(TrainingError, match=rf"segment {LONG_DAYS[0]}\.\.{until} : "):
        _strategy(long_cache).fit(long_market.view(until, LONG_DAYS[0]), until)
