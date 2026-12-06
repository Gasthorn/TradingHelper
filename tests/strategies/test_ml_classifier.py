"""F06 R11 à R13 : stratégie `ml_classifier` (`strategies.ml_classifier`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions, synthetic_market
from model_fixtures import StoredModel, card_data, write_registry
from support.dummy_family import DummyFamily
from tradinghelper.backtest.engine import run
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.backtest.walk_forward import add_months
from tradinghelper.config import BacktestConfig, StrategyEntry, load_config
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION, build_arrays
from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models.dataset import FeatureCache, TrainingSet, training_rows
from tradinghelper.models.family import FAMILIES, ModelLoadError, TrainingError
from tradinghelper.models.lgbm import LgbmParams
from tradinghelper.schemas import FeatureContribution, PortfolioFile, Signal
from tradinghelper.strategies import REGISTRY, StrategyConfigError, build
from tradinghelper.strategies.base import (
    DecisionContext,
    SignalAnnotation,
    SignalAnnotator,
    Strategy,
    validate_weights,
)
from tradinghelper.strategies.ml_classifier import MlClassifier, MlClassifierParams, Prediction
from tradinghelper.strategies.registry import BuildContext

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
DAYS = sessions(date(2015, 1, 5), 300)
UNIVERSE = ("AAA", "BBB", "CCC")
N_FEATURES = len(FEATURE_COLUMNS)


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


# --- T15 : politique de décision (R12) -----------------------------------------------------------

POLICY_DAYS = sessions(date(2021, 3, 1), 10)
POLICY_DAY = POLICY_DAYS[5]
POLICY_SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE")


@pytest.fixture(scope="module")
def policy_market() -> MarketData:
    prices = {s: flat_bars(POLICY_DAYS) for s in (*POLICY_SYMBOLS, BENCHMARK)}
    return make_market(prices, universe=POLICY_SYMBOLS)


@dataclass(frozen=True)
class ColumnModel:
    """Modèle factice : `p` = colonne 0 de la ligne de features."""

    n_iter: int = 1

    def predict(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(x[:, 0], dtype=np.float64)

    def contributions(self, x: np.ndarray) -> np.ndarray:
        return np.zeros_like(x)

    def to_text(self) -> str:
        return "column\n"


def _policy(
    probabilities: dict[str, float], *, day: date = POLICY_DAY, **params: Any
) -> MlClassifier:
    """Stratégie chargée (mode production) dont le cache donne `p` par symbole à `day`."""
    symbols = sorted(probabilities)
    matrix = np.zeros((len(symbols), N_FEATURES))
    matrix[:, 0] = [probabilities[s] for s in symbols]
    cache = FeatureCache(
        until=POLICY_DAYS[-1],
        dates=np.full(len(symbols), np.datetime64(day, "D")),
        symbols=np.array(symbols, dtype=np.str_) if symbols else np.array([], dtype=np.str_),
        matrix=matrix,
    )
    return _strategy(cache, params=params or None, model=ColumnModel())


def _ctx(
    market: MarketData,
    weights: dict[str, float] | None = None,
    positions: dict[str, int] | None = None,
    day: date = POLICY_DAY,
) -> DecisionContext:
    weights = weights or {}
    positions = positions if positions is not None else {s: 10 for s, w in weights.items() if w}
    return DecisionContext(
        date=day, data=market.view(day), cash=1000.0, positions=positions, weights=weights,
        equity=10_000.0,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("p", "status"),
    [
        (0.5501, "BUY"),
        (0.55, "HOLD"),
        (0.5, "HOLD"),
        (0.45, "HOLD"),
        (0.4499, "SELL"),
        (0.99, "BUY"),
        (0.01, "SELL"),
    ],
)
def test_policy_statuses(policy_market: MarketData, p: float, status: str) -> None:
    """Seuils stricts : BUY si `p > 0.55`, SELL si `p < 0.45`, HOLD sinon. Position détenue
    à 0,1 sur `AAA`."""
    strategy = _policy({"AAA": p})

    target = strategy.decide(_ctx(policy_market, {"AAA": 0.1}))

    if status == "HOLD":
        assert target is None
        return
    assert target is not None
    if status == "BUY":
        assert target.weights["AAA"] > 0
    else:
        assert "AAA" not in target.weights


def test_hold_keeps_weight(policy_market: MarketData) -> None:
    """HOLD détenu : poids courant recopié (le moteur ne le vend pas, F04 R5)."""
    strategy = _policy({"AAA": 0.5, "BBB": 0.7})
    weights = {"AAA": 0.12345, "CCC": 0.2}  # CCC sans ligne de features : HOLD

    target = strategy.decide(_ctx(policy_market, weights))

    assert target is not None
    assert target.weights["AAA"] == 0.12345
    assert target.weights["CCC"] == 0.2
    assert set(target.weights) == {"AAA", "BBB", "CCC"}


def test_buy_budget_and_cap_excess_cash(policy_market: MarketData) -> None:
    """`B = 1 - Σ HOLD = 0.7` ; BUY BBB (p=0.9), CCC (0.6), DDD (0.6) : parts 0.4/0.6, 0.1/0.6,
    0.1/0.6 de B, plafonnées à 0.15 ; excédent en cash."""
    strategy = _policy({"AAA": 0.5, "BBB": 0.9, "CCC": 0.6, "DDD": 0.6, "EEE": 0.3})

    target = strategy.decide(_ctx(policy_market, {"AAA": 0.3, "EEE": 0.1}))

    assert target is not None
    b = 1 - 0.3
    assert target.weights["AAA"] == 0.3
    assert target.weights["BBB"] == 0.15  # 0.7 * 0.4 / 0.6 = 0.467 → plafond
    assert target.weights["CCC"] == pytest.approx(b * 0.1 / 0.6)  # 0.1167 < 0.15
    assert target.weights["DDD"] == pytest.approx(b * 0.1 / 0.6)
    assert "EEE" not in target.weights  # SELL → cible 0
    assert sum(target.weights.values()) < 1  # excédent du plafond en cash, non redistribué


def test_buy_weights_with_higher_cap(policy_market: MarketData) -> None:
    strategy = _policy({"AAA": 0.8, "BBB": 0.6}, max_weight=1.0)

    target = strategy.decide(_ctx(policy_market))

    assert target is not None
    assert target.weights["AAA"] == pytest.approx(0.75)
    assert target.weights["BBB"] == pytest.approx(0.25)
    assert sum(target.weights.values()) == pytest.approx(1.0)


def test_sell_targets_zero(policy_market: MarketData) -> None:
    strategy = _policy({"AAA": 0.2, "BBB": 0.5})

    target = strategy.decide(_ctx(policy_market, {"AAA": 0.3, "BBB": 0.2}))

    assert target is not None
    assert "AAA" not in target.weights
    assert target.weights == {"BBB": 0.2}


@pytest.mark.parametrize(
    ("probabilities", "weights"),
    [
        ({"AAA": 0.5, "BBB": 0.46}, {"AAA": 0.3}),  # que des HOLD
        ({"AAA": 0.5, "BBB": 0.1}, {"AAA": 0.3}),  # SELL sur BBB non détenu
        ({}, {"AAA": 0.3}),  # aucune ligne de features
        ({"AAA": 0.1, "BBB": 0.2}, {}),  # portefeuille vide, que des SELL
    ],
    ids=["hold_seuls", "sell_non_detenu", "aucune_ligne", "sell_portefeuille_vide"],
)
def test_none_when_nothing_changes(
    policy_market: MarketData, probabilities: dict[str, float], weights: dict[str, float]
) -> None:
    assert _policy(probabilities).decide(_ctx(policy_market, weights)) is None


def test_missing_features_is_hold(policy_market: MarketData) -> None:
    """Un candidat sans ligne à `ctx.date` (warm-up, en retard) garde son poids, n'est pas vendu."""
    strategy = _policy({"BBB": 0.9})

    target = strategy.decide(_ctx(policy_market, {"AAA": 0.25, "DDD": 0.05}))

    assert target is not None
    assert target.weights["AAA"] == 0.25
    assert target.weights["DDD"] == 0.05
    assert target.weights["BBB"] == 0.15  # B = 0.7, une seule part → plafond


