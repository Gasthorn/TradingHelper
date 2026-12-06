"""F06 R2 : variantes numpy `build_arrays` et `direction_arrays` (ADR 0004).

`build` et `direction` deviennent des enveloppes pandas : les tableaux doivent donner exactement
les mêmes dates, symboles et valeurs (les tests F03 servent de garde-fou au refactoring).
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from market_fixtures import BENCHMARK, make_market, sessions, synthetic_market
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import (
    FEATURE_COLUMNS,
    FeatureArrays,
    build,
    build_arrays,
)
from tradinghelper.features.labels import DirectionArrays, direction, direction_arrays
from tradinghelper.schemas import Bar

DAYS = sessions(date(2015, 1, 5), 300)
UNIVERSE = ("AAA", "BBB", "CCC")
MATRIX_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "features" / "matrix_reference.json"
)


def _dividend_market() -> MarketData:
    """Barres brutes de la fixture F03 (symbole `AAA` avec dividende et volume nul)."""
    reference: dict[str, Any] = json.loads(MATRIX_FIXTURE.read_text(encoding="utf-8"))
    prices = {}
    for symbol, raw in (("AAA", reference["symbol"]), (BENCHMARK, reference["benchmark"])):
        days = sessions(date(2010, 1, 4), len(raw["close"]))
        columns = [raw[name] for name in ("open", "high", "low", "close", "adj_close")]
        prices[symbol] = [
            (day, *(column[i] for column in columns), int(raw["volume"][i]))
            for i, day in enumerate(days)
        ]
    return make_market(prices)


def _bars_of(market: MarketData, symbol: str) -> list[Bar]:
    return [market.bar_at(symbol, i) for i in range(market.dates(symbol).size)]


def _late_market() -> MarketData:
    """`CCC` sans barre sur ses 40 premières séances ni sur la dernière (symbole en retard)."""
    full = synthetic_market(UNIVERSE, DAYS, seed=21)
    prices = {symbol: _bars_of(full, symbol) for symbol in full.symbols}
    prices["CCC"] = prices["CCC"][40:-1]
    return make_market(prices, universe=UNIVERSE)


CASES = {
    "synthetique": (lambda: synthetic_market(UNIVERSE, DAYS, seed=11), DAYS[-1]),
    "dividende": (_dividend_market, None),
    "symbole_en_retard": (_late_market, DAYS[-1]),
    "until_intermediaire": (lambda: synthetic_market(UNIVERSE, DAYS, seed=12), DAYS[280]),
    "vide_historique_court": (lambda: synthetic_market(UNIVERSE, DAYS[:100], seed=14), DAYS[99]),
    "vide_until_avant_donnees": (
        lambda: synthetic_market(UNIVERSE, DAYS, seed=14),
        DAYS[0] - timedelta(days=1),
    ),
}


def _case(name: str) -> tuple[MarketData, date]:
    factory, until = CASES[name]
    market = factory()
    if until is None:
        assert market.last_date is not None
        until = market.last_date
    return market, until


def _index_dates(index: pd.MultiIndex) -> list[date]:
    return list(index.get_level_values("date"))


def _index_symbols(index: pd.MultiIndex) -> list[str]:
    return list(index.get_level_values("symbol"))


def _as_dates(values: np.ndarray) -> list[date]:
    return [day.item() for day in values]


@pytest.mark.parametrize("name", list(CASES))
def test_build_arrays_matches_build(name: str) -> None:
    market, until = _case(name)

    arrays = build_arrays(market, until)
    frame = build(market, until)

    assert isinstance(arrays, FeatureArrays)
    assert arrays.dates.dtype == np.dtype("datetime64[D]")
    assert arrays.symbols.dtype.kind == "U"
    assert arrays.matrix.dtype == np.float64
    assert arrays.matrix.shape == (len(frame), len(FEATURE_COLUMNS))
    assert _as_dates(arrays.dates) == _index_dates(frame.index)
    assert arrays.symbols.tolist() == _index_symbols(frame.index)
    np.testing.assert_array_equal(arrays.matrix, frame.to_numpy())
    assert np.isfinite(arrays.matrix).all()
    if name.startswith("vide"):
        assert arrays.dates.size == 0
    else:
        assert arrays.dates.size > 0


def test_build_arrays_sorted_by_date_then_symbol() -> None:
    market, until = _case("symbole_en_retard")

    arrays = build_arrays(market, until)

    keys = list(zip(_as_dates(arrays.dates), arrays.symbols.tolist(), strict=True))
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize(("h", "threshold"), [(5, 0.0), (1, 0.0), (3, 0.01)])
def test_direction_arrays_matches_direction(name: str, h: int, threshold: float) -> None:
    market, until = _case(name)

    arrays = direction_arrays(market, until, h=h, threshold=threshold)
    series = direction(market, until, h=h, threshold=threshold)

    assert isinstance(arrays, DirectionArrays)
    assert arrays.dates.dtype == np.dtype("datetime64[D]")
    assert arrays.symbols.dtype.kind == "U"
    assert arrays.values.dtype == np.float64
    assert _as_dates(arrays.dates) == _index_dates(series.index)
    assert arrays.symbols.tolist() == _index_symbols(series.index)
    np.testing.assert_array_equal(arrays.values, series.to_numpy())


@pytest.mark.parametrize(("h", "threshold"), [(0, 0.0), (5, float("nan")), (5, float("inf"))])
def test_direction_arrays_rejects_invalid_parameters(h: int, threshold: float) -> None:
    market, until = _case("synthetique")

    with pytest.raises(ValueError, match=r"h invalide|threshold"):
        direction_arrays(market, until, h=h, threshold=threshold)


@pytest.mark.parametrize("name", ["synthetique", "symbole_en_retard", "until_intermediaire"])
@pytest.mark.parametrize("h", [1, 5])
def test_horizon_end(name: str, h: int) -> None:
    """`horizon_end` = date de la ligne `t+1+h` du symbole ; `NaT` exactement là où le label est
    `NaN` (ligne absente ou postérieure à `until`, même si les données vont au-delà)."""
    market, until = _case(name)

    arrays = direction_arrays(market, until, h=h)

    assert arrays.horizon_end.dtype == np.dtype("datetime64[D]")
    np.testing.assert_array_equal(np.isnat(arrays.horizon_end), np.isnan(arrays.values))
    for symbol in UNIVERSE:
        mask = arrays.symbols == symbol
        days = arrays.dates[mask]
        ends = arrays.horizon_end[mask]
        assert days.size > h + 1
        np.testing.assert_array_equal(ends[: -(h + 1)], days[1 + h :])
        assert np.isnat(ends[-(h + 1) :]).all()
        assert (days <= np.datetime64(until)).all()
        defined = ~np.isnat(ends)
        assert (ends[defined] <= np.datetime64(until)).all()
        assert (ends[defined] > days[defined]).all()
