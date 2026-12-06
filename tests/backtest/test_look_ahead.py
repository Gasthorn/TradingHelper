"""F04 T20 : garde-fous anti-look-ahead (P1, R3, R4) et harnais réutilisable par F05/F06."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pytest

from market_fixtures import sessions, synthetic_market
from support.look_ahead import (
    FitSpyStrategy,
    HonestStrategy,
    LeakyStrategy,
    SpyStrategy,
    assert_no_look_ahead,
    assert_no_look_ahead_with_data,
)
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig
from tradinghelper.data.market import LookAheadError, MarketData, MarketDataView
from tradinghelper.features.builder import FEATURE_COLUMNS, build_arrays
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.strategies.base import DecisionContext, TargetWeights

DAYS = sessions(date(2025, 1, 2), 60)
SYMBOLS = ("AAA", "BBB", "CCC")
MARKET = synthetic_market(list(SYMBOLS), DAYS, seed=21)
SAMPLE = DAYS[10:50:3]
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)


@pytest.mark.parametrize("mode", ["by_date", "by_index"])
def test_spy_strategy_raises(mode: str) -> None:
    """Toute lecture d'une barre postérieure à `ctx.date` via `ctx` lève `LookAheadError`."""
    with pytest.raises(LookAheadError):
        run(SpyStrategy(mode), MARKET, DAYS[0], DAYS[-1], CONFIG)


def test_spy_strategy_allowed_reads_pass() -> None:
    """Le même espion limité aux barres `<= t` ne lève rien (contrôle du test précédent)."""
    state = run(SpyStrategy("allowed"), MARKET, DAYS[0], DAYS[-1], CONFIG)

    assert state.as_of == DAYS[-1]


def test_fit_spy_never_sees_beyond_until() -> None:
    spies: list[FitSpyStrategy] = []

    def factory() -> FitSpyStrategy:
        spies.append(FitSpyStrategy())
        return spies[-1]

    assert_no_look_ahead(factory, MARKET, SAMPLE)

    seen = [until for spy in spies for until in spy.fitted]
    assert sorted(set(seen)) == SAMPLE
    for spy in spies:
        assert all(last is not None and last <= until for until, last in spy.last_dates)
        assert spy.blocked == len(spy.fitted)  # lecture au-delà de `until` refusée à chaque fois


def test_harness_passes_on_honest_strategy() -> None:
    calls: list[HonestStrategy] = []

    def factory() -> HonestStrategy:
        calls.append(HonestStrategy(SYMBOLS))
        return calls[-1]

    assert_no_look_ahead(factory, MARKET, SAMPLE)

    decisions = [d for strategy in calls for d in strategy.decisions]
    assert any(d is not None and d.weights for d in decisions)  # le test exerce des poids


def test_harness_fails_on_leaky_strategy() -> None:
    """Une fuite par `ndarray.base` (tableau complet derrière la tranche) échappe à la vue, pas à
    la comparaison avec une copie physiquement tronquée."""
    with pytest.raises(AssertionError, match="look-ahead"):
        assert_no_look_ahead(lambda: LeakyStrategy(SYMBOLS), MARKET, SAMPLE)


def test_harness_rejects_dates_outside_data() -> None:
    with pytest.raises(ValueError, match="dates"):
        assert_no_look_ahead(lambda: HonestStrategy(SYMBOLS), MARKET, [])
    with pytest.raises(ValueError, match="dates"):
        assert_no_look_ahead(
            lambda: HonestStrategy(SYMBOLS), MARKET, [DAYS[-1] + timedelta(days=1)]
        )


# --- F05 T7 : harnais avec un portefeuille détenu ----------------------------------------------


@dataclass
class HeldMomentumStrategy:
    """Honnête, mais dépend des positions : conserve les symboles détenus encore en hausse."""

    id: str = "held_momentum"
    seed: int | None = None
    seen: list[dict[str, int]] = field(default_factory=list)

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        self.seen.append(dict(ctx.positions))
        keep = []
        for symbol, qty in sorted(ctx.positions.items()):
            closes = ctx.data.column(symbol, "close")
            if qty > 0 and closes.size >= 6 and closes[-1] > closes[-6]:
                keep.append(symbol)
        return TargetWeights({s: 0.9 / len(keep) for s in keep}) if keep else TargetWeights({})