def test_rows_of_other_days_ignored(policy_market: MarketData) -> None:
    """Le cache n'a de lignes qu'au lendemain : aucun signal à `ctx.date`."""
    strategy = _policy({"AAA": 0.9}, day=POLICY_DAYS[6])

    assert strategy.decide(_ctx(policy_market)) is None


def test_benchmark_excluded(policy_market: MarketData) -> None:
    """Le benchmark n'est jamais un candidat, même avec une ligne de features."""
    strategy = _policy({"AAA": 0.9, BENCHMARK: 0.99})

    target = strategy.decide(_ctx(policy_market))

    assert target is not None
    assert BENCHMARK not in target.weights
    assert BENCHMARK not in target.reasons
    assert set(target.weights) == {"AAA"}


def test_reasons_format(policy_market: MarketData) -> None:
    strategy = _policy({"AAA": 0.67123, "BBB": 0.2, "CCC": 0.5})

    target = strategy.decide(_ctx(policy_market, {"BBB": 0.1, "CCC": 0.1}))

    assert target is not None
    assert target.reasons["AAA"] == "signal p=0.6712"
    assert target.reasons["BBB"] == "signal p=0.2000"  # SELL : raison de l'ordre de vente
    assert target.reasons["CCC"] == "signal p=0.5000"


