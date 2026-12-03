"""Tests de `backtest/costs.py` (F04 — R9) : prix d'exécution, frais, réduction des achats."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tradinghelper.backtest import costs
from tradinghelper.backtest.costs import (
    cash_after_buy,
    cash_after_sell,
    execution_price,
    fees,
    fit_buys_to_cash,
)
from tradinghelper.config import BacktestConfig


def _config(**changes: Any) -> BacktestConfig:
    values: dict[str, Any] = {
        "initial_capital": 10000.0,
        "commission_fixed": 1.0,
        "commission_pct": 0.0,
        "slippage_bps": 5.0,
    }
    values.update(changes)
    return BacktestConfig(**values)


# --- Prix d'exécution -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "expected"),
    [("BUY", 100.05), ("SELL", 99.95)],
)
def test_execution_price_slippage(side: str, expected: float) -> None:
    assert execution_price(100.0, side, 5.0) == expected  # type: ignore[arg-type]


def test_execution_price_rounded_to_4_decimals() -> None:
    assert execution_price(123.4567, "BUY", 5.0) == round(123.4567 * 1.0005, 4)
    assert execution_price(123.4567, "SELL", 5.0) == round(123.4567 * 0.9995, 4)


def test_execution_price_without_slippage_is_open() -> None:
    assert execution_price(231.0, "BUY", 0.0) == 231.0
    assert execution_price(231.0, "SELL", 0.0) == 231.0


# --- Frais -------------------------------------------------------------------------------------


def test_fees_fixed_only() -> None:
    assert fees(10, 220.1, _config()) == 1.0


def test_fees_rounding() -> None:
    config = _config(commission_fixed=1.0, commission_pct=0.001)

    # 1 + 0,001 * 7 * 123,4567 = 1,8641969 → 1,86
    assert fees(7, 123.4567, config) == 1.86


def test_fees_zero_config() -> None:
    assert fees(10, 100.0, _config(commission_fixed=0.0)) == 0.0


def test_cash_after_buy_and_sell_rounded_to_cents() -> None:
    config = _config(commission_fixed=1.0)

    assert cash_after_buy(1000.0, 3, 33.3333, config) == round(1000.0 - 99.9999 - 1.0, 2)
    assert cash_after_sell(1000.0, 3, 33.3333, config) == round(1000.0 + 99.9999 - 1.0, 2)


# --- Réduction des achats (R9) -----------------------------------------------------------------


def test_fit_buys_all_fit_unchanged() -> None:
    buys = [("MSFT", 2, 50.0), ("AAPL", 3, 100.0)]

    assert fit_buys_to_cash(buys, 1000.0, _config()) == [("AAPL", 3), ("MSFT", 2)]


def test_fit_buys_prorata() -> None:
    # Coût demandé : AAPL 10 * 100 + 1 = 1001, MSFT 10 * 50 + 1 = 501 → 1502 > 1000.
    # alpha = (1000 - 2 * 1) / 1500 = 0,6653… → floor(6,65) = 6 chacun : 601 + 301 = 902.
    buys = [("AAPL", 10, 100.0), ("MSFT", 10, 50.0)]

    assert fit_buys_to_cash(buys, 1000.0, _config()) == [("AAPL", 6), ("MSFT", 6)]


def test_trim_alphabetical() -> None:
    """Après le prorata, -1 par ordre alphabétique, en boucle, jusqu'à `cash >= 0`."""
    config = _config(commission_fixed=0.0)

    assert costs._trim_alphabetically({"A": 2, "B": 2}, {"A": 10.0, "B": 10.0}, 35.0, config) == {
        "A": 1,
        "B": 2,
    }
    assert costs._trim_alphabetically({"B": 2, "A": 2}, {"A": 10.0, "B": 10.0}, 25.0, config) == {
        "A": 1,
        "B": 1,
    }


def test_fit_buys_zero_qty_dropped() -> None:
    # 1 action à 60 + 1 de frais chacune, 100 de cash : alpha = 98 / 120 → floor(0,81) = 0.
    buys = [("AAPL", 1, 60.0), ("MSFT", 1, 60.0)]

    assert fit_buys_to_cash(buys, 100.0, _config()) == []


def test_fit_buys_no_cash() -> None:
    assert fit_buys_to_cash([("AAPL", 5, 10.0)], 0.0, _config()) == []


def test_fit_buys_requested_qty_zero_ignored() -> None:
    assert fit_buys_to_cash([("AAPL", 0, 10.0), ("MSFT", 1, 10.0)], 100.0, _config()) == [
        ("MSFT", 1)
    ]


def test_fit_buys_never_exceeds_requested() -> None:
    buys = [("AAPL", 2, 10.0)]

    assert fit_buys_to_cash(buys, 1e9, _config()) == [("AAPL", 2)]


_orders = st.lists(
    st.tuples(
        st.sampled_from(["AAPL", "MSFT", "NVDA", "SPY", "BRK-B"]),
        st.integers(min_value=0, max_value=500),
        st.floats(min_value=0.01, max_value=5000.0).map(lambda p: round(p, 4)),
    ),
    max_size=5,
    unique_by=lambda order: order[0],
)


@settings(max_examples=300, deadline=None)
@given(
    buys=_orders,
    cash=st.floats(min_value=0.0, max_value=1e6).map(lambda c: round(c, 2)),
    fixed=st.sampled_from([0.0, 1.0, 4.95]),
    pct=st.sampled_from([0.0, 0.0005, 0.001, 0.01]),
)
def test_fit_buys_never_negative_cash(
    buys: list[tuple[str, int, float]], cash: float, fixed: float, pct: float
) -> None:
    config = _config(commission_fixed=fixed, commission_pct=pct)
    prices = {symbol: price for symbol, _, price in buys}
    requested = {symbol: qty for symbol, qty, _ in buys}

    fitted = fit_buys_to_cash(buys, cash, config)

    # Exécution séquentielle (ordre alphabétique, arrondi au centime à chaque achat).
    remaining = cash
    for symbol, qty in fitted:
        assert 0 < qty <= requested[symbol]
        remaining = cash_after_buy(remaining, qty, prices[symbol], config)
    assert remaining >= 0
    assert [symbol for symbol, _ in fitted] == sorted(symbol for symbol, _ in fitted)
