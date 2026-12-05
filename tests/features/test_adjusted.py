"""F03 T6 (R2, R3) : barres en prix ajustés des dividendes, tronquées à `until`."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
from tradinghelper.data.market import MarketData
from tradinghelper.features.adjusted import AdjustedBars, adjusted_bars
from tradinghelper.schemas import Bar

DAYS = sessions(date(2026, 3, 2), 5)


def _dividend_market() -> MarketData:
    """AAA : dividende détaché entre les séances 2 et 3 (`adj_close / close` passe de 0,98 à 1)."""
    bars: list[Bar] = [
        (DAYS[0], 100.0, 102.0, 99.0, 101.0, 98.98, 1_000),
        (DAYS[1], 101.0, 103.0, 100.0, 102.0, 99.96, 2_000),
        (DAYS[2], 102.0, 104.0, 101.0, 103.0, 100.94, 0),
        (DAYS[3], 101.0, 102.5, 100.5, 102.0, 102.0, 4_000),
        (DAYS[4], 102.0, 103.0, 101.5, 102.5, 102.5, 5_000),
    ]
    return make_market({"AAA": bars, BENCHMARK: flat_bars(DAYS)})


def _assert_same(left: AdjustedBars, right: AdjustedBars) -> None:
    for name in ("dates", "open", "high", "low", "close", "volume"):
        np.testing.assert_array_equal(getattr(left, name), getattr(right, name), err_msg=name)


def test_factor_applied_to_ohlc() -> None:
    result = adjusted_bars(_dividend_market(), "AAA", DAYS[-1])

    factor = np.array([0.98, 0.98, 0.98, 1.0, 1.0])
    np.testing.assert_allclose(result.open, [100.0, 101.0, 102.0, 101.0, 102.0] * factor)
    np.testing.assert_allclose(result.high, [102.0, 103.0, 104.0, 102.5, 103.0] * factor)
    np.testing.assert_allclose(result.low, [99.0, 100.0, 101.0, 100.5, 101.5] * factor)


def test_close_is_adj_close_and_volume_as_stored() -> None:
    result = adjusted_bars(_dividend_market(), "AAA", DAYS[-1])

    np.testing.assert_array_equal(result.close, [98.98, 99.96, 100.94, 102.0, 102.5])
    np.testing.assert_array_equal(result.volume, [1_000.0, 2_000.0, 0.0, 4_000.0, 5_000.0])
    assert result.close.dtype == np.float64
    assert result.volume.dtype == np.float64


def test_truncated_at_until_inclusive() -> None:
    result = adjusted_bars(_dividend_market(), "AAA", DAYS[2])

    np.testing.assert_array_equal(result.dates, np.array(DAYS[:3], dtype="datetime64[D]"))
    for name in ("open", "high", "low", "close", "volume"):
        assert getattr(result, name).shape == (3,), name


def test_until_not_a_session() -> None:
    """`until` un samedi : barres de date `<= until`."""
    saturday = DAYS[4] + timedelta(days=(5 - DAYS[4].weekday()) % 7)
    assert saturday.weekday() == 5

    result = adjusted_bars(_dividend_market(), "AAA", saturday)

    assert result.dates.size == 5


def test_accepts_view_and_market_data() -> None:
    market = _dividend_market()

    full = adjusted_bars(market, "AAA", DAYS[3])

    _assert_same(adjusted_bars(market.view(DAYS[3]), "AAA", DAYS[3]), full)
    _assert_same(adjusted_bars(market.view(DAYS[-1]), "AAA", DAYS[3]), full)
    # `until` postérieur à la vue : la vue reste la borne (aucune barre future).
    _assert_same(adjusted_bars(market.view(DAYS[3]), "AAA", DAYS[-1]), full)


def test_unknown_symbol_raises_key_error() -> None:
    with pytest.raises(KeyError, match="ZZZ"):
        adjusted_bars(_dividend_market(), "ZZZ", DAYS[-1])


def test_empty_before_first_bar() -> None:
    result = adjusted_bars(_dividend_market(), "AAA", DAYS[0] - timedelta(days=1))

    assert result.dates.size == 0
    assert result.dates.dtype == np.dtype("datetime64[D]")
    for name in ("open", "high", "low", "close", "volume"):
        array = getattr(result, name)
        assert array.shape == (0,), name
        assert array.dtype == np.float64, name


def test_source_columns_not_modified() -> None:
    market = _dividend_market()
    before = market.column("AAA", "open").copy()

    adjusted_bars(market, "AAA", DAYS[-1])

    np.testing.assert_array_equal(market.column("AAA", "open"), before)