def test_none_without_model(policy_market: MarketData) -> None:
    """Mode production sans champion (ou walk-forward avant `fit`) : aucune décision."""
    family = SpyFamily()
    strategy = MlClassifier(
        id=family.name,
        params=MlClassifierParams(family=family.name, seed=0),
        cache=_policy({"AAA": 0.9}).cache,
        family=family,
        hyperparams=family.validate_hyperparams({}),
    )

    assert strategy.decide(_ctx(policy_market)) is None


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(
    p=st.lists(st.floats(0.0, 1.0), min_size=5, max_size=5),
    raw=st.lists(st.floats(0.0, 1.0), min_size=5, max_size=5),
    cash_share=st.floats(0.0, 1.0),
    present=st.lists(st.booleans(), min_size=5, max_size=5),
    max_weight=st.floats(0.01, 1.0),
)
def test_weights_valid_for_engine(
    policy_market: MarketData,
    p: list[float],
    raw: list[float],
    cash_share: float,
    present: list[bool],
    max_weight: float,
) -> None:
    total = sum(raw)
    weights = {
        s: (1 - cash_share) * w / total for s, w in zip(POLICY_SYMBOLS, raw, strict=True) if total
    }
    probabilities = {s: v for s, v, keep in zip(POLICY_SYMBOLS, p, present, strict=True) if keep}
    strategy = _policy(probabilities, max_weight=max_weight)

    target = strategy.decide(_ctx(policy_market, weights))

    if target is not None:
        validate_weights(target, frozenset(policy_market.universe))
        assert all(
            w <= max(max_weight, max(weights.values(), default=0)) + 1e-12
            for w in target.weights.values()
        )


# --- T16 : prédictions et explication (R13) ------------------------------------------------------