def test_harness_accepts_positions() -> None:
    calls: list[HeldMomentumStrategy] = []
    positions = {SYMBOLS[0]: 10, SYMBOLS[1]: 5}

    def factory() -> HeldMomentumStrategy:
        calls.append(HeldMomentumStrategy())
        return calls[-1]

    assert_no_look_ahead(factory, MARKET, SAMPLE, positions=positions)

    assert calls
    assert all(c.seen == [positions] for c in calls)


def test_harness_default_positions_empty() -> None:
    calls: list[HeldMomentumStrategy] = []

    def factory() -> HeldMomentumStrategy:
        calls.append(HeldMomentumStrategy())
        return calls[-1]

    assert_no_look_ahead(factory, MARKET, SAMPLE)

    assert all(c.seen == [{}] for c in calls)


def test_harness_with_positions_still_fails_on_leaky_strategy() -> None:
    with pytest.raises(AssertionError, match="look-ahead"):
        assert_no_look_ahead(
            lambda: LeakyStrategy(SYMBOLS), MARKET, SAMPLE, positions={SYMBOLS[0]: 10}
        )


# --- F06 T19 : harnais avec données (cache de features, ADR 0004) --------------------------------

CACHE_DAYS = sessions(date(2020, 1, 2), 300)
CACHE_MARKET = synthetic_market(list(SYMBOLS), CACHE_DAYS, seed=22)
CACHE_SAMPLE = [CACHE_DAYS[i] for i in (251, 260, 280, 298, 299)]


@dataclass
class CacheStrategy:
    """Achète les symboles dont `ret_1` est positif dans la ligne du cache lue : à `ctx.date`
    (honnête) ou à la séance suivante du cache (fautive, `leaky=True`)."""

    cache: FeatureCache
    leaky: bool = False
    id: str = "cache"
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        day = ctx.date
        if self.leaky:
            later = self.cache.dates[self.cache.dates > np.datetime64(day, "D")]
            if later.size:
                day = later[0].item()
        symbols, matrix = self.cache.rows_on(day)
        column = FEATURE_COLUMNS.index("ret_1")
        winners = [s for s, row in zip(symbols.tolist(), matrix, strict=True) if row[column] > 0]
        return TargetWeights({s: 0.9 / len(winners) for s in winners}) if winners else None


def _cache_of(data: MarketData) -> FeatureCache:
    last = data.last_date
    assert last is not None
    return FeatureCache.from_arrays(build_arrays(data, last), last)


def test_with_data_honest_passes() -> None:
    assert_no_look_ahead_with_data(
        lambda data: CacheStrategy(_cache_of(data)), CACHE_MARKET, CACHE_SAMPLE
    )


def test_with_data_detects_leaky_cache() -> None:
    """Lire la ligne `t+1` du cache : présente avec les données complètes, absente du cache des
    données tronquées à `t` → décisions différentes."""
    with pytest.raises(AssertionError, match="look-ahead détecté"):
        assert_no_look_ahead_with_data(
            lambda data: CacheStrategy(_cache_of(data), leaky=True), CACHE_MARKET, CACHE_SAMPLE
        )


def test_with_data_factory_receives_full_then_truncated() -> None:
    seen: list[date | None] = []

    def factory(data: MarketData) -> HonestStrategy:
        seen.append(data.last_date)
        return HonestStrategy(SYMBOLS)

    assert_no_look_ahead_with_data(factory, MARKET, SAMPLE[:2])

    assert seen == [DAYS[-1], SAMPLE[0], DAYS[-1], SAMPLE[1]]


def test_without_data_delegates() -> None:
    """`assert_no_look_ahead` garde son comportement (fuite par `ndarray.base` détectée)."""
    with pytest.raises(AssertionError, match="look-ahead détecté"):
        assert_no_look_ahead(lambda: LeakyStrategy(SYMBOLS), MARKET, SAMPLE)
