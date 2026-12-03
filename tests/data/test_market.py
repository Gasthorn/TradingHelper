"""Tests de `data/market.py` (F04 — R1)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.data.market import Column, MarketData, MarketDataError, PriceHistory
from tradinghelper.schemas import ValidateViolation

DAYS = sessions(date(2026, 11, 2), 5)  # 2, 3, 4, 5, 6 novembre 2026


def _market() -> MarketData:
    aapl = bars_from_closes(
        DAYS,
        [100.0, 101.0, 102.0, 103.0, 104.0],
        opens=[99.5, 100.5, 101.5, 102.5, 103.5],
        adj_closes=[99.0, 100.0, 101.0, 102.0, 104.0],
    )
    msft = flat_bars(DAYS[:3], 400.0)  # s'arrête plus tôt
    spy = flat_bars(DAYS, 600.0)
    return make_market({"MSFT": msft, "AAPL": aapl, BENCHMARK: spy}, missing=["NVDA"])


def test_from_prices_columns_and_dates() -> None:
    market = _market()

    assert market.dates("AAPL").tolist() == DAYS
    assert market.dates("AAPL").dtype == np.dtype("datetime64[D]")
    expected: dict[Column, list[float]] = {
        "open": [99.5, 100.5, 101.5, 102.5, 103.5],
        "high": [100.0, 101.0, 102.0, 103.0, 104.0],
        "low": [99.5, 100.5, 101.5, 102.5, 103.5],
        "close": [100.0, 101.0, 102.0, 103.0, 104.0],
        "adj_close": [99.0, 100.0, 101.0, 102.0, 104.0],
        "volume": [1_000_000.0] * 5,
    }
    for name, values in expected.items():
        column = market.column("AAPL", name)
        assert column.dtype == np.float64
        assert column.tolist() == values


@pytest.mark.parametrize("name", ["open", "high", "low", "close", "adj_close", "volume"])
def test_columns_read_only(name: Column) -> None:
    market = _market()

    with pytest.raises(ValueError, match="read-only"):
        market.column("AAPL", name)[0] = 0.0
    with pytest.raises(ValueError, match="read-only"):
        market.dates("AAPL")[0] = np.datetime64("2000-01-03")


def test_source_sequences_are_copied() -> None:
    bars = flat_bars(DAYS)
    market = make_market({"AAPL": bars, BENCHMARK: flat_bars(DAYS)})
    bars[0] = (DAYS[0], 1.0, 1.0, 1.0, 1.0, 1.0, 1)

    assert market.column("AAPL", "close")[0] == 100.0


def test_symbols_universe_benchmark_sorted() -> None:
    market = _market()

    assert market.benchmark == BENCHMARK
    assert market.universe == ("AAPL", "MSFT")  # univers chargé, trié, sans le benchmark
    assert market.symbols == ("AAPL", "MSFT", "SPY")
    assert market.missing == ("NVDA",)


def test_extra_symbols_are_loaded_but_not_universe() -> None:
    market = make_market(
        {"AAPL": flat_bars(DAYS), "OLD": flat_bars(DAYS), BENCHMARK: flat_bars(DAYS)},
        universe=["AAPL"],
    )

    assert market.universe == ("AAPL",)
    assert market.symbols == ("AAPL", "OLD", "SPY")
    assert "OLD" not in market.tradable


def test_tradable_is_universe_and_benchmark() -> None:
    market = _market()

    # Un symbole de l'univers sans fichier reste négociable : le moteur l'ignore faute de cours.
    assert market.tradable == frozenset({"AAPL", "MSFT", "NVDA", "SPY"})


def test_last_date_is_max() -> None:
    assert _market().last_date == DAYS[-1]


def test_last_date_none_without_bars() -> None:
    market = make_market({"AAPL": [], BENCHMARK: []})

    assert market.last_date is None
    assert market.dates("AAPL").size == 0


def test_bar_by_date_and_index() -> None:
    market = _market()

    assert market.bar("AAPL", DAYS[1]) == (DAYS[1], 100.5, 101.0, 100.5, 101.0, 100.0, 1_000_000)
    assert market.bar("MSFT", DAYS[4]) is None  # pas de barre ce jour
    assert market.bar("AAPL", date(2026, 11, 7)) is None  # samedi
    assert market.bar_at("AAPL", 4) == market.bar("AAPL", DAYS[4])
    assert market.bar_at("AAPL", -1) == market.bar("AAPL", DAYS[4])
    with pytest.raises(IndexError):
        market.bar_at("MSFT", 3)


def test_bar_volume_is_int() -> None:
    bar = _market().bar_at("AAPL", 0)

    assert isinstance(bar[6], int)
    assert isinstance(bar[0], date)


def test_unknown_symbol_raises() -> None:
    market = _market()

    for call in (
        lambda: market.dates("NVDA"),
        lambda: market.column("TSLA", "close"),
        lambda: market.bar("TSLA", DAYS[0]),
        lambda: market.bar_at("TSLA", 0),
    ):
        with pytest.raises(KeyError, match="symbole"):
            call()


def test_benchmark_required() -> None:
    with pytest.raises(ValueError, match="benchmark"):
        MarketData.from_prices({"AAPL": flat_bars(DAYS)}, benchmark="SPY", universe=["AAPL"])


def test_universe_symbol_must_be_loaded_or_missing() -> None:
    with pytest.raises(ValueError, match="MSFT"):
        MarketData.from_prices(
            {"AAPL": flat_bars(DAYS), "SPY": flat_bars(DAYS)},
            benchmark="SPY",
            universe=["AAPL", "MSFT"],
        )


def test_dates_must_be_strictly_increasing() -> None:
    bars = flat_bars(DAYS)
    with pytest.raises(ValueError, match="croissantes"):
        make_market({"AAPL": [bars[1], bars[0]], BENCHMARK: flat_bars(DAYS)})


def test_market_data_is_price_history() -> None:
    history: PriceHistory = _market()

    assert history.last_date == DAYS[-1]


def test_market_data_error_lists_problems() -> None:
    problems = (
        ValidateViolation(symbol="AAPL", date=DAYS[0], rule="ohlc_inconsistent", detail="x"),
        ValidateViolation(symbol="MSFT", date=None, rule="unreadable", detail="JSON invalide"),
    )

    error = MarketDataError(problems)

    assert error.problems == problems
    message = str(error)
    for fragment in ("AAPL", "ohlc_inconsistent", "MSFT", "unreadable"):
        assert fragment in message


def test_market_data_is_frozen() -> None:
    market = _market()

    with pytest.raises(AttributeError):
        market.benchmark = "QQQ"  # type: ignore[misc]
