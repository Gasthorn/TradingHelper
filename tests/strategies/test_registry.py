"""Registre des baselines et validation des paramètres (F05 R1, R2)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from market_fixtures import flat_bars, make_market, sessions
from tradinghelper import strategies
from tradinghelper.config import StrategyEntry, load_config
from tradinghelper.strategies import REGISTRY, StrategyConfigError, build
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.buy_hold import BuyHold, BuyHoldBenchmark
from tradinghelper.strategies.random_trader import RandomTrader
from tradinghelper.strategies.registry import BASELINE_TYPES
from tradinghelper.strategies.sma_cross import SmaCross

ENTRIES: dict[str, StrategyEntry] = {
    "buy_hold": StrategyEntry(id="buy_hold", type="buy_hold"),
    "buy_hold_spy": StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    "random_trader": StrategyEntry(
        id="random_s42", type="random_trader", params={"seed": 42, "p_trade": 0.2}
    ),
    "sma_cross": StrategyEntry(id="sma_cross", type="sma_cross"),
}

EXPECTED_CLASSES: dict[str, type] = {
    "buy_hold": BuyHold,
    "buy_hold_spy": BuyHoldBenchmark,
    "random_trader": RandomTrader,
    "sma_cross": SmaCross,
}


def test_registry_has_baseline_and_ml_types() -> None:
    """Quatre baselines (F05) et `ml_classifier` (F06 R11)."""
    assert set(REGISTRY) == {
        "buy_hold",
        "buy_hold_spy",
        "ml_classifier",
        "random_trader",
        "sma_cross",
    }
    assert {"buy_hold", "buy_hold_spy", "random_trader", "sma_cross"} == BASELINE_TYPES
    assert frozenset(REGISTRY) - BASELINE_TYPES == {"ml_classifier"}


def test_registry_is_read_only() -> None:
    with pytest.raises(TypeError):
        REGISTRY["other"] = REGISTRY["buy_hold"]  # type: ignore[index]


def test_package_reexports() -> None:
    assert strategies.REGISTRY is REGISTRY
    assert strategies.build is build
    assert strategies.StrategyConfigError is StrategyConfigError


@pytest.mark.parametrize("kind", sorted(ENTRIES))
def test_build_returns_configured_id(kind: str) -> None:
    built = build(ENTRIES[kind])
    assert built.id == ENTRIES[kind].id
    assert type(built) is EXPECTED_CLASSES[kind]


def test_random_trader_params_copied() -> None:
    built = build(ENTRIES["random_trader"])
    assert isinstance(built, RandomTrader)
    assert built.p_trade == 0.2


def test_random_trader_default_p_trade() -> None:
    built = build(StrategyEntry(id="random_s3", type="random_trader", params={"seed": 3}))
    assert isinstance(built, RandomTrader)
    assert built.p_trade == 0.1


def test_unknown_type_raises() -> None:
    with pytest.raises(StrategyConfigError, match="my_ml") as excinfo:
        build(StrategyEntry(id="my_ml", type="lightgbm"))
    assert "lightgbm" in str(excinfo.value)


def test_strategy_config_error_is_value_error() -> None:
    assert issubclass(StrategyConfigError, ValueError)


INVALID: dict[str, tuple[StrategyEntry, str]] = {
    "unexpected_param": (
        StrategyEntry(id="buy_hold", type="buy_hold", params={"window": 3}),
        "params.window",
    ),
    "seed_missing": (
        StrategyEntry(id="random_s42", type="random_trader", params={}),
        "params.seed",
    ),
    "seed_negative": (
        StrategyEntry(id="random_s-1", type="random_trader", params={"seed": -1}),
        "params.seed",
    ),
    "seed_bool": (
        StrategyEntry(id="random_sTrue", type="random_trader", params={"seed": True}),
        "params.seed",
    ),
    "seed_str": (
        StrategyEntry(id="random_s42", type="random_trader", params={"seed": "42"}),
        "params.seed",
    ),
    "p_trade_zero": (
        StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42, "p_trade": 0}),
        "params.p_trade",
    ),
    "p_trade_gt_1": (
        StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42, "p_trade": 1.5}),
        "params.p_trade",
    ),
    "id_mismatch": (
        StrategyEntry(id="random_s7", type="random_trader", params={"seed": 42}),
        "id",
    ),
}


@pytest.mark.parametrize("case", sorted(INVALID))
def test_invalid_params_raise(case: str) -> None:
    entry, field = INVALID[case]
    with pytest.raises(StrategyConfigError) as excinfo:
        build(entry)
    message = str(excinfo.value)
    assert message.startswith(f"{entry.id} : ")
    assert field in message


def test_id_mismatch_message_names_expected_id() -> None:
    entry, _ = INVALID["id_mismatch"]
    with pytest.raises(StrategyConfigError, match="random_s42"):
        build(entry)


def test_p_trade_one_accepted() -> None:
    entry = StrategyEntry(id="random_s0", type="random_trader", params={"seed": 0, "p_trade": 1})
    built = build(entry)
    assert isinstance(built, RandomTrader)
    assert built.p_trade == 1.0
    assert built.seed == 0


def test_seed_copied_to_strategy() -> None:
    assert build(StrategyEntry(id="random_s7", type="random_trader", params={"seed": 7})).seed == 7
    for kind in ("buy_hold", "buy_hold_spy", "sma_cross"):
        assert build(ENTRIES[kind]).seed is None


@pytest.mark.parametrize("kind", sorted(ENTRIES))
def test_baselines_satisfy_strategy_protocol(kind: str) -> None:
    built: Any = build(ENTRIES[kind])
    assert isinstance(built, Strategy)


@pytest.mark.parametrize("kind", sorted(ENTRIES))
def test_fit_is_noop(kind: str) -> None:
    days = sessions(date(2024, 1, 2), 3)
    market = make_market({"AAPL": flat_bars(days), "SPY": flat_bars(days)}, universe=["AAPL"])
    built = build(ENTRIES[kind])
    before = repr(built)
    assert built.fit(market.view(days[-1]), days[-1]) is None
    assert repr(built) == before
    assert built == build(ENTRIES[kind])


REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


def test_default_config_has_four_active_baselines() -> None:
    """Quatre baselines actives (F05 R3), puis la famille ML `lgbm_dir5` (F06, décision 7)."""
    entries = load_config(REPO_CONFIG).strategies.strategies
    assert [(e.id, e.type, e.active, e.params) for e in entries] == [
        ("buy_hold", "buy_hold", True, {}),
        ("buy_hold_spy", "buy_hold_spy", True, {}),
        ("random_s42", "random_trader", True, {"seed": 42}),
        ("sma_cross", "sma_cross", True, {}),
        ("lgbm_dir5", "ml_classifier", True, {"family": "lgbm_dir5", "seed": 42}),
    ]


def test_default_config_entries_build() -> None:
    """Les baselines se construisent sans données ; `ml_classifier` en exige (F06, testé dans
    `test_ml_classifier.py`)."""
    for entry in load_config(REPO_CONFIG).strategies.strategies:
        if entry.type not in BASELINE_TYPES:
            continue
        built = build(entry)
        assert built.id == entry.id
        assert isinstance(built, Strategy)
    random_s42 = build(load_config(REPO_CONFIG).strategies.strategies[2])
    assert isinstance(random_s42, RandomTrader)
    assert (random_s42.seed, random_s42.p_trade) == (42, 0.1)
