"""F04 R21 (P6) : budget de performance du moteur — 20 tickers + benchmark x 2 520 séances,
stratégie qui rééquilibre chaque séance, en moins de 2 s (1 s visé en local).

F05 R11 : chaque baseline du registre respecte le même budget sur la même fixture.

F06 R17 : `engine.run` de `ml_classifier` (modèle chargé, cache construit hors mesure) sur la même
fixture en moins de 5 s ; `fit` d'un segment (20 tickers x 5 ans, hyperparamètres par défaut) en
moins de 30 s.

Les budgets visent un run normal : sous couverture (`--cov`, qui instrumente chaque ligne), les
tests de budget sont sautés ; la CI les lance dans une étape dédiée, avec `--no-cov` (plan F05,
décision 8)."""

from __future__ import annotations

import sys
import time
from datetime import date

import numpy as np
import pytest

from market_fixtures import BENCHMARK, sessions, synthetic_market
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketDataView, PriceHistory
from tradinghelper.features.builder import FEATURE_COLUMNS, build_arrays
from tradinghelper.features.labels import DirectionArrays
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.models.family import FittedModel
from tradinghelper.strategies import build
from tradinghelper.strategies.base import DecisionContext, TargetWeights
from tradinghelper.strategies.ml_classifier import LabelFn, MlClassifier
from tradinghelper.strategies.registry import resolve_ml_entry

MAX_RUN_SECONDS = 2.0
SYMBOLS = tuple(f"S{i:02d}" for i in range(20))


class RandomRebalance:
    """Nouveaux poids aléatoires seedés à chaque séance (95 % investi) : un ordre par symbole
    presque chaque jour, pire cas pour l'exécution."""

    id = "random_rebalance"
    seed = 0

    def __init__(self) -> None:
        self._rng = np.random.default_rng(self.seed)

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        weights = self._rng.dirichlet(np.ones(len(SYMBOLS))) * 0.95
        return TargetWeights({s: float(w) for s, w in zip(SYMBOLS, weights, strict=True)})


def instrumented() -> bool:
    """Vrai si un traceur (`sys.settrace` : coverage `ctrace`, débogueur) ou l'outil de couverture
    de `sys.monitoring` (coverage `sysmon`) est actif : les durées ne sont pas représentatives."""
    if sys.gettrace() is not None:
        return True
    monitoring = getattr(sys, "monitoring", None)
    return monitoring is not None and monitoring.get_tool(monitoring.COVERAGE_ID) is not None


@pytest.fixture
def uninstrumented() -> None:
    if instrumented():
        pytest.skip("budget mesuré sans couverture : étape CI dédiée (--no-cov)")


def test_instrumented_detects_tracer() -> None:
    previous = sys.gettrace()

    def tracer(*args: object) -> None:
        return None

    sys.settrace(tracer)
    try:
        assert instrumented()
    finally:
        sys.settrace(previous)


def test_instrumented_detects_coverage_tool() -> None:
    monitoring = sys.monitoring
    if monitoring.get_tool(monitoring.COVERAGE_ID) is not None:
        assert instrumented()
        return
    monitoring.use_tool_id(monitoring.COVERAGE_ID, "test")
    try:
        assert instrumented()
    finally:
        monitoring.free_tool_id(monitoring.COVERAGE_ID)


DAYS = sessions(date(2016, 1, 4), 2520)
MARKET = synthetic_market(list(SYMBOLS), DAYS, seed=0)
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0,
    min_rebalance=0.0,
)  # fmt: skip


def _calendar() -> NyseCalendar:
    calendar = NyseCalendar()
    calendar.sessions(DAYS[0], DAYS[-1])  # calendrier construit hors mesure (cache de processus)
    return calendar


@pytest.mark.usefixtures("uninstrumented")
def test_run_21_symbols_2520_sessions_under_2s() -> None:
    days, market, config, calendar = DAYS, MARKET, CONFIG, _calendar()

    started = time.perf_counter()
    state = run(RandomRebalance(), market, days[0], days[-1], config, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(market.symbols) == 21
    assert BENCHMARK in market.symbols
    assert len(state.equity_curve) == 2520
    assert len(state.trades) > 5_000  # l'exécution est bien sollicitée
    assert elapsed < MAX_RUN_SECONDS, f"run : {elapsed:.2f} s (budget {MAX_RUN_SECONDS} s)"


BASELINES = {
    "buy_hold": StrategyEntry(id="buy_hold", type="buy_hold"),
    "buy_hold_spy": StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    "random_s42": StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42}),
    "sma_cross": StrategyEntry(id="sma_cross", type="sma_cross"),
}