@dataclass
class ContribModel:
    """Modèle factice : contributions = ligne de features, `p` = sigmoïde(biais + somme)."""

    bias: float = 0.1
    n_iter: int = 1
    contribution_calls: int = 0

    def predict(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(1.0 / (1.0 + np.exp(-(self.bias + x.sum(axis=1)))))

    def contributions(self, x: np.ndarray) -> np.ndarray:
        self.contribution_calls += 1
        return np.asarray(x, dtype=np.float64)

    def to_text(self) -> str:
        return "contrib\n"


def _rows_strategy(rows: dict[str, np.ndarray], model: Any) -> MlClassifier:
    symbols = sorted(rows)
    cache = FeatureCache(
        until=POLICY_DAYS[-1],
        dates=np.full(len(symbols), np.datetime64(POLICY_DAY, "D")),
        symbols=np.array(symbols, dtype=np.str_),
        matrix=np.vstack([rows[s] for s in symbols]),
    )
    return _strategy(cache, model=model)


def _row(**values: float) -> np.ndarray:
    row = np.zeros(N_FEATURES)
    for name, value in values.items():
        row[FEATURE_COLUMNS.index(name)] = value
    return row


def test_predictions_fields(policy_market: MarketData) -> None:
    strategy = _policy({"AAA": 0.7, "BBB": 0.3, "CCC": 0.5})

    predictions = strategy.predictions(_ctx(policy_market))

    assert set(predictions) == {"AAA", "BBB", "CCC"}  # DDD, EEE : pas de ligne
    aaa = predictions["AAA"]
    assert isinstance(aaa, Prediction)
    assert (aaa.symbol, aaa.p, aaa.status) == ("AAA", 0.7, "BUY")
    assert aaa.confidence == pytest.approx(0.7)
    assert predictions["BBB"].status == "SELL"
    assert predictions["BBB"].confidence == pytest.approx(0.7)  # max(p, 1 - p)
    assert predictions["CCC"].status == "HOLD"
    assert predictions["CCC"].confidence == 0.5
    assert all(p.explanation == () for p in predictions.values())


def test_predictions_exclude_benchmark_and_empty_without_model(policy_market: MarketData) -> None:
    strategy = _policy({"AAA": 0.7, BENCHMARK: 0.9})
    family = SpyFamily()
    untrained = MlClassifier(
        id=family.name,
        params=MlClassifierParams(family=family.name, seed=0),
        cache=strategy.cache,
        family=family,
        hyperparams=family.validate_hyperparams({}),
    )

    assert set(strategy.predictions(_ctx(policy_market))) == {"AAA"}
    assert untrained.predictions(_ctx(policy_market), explain=True) == {}


def test_explanation_top5_without_bias(policy_market: MarketData) -> None:
    """Les 5 contributions de plus grande valeur absolue, biais exclu (il serait la plus
    grande ici)."""
    row = _row(ret_1=0.5, ret_5=-0.9, rsi_14=0.2, macd=-0.05, vol_20=0.3, atr_14=0.01)
    model = ContribModel(bias=5.0)
    strategy = _rows_strategy({"AAA": row}, model)

    explanation = strategy.predictions(_ctx(policy_market), explain=True)["AAA"].explanation

    assert explanation == (
        ("ret_5", -0.9),
        ("ret_1", 0.5),
        ("vol_20", 0.3),
        ("rsi_14", 0.2),
        ("macd", -0.05),
    )
    assert all(name in FEATURE_COLUMNS for name, _ in explanation)


def test_explanation_order_and_names(policy_market: MarketData) -> None:
    """Ex aequo de |valeur| départagés par le nom de la feature ; convertible en
    `FeatureContribution` (contrat §4)."""
    row = _row(rsi_14=0.4, ret_1=-0.4, macd=0.4, ret_20=0.1, spy_ret_1=0.1, vol_20=0.1)
    strategy = _rows_strategy({"AAA": row}, ContribModel())

    explanation = strategy.predictions(_ctx(policy_market), explain=True)["AAA"].explanation

    assert [name for name, _ in explanation] == ["macd", "ret_1", "rsi_14", "ret_20", "spy_ret_1"]
    contributions = [FeatureContribution(feature=n, contribution=c) for n, c in explanation]
    signal = Signal(
        strategy_id="lgbm_dir5", symbol="AAA", action="BUY", confidence=0.6,
        target_weight=0.1, horizon_days=5, explanation=contributions,
    )  # fmt: skip
    assert signal.explanation is not None
    assert len(signal.explanation) == 5


def test_explanation_values_match_model(policy_market: MarketData) -> None:
    """Avec LightGBM : les valeurs viennent de `contributions` (log-odds) de la ligne."""
    row_a = _row(ret_1=0.3, rsi_14=-0.2)
    row_b = _row(ret_5=0.7)
    model = ContribModel()
    strategy = _rows_strategy({"AAA": row_a, "BBB": row_b}, model)

    predictions = strategy.predictions(_ctx(policy_market), explain=True)

    assert predictions["BBB"].explanation[0] == ("ret_5", 0.7)
    assert predictions["AAA"].explanation[:2] == (("ret_1", 0.3), ("rsi_14", -0.2))
    assert model.contribution_calls == 1  # une seule passe pour toutes les lignes de la séance


def test_explain_false_skips_contributions(policy_market: MarketData) -> None:
    model = ContribModel()
    strategy = _rows_strategy({"AAA": _row(ret_1=0.4)}, model)

    strategy.predictions(_ctx(policy_market))
    strategy.decide(_ctx(policy_market))

    assert model.contribution_calls == 0


# --- T18 : mode production (R12) -----------------------------------------------------------------

CHAMPION_UNTIL = LONG_DAYS[420]
PRODUCTION_START = LONG_DAYS[430]
#: Seuils à 0,5 : presque chaque candidat est BUY ou SELL, le run passe des ordres.
PRODUCTION_PARAMS = {"buy_threshold": 0.5, "sell_threshold": 0.5}
BACKTEST = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0,
    min_rebalance=0.0,
)  # fmt: skip