@pytest.mark.usefixtures("uninstrumented")
@pytest.mark.parametrize("strategy_id", sorted(BASELINES))
def test_baseline_run_under_2s(strategy_id: str) -> None:
    strategy = build(BASELINES[strategy_id])
    calendar = _calendar()

    started = time.perf_counter()
    state = run(strategy, MARKET, DAYS[0], DAYS[-1], CONFIG, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(state.equity_curve) == 2520
    assert state.trades  # la baseline agit bien sur la fixture
    print(f"{strategy_id} : {elapsed:.3f} s")
    assert elapsed < MAX_RUN_SECONDS, f"{strategy_id} : {elapsed:.2f} s (budget {MAX_RUN_SECONDS})"


# --- F06 R17 : budgets de ml_classifier -----------------------------------------------------------

MAX_ML_RUN_SECONDS = 5.0
MAX_FIT_SECONDS = 30.0
#: Entrée `lgbm_dir5` : hyperparamètres par défaut (décision 4), seuils à 0,5 pour que la
#: stratégie traite (pire cas pour le moteur : décisions presque chaque séance).
ML_ENTRY = StrategyEntry(
    id="lgbm_dir5", type="ml_classifier",
    params={"family": "lgbm_dir5", "seed": 42, "buy_threshold": 0.5, "sell_threshold": 0.5},
)  # fmt: skip
#: Fenêtre d'un segment : les 5 dernières années de la fixture (1 260 séances).
SEGMENT_SINCE = DAYS[-1260]


@pytest.fixture(scope="module")
def ml_cache() -> FeatureCache:
    """Cache de features de la fixture, construit une fois hors mesure (ADR 0004)."""
    return FeatureCache.from_arrays(build_arrays(MARKET, DAYS[-1]), DAYS[-1])


def _walk_forward_strategy(cache: FeatureCache, label_fn: LabelFn | None = None) -> MlClassifier:
    setup = resolve_ml_entry(ML_ENTRY)
    return MlClassifier(id=ML_ENTRY.id, params=setup.params, cache=cache, family=setup.family,
                        hyperparams=setup.hyperparams, label_fn=label_fn)  # fmt: skip


def _learnable_labels(history: PriceHistory, until: date, cache: FeatureCache) -> DirectionArrays:
    """`y = 1[ret_5 > 0]` de la même ligne : label apprenable, l'early stopping s'arrête beaucoup
    plus tard que sur `dir_5` d'une marche aléatoire (cas lent du budget de `fit`)."""
    window = cache.rows_between(None, until)
    dates = cache.dates[window]
    values = (cache.matrix[window][:, FEATURE_COLUMNS.index("ret_5")] > 0).astype(np.float64)
    return DirectionArrays(dates, cache.symbols[window], values, dates.copy())


@pytest.fixture(scope="module")
def ml_model(ml_cache: FeatureCache) -> FittedModel:
    """Modèle entraîné hors mesure sur la première moitié de la fixture (le run porte sur toute
    la fixture : seule la durée compte ici)."""
    strategy = _walk_forward_strategy(ml_cache)
    until = DAYS[1259]
    strategy.fit(MARKET.view(until, DAYS[0]), until)
    assert strategy.model is not None
    return strategy.model


@pytest.mark.usefixtures("uninstrumented")
@pytest.mark.parametrize("labels", ["dir_5", "apprenable"])
def test_fit_segment_under_30s(ml_cache: FeatureCache, labels: str) -> None:
    strategy = _walk_forward_strategy(
        ml_cache, _learnable_labels if labels == "apprenable" else None
    )
    history = MARKET.view(DAYS[-1], SEGMENT_SINCE)

    started = time.perf_counter()
    strategy.fit(history, DAYS[-1])
    elapsed = time.perf_counter() - started

    assert strategy.model is not None
    assert len(MARKET.universe) == 20
    print(f"fit d'un segment ({labels}) : {elapsed:.3f} s, n_iter {strategy.model.n_iter}")
    assert elapsed < MAX_FIT_SECONDS, f"fit : {elapsed:.2f} s (budget {MAX_FIT_SECONDS} s)"


@pytest.mark.usefixtures("uninstrumented")
def test_ml_classifier_run_under_5s(ml_cache: FeatureCache, ml_model: FittedModel) -> None:
    setup = resolve_ml_entry(ML_ENTRY)
    strategy = MlClassifier(id=ML_ENTRY.id, params=setup.params, cache=ml_cache,
                            family=setup.family, hyperparams=setup.hyperparams, model=ml_model,
                            production=True)  # fmt: skip
    calendar = _calendar()

    started = time.perf_counter()
    state = run(strategy, MARKET, DAYS[0], DAYS[-1], CONFIG, calendar=calendar)
    elapsed = time.perf_counter() - started

    assert len(state.equity_curve) == 2520
    assert len(state.trades) > 1_000  # la stratégie traite réellement
    print(f"ml_classifier : {elapsed:.3f} s, {len(state.trades)} trades")
    assert elapsed < MAX_ML_RUN_SECONDS, (
        f"ml_classifier : {elapsed:.2f} s (budget {MAX_ML_RUN_SECONDS} s)"
    )