@pytest.fixture(scope="module")
def champion_text(long_market: MarketData, long_cache: FeatureCache) -> str:
    strategy = _strategy(long_cache, FAMILIES["lgbm_dir5"], params={"hyperparams": FAST_LGBM})
    strategy.fit(long_market.view(CHAMPION_UNTIL, LONG_DAYS[0]), CHAMPION_UNTIL)
    assert strategy.model is not None
    return strategy.model.to_text()


def _registry(root: Path, text: str, *, champion: bool = True, **card: Any) -> Path:
    stored = StoredModel(card_data(**card), text=text)
    write_registry(root, [stored], champion=stored.card["model_id"] if champion else None)
    return root


def _production(market: MarketData, cache: FeatureCache, root: Path) -> Strategy:
    context = BuildContext(market_data=market, cache=cache, models_root=root)
    return build(_entry(**PRODUCTION_PARAMS), context)


def test_production_loads_champion(
    tmp_path: Path, long_market: MarketData, long_cache: FeatureCache, champion_text: str
) -> None:
    strategy = _production(long_market, long_cache, _registry(tmp_path, champion_text))

    assert isinstance(strategy, MlClassifier)
    assert strategy.model is not None
    assert strategy.model.to_text() == champion_text
    reference = FAMILIES["lgbm_dir5"].load(champion_text)
    symbols, matrix = long_cache.rows_on(LONG_DAYS[500])
    ctx = DecisionContext(
        date=LONG_DAYS[500], data=long_market.view(LONG_DAYS[500]), cash=10_000.0,
        positions={}, weights={}, equity=10_000.0,
    )  # fmt: skip
    predictions = strategy.predictions(ctx)
    expected = reference.predict(matrix)
    assert [predictions[s].p for s in symbols.tolist()] == expected.tolist()
    assert strategy.decide(ctx) is not None


def test_production_fit_is_noop(
    tmp_path: Path, long_market: MarketData, long_cache: FeatureCache, champion_text: str
) -> None:
    strategy = _production(long_market, long_cache, _registry(tmp_path, champion_text))
    assert isinstance(strategy, MlClassifier)
    model = strategy.model

    strategy.fit(long_market.view(LONG_DAYS[650], LONG_DAYS[100]), LONG_DAYS[650])

    assert strategy.model is model


@pytest.mark.parametrize("registry", ["sans_champion", "registre_absent", "autre_famille"])
def test_production_without_champion_returns_none(
    tmp_path: Path,
    long_market: MarketData,
    long_cache: FeatureCache,
    champion_text: str,
    registry: str,
) -> None:
    if registry == "sans_champion":
        _registry(tmp_path, champion_text, champion=False)
    elif registry == "autre_famille":
        _registry(tmp_path, champion_text, family="logreg_dir5")
    strategy = _production(long_market, long_cache, tmp_path)
    assert isinstance(strategy, MlClassifier)
    ctx = DecisionContext(
        date=LONG_DAYS[500], data=long_market.view(LONG_DAYS[500]), cash=10_000.0,
        positions={"AAA": 3}, weights={"AAA": 0.1}, equity=10_000.0,
    )  # fmt: skip

    strategy.fit(long_market.view(LONG_DAYS[650], LONG_DAYS[100]), LONG_DAYS[650])

    assert strategy.model is None  # mode production : jamais entraînée
    assert strategy.decide(ctx) is None


@pytest.mark.parametrize(
    "card",
    [
        {"feature_set_version": FEATURE_SET_VERSION + 1},
        {"features": FEATURE_COLUMNS[:-1]},
    ],
    ids=["version", "features"],
)
def test_production_feature_set_mismatch_raises(
    tmp_path: Path,
    long_market: MarketData,
    long_cache: FeatureCache,
    champion_text: str,
    card: dict[str, Any],
) -> None:
    root = _registry(tmp_path, champion_text, **card)

    with pytest.raises(ModelLoadError, match="feature"):
        _production(long_market, long_cache, root)


@pytest.mark.parametrize("corrupt", ["tronque", "vide"])
def test_corrupted_model_raises(
    tmp_path: Path,
    long_market: MarketData,
    long_cache: FeatureCache,
    champion_text: str,
    corrupt: str,
) -> None:
    text = champion_text[: len(champion_text) // 2] if corrupt == "tronque" else ""
    root = _registry(tmp_path, text)

    with pytest.raises(ModelLoadError, match=r"model.txt"):
        _production(long_market, long_cache, root)


def test_resume_equals_single_run(
    tmp_path: Path, long_market: MarketData, long_cache: FeatureCache, champion_text: str
) -> None:
    """P2 : run coupé, état relu en JSON, stratégie reconstruite, reprise == run en une fois."""
    root = _registry(tmp_path, champion_text)
    full = run(
        _production(long_market, long_cache, root), long_market, PRODUCTION_START,
        LONG_DAYS[-1], BACKTEST,
    )  # fmt: skip

    for cut in (LONG_DAYS[431], LONG_DAYS[520], LONG_DAYS[650]):
        head = run(
            _production(long_market, long_cache, root), long_market, PRODUCTION_START, cut,
            BACKTEST,
        )  # fmt: skip
        state = PortfolioState.from_file(
            PortfolioFile.model_validate_json(head.to_file().model_dump_json())
        )
        resumed = run(
            _production(long_market, long_cache, root), long_market, None, LONG_DAYS[-1],
            BACKTEST, state,
        )  # fmt: skip

        assert resumed == full
    assert full.trades  # la stratégie a réellement tradé


# --- F07 T7 : annotations des signaux (F06 A1, F07 R9, R10) -------------------------------------


def _production_ctx(market: MarketData, day: date) -> DecisionContext:
    return DecisionContext(
        date=day, data=market.view(day), cash=10_000.0, positions={}, weights={},
        equity=10_000.0,
    )  # fmt: skip


def test_annotate_same_p_as_decide(
    tmp_path: Path, long_market: MarketData, long_cache: FeatureCache, champion_text: str
) -> None:
    """Pour chaque candidat, `confidence = max(p, 1 - p)` avec le `p` de la raison de `decide`."""
    strategy = _production(long_market, long_cache, _registry(tmp_path, champion_text))
    assert isinstance(strategy, MlClassifier)
    ctx = _production_ctx(long_market, LONG_DAYS[500])

    target = strategy.decide(ctx)
    annotations = strategy.annotate(ctx)

    assert target is not None
    assert set(annotations) == set(target.reasons) == set(UNIVERSE)
    for symbol, annotation in annotations.items():
        assert isinstance(annotation, SignalAnnotation)
        p = float(target.reasons[symbol].removeprefix("signal p="))
        assert annotation.confidence == pytest.approx(max(p, 1 - p), abs=5e-5)
        assert 0.5 <= annotation.confidence <= 1.0


def test_annotate_explanation_top5(policy_market: MarketData) -> None:
    row = _row(ret_1=0.5, ret_5=-0.9, rsi_14=0.2, macd=-0.05, vol_20=0.3, atr_14=0.01)
    strategy = _rows_strategy({"AAA": row}, ContribModel(bias=5.0))
    ctx = _ctx(policy_market)

    annotation = strategy.annotate(ctx)["AAA"]

    assert annotation.explanation == (
        ("ret_5", -0.9),
        ("ret_1", 0.5),
        ("vol_20", 0.3),
        ("rsi_14", 0.2),
        ("macd", -0.05),
    )
    assert annotation.explanation == strategy.predictions(ctx, explain=True)["AAA"].explanation
    assert annotation.confidence == strategy.predictions(ctx)["AAA"].confidence


def test_annotate_only_candidates_with_features(policy_market: MarketData) -> None:
    """Un candidat sans ligne de features à `ctx.date` (warm-up) et le benchmark sont absents."""
    strategy = _policy({"AAA": 0.7, "BBB": 0.2, BENCHMARK: 0.9})
    other_day = _policy({"CCC": 0.8}, day=POLICY_DAYS[4])

    assert set(strategy.annotate(_ctx(policy_market))) == {"AAA", "BBB"}
    assert other_day.annotate(_ctx(policy_market)) == {}


def test_model_id_and_horizon(
    tmp_path: Path, long_market: MarketData, long_cache: FeatureCache, champion_text: str
) -> None:
    ctx = _production_ctx(long_market, LONG_DAYS[500])
    loaded = _production(long_market, long_cache, _registry(tmp_path / "a", champion_text))
    missing = _production(
        long_market, long_cache, _registry(tmp_path / "b", champion_text, champion=False)
    )
    assert isinstance(loaded, MlClassifier)
    assert isinstance(missing, MlClassifier)

    assert loaded.model_id == card_data()["model_id"]
    assert loaded.horizon_days == 5
    assert missing.model_id is None
    assert missing.annotate(ctx) == {}
    assert _policy({"AAA": 0.7}, h=7).horizon_days == 7
    assert _policy({"AAA": 0.7}).model_id is None  # modèle fourni sans carte (walk-forward)


def test_ml_classifier_is_signal_annotator(policy_market: MarketData) -> None:
    assert isinstance(_policy({"AAA": 0.7}), SignalAnnotator)


@pytest.mark.parametrize(
    "entry",
    [
        StrategyEntry(id="buy_hold", type="buy_hold"),
        StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
        StrategyEntry(id="sma_cross", type="sma_cross"),
        StrategyEntry(id="random_s1", type="random_trader", params={"seed": 1, "p_trade": 0.1}),
    ],
    ids=lambda entry: entry.type,
)
def test_baselines_are_not_signal_annotators(entry: StrategyEntry) -> None:
    assert not isinstance(build(entry), SignalAnnotator)
