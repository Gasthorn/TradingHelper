"""F06 R2 : cache de features lu par date (`models.dataset`, ADR 0004)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from market_fixtures import make_market, sessions, synthetic_market
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import FEATURE_COLUMNS, FeatureArrays, build_arrays
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.schemas import Bar

DAYS = sessions(date(2015, 1, 5), 420)
UNIVERSE = ("AAA", "BBB", "CCC")
WARM_UP = 251  # première séance de features complètes : index 251 (`drawdown_252`)


def _bars_of(market: MarketData, symbol: str) -> list[Bar]:
    return [market.bar_at(symbol, i) for i in range(market.dates(symbol).size)]


@pytest.fixture(scope="module")
def market() -> MarketData:
    """`CCC` n'a pas de barre sur la séance `DAYS[300]` (trou dans l'univers)."""
    full = synthetic_market(UNIVERSE, DAYS, seed=31)
    prices = {symbol: _bars_of(full, symbol) for symbol in full.symbols}
    prices["CCC"] = [bar for bar in prices["CCC"] if bar[0] != DAYS[300]]
    return make_market(prices, universe=UNIVERSE)


@pytest.fixture(scope="module")
def arrays(market: MarketData) -> FeatureArrays:
    return build_arrays(market, DAYS[-1])


@pytest.fixture(scope="module")
def cache(arrays: FeatureArrays) -> FeatureCache:
    return FeatureCache.from_arrays(arrays, DAYS[-1])


def test_from_arrays_keeps_arrays(cache: FeatureCache, arrays: FeatureArrays) -> None:
    assert cache.until == DAYS[-1]
    np.testing.assert_array_equal(cache.dates, arrays.dates)
    np.testing.assert_array_equal(cache.symbols, arrays.symbols)
    np.testing.assert_array_equal(cache.matrix, arrays.matrix)


@pytest.mark.parametrize("index", [WARM_UP, 300, 350, 419])
def test_rows_on_returns_day_rows(cache: FeatureCache, arrays: FeatureArrays, index: int) -> None:
    day = DAYS[index]

    symbols, matrix = cache.rows_on(day)

    mask = arrays.dates == np.datetime64(day)
    assert symbols.tolist() == sorted(symbols.tolist())
    assert symbols.tolist() == arrays.symbols[mask].tolist()
    assert matrix.shape == (int(mask.sum()), len(FEATURE_COLUMNS))
    np.testing.assert_array_equal(matrix, arrays.matrix[mask])
    expected = ["AAA", "BBB"] if index == 300 else list(UNIVERSE)
    assert symbols.tolist() == expected


@pytest.mark.parametrize(
    "day",
    [DAYS[0], DAYS[WARM_UP - 1], DAYS[-1] + timedelta(days=1), date(2015, 1, 10)],
    ids=["debut_warm_up", "fin_warm_up", "apres_until", "samedi"],
)
def test_rows_on_unknown_day_empty(cache: FeatureCache, day: date) -> None:
    symbols, matrix = cache.rows_on(day)

    assert symbols.shape == (0,)
    assert matrix.shape == (0, len(FEATURE_COLUMNS))


def _dates_of(cache: FeatureCache, rows: slice) -> list[date]:
    return [day.item() for day in cache.dates[rows]]


def test_rows_between_bounds(cache: FeatureCache) -> None:
    since, until = DAYS[300], DAYS[310]

    rows = cache.rows_between(since, until)

    days = _dates_of(cache, rows)
    assert days[0] == since  # inclus
    assert days[-1] == until  # inclus
    assert set(days) == set(DAYS[300:311])
    assert len(days) == 11 * 3 - 1  # `CCC` absent à `DAYS[300]`
    np.testing.assert_array_equal(cache.matrix[rows], cache.matrix[rows.start : rows.stop])


def test_rows_between_since_none_from_first_row(cache: FeatureCache) -> None:
    rows = cache.rows_between(None, DAYS[260])

    assert rows.start == 0
    assert _dates_of(cache, rows)[0] == DAYS[WARM_UP]
    assert _dates_of(cache, rows)[-1] == DAYS[260]


def test_rows_between_bounds_between_sessions(cache: FeatureCache) -> None:
    """Bornes hors séance (week-end) : `since` arrondi à la séance suivante, `until` à la
    précédente ; fenêtre vide si `until < since` ou avant les données."""
    saturday = DAYS[300] + timedelta(days=(5 - DAYS[300].weekday()) % 7)
    assert saturday.weekday() == 5

    rows = cache.rows_between(saturday, saturday + timedelta(days=1))

    assert rows.stop - rows.start == 0
    assert _dates_of(cache, cache.rows_between(saturday, DAYS[-1]))[0] > saturday
    assert (
        cache.rows_between(DAYS[310], DAYS[300]).stop
        <= cache.rows_between(DAYS[310], DAYS[300]).start
    )
    empty = cache.rows_between(None, DAYS[10])
    assert empty.stop - empty.start == 0


@pytest.mark.parametrize("index", [WARM_UP, 260, 300, 330])
def test_cache_row_equals_build_until_t(
    cache: FeatureCache, market: MarketData, index: int
) -> None:
    """Une ligne `t` du cache (construit jusqu'à la dernière séance) vaut celle de
    `build_arrays(market, until=t)` : aucune dépendance à `T >= t` (F03 R3)."""
    day = DAYS[index]

    symbols, matrix = cache.rows_on(day)
    at_t = build_arrays(market, day)

    mask = at_t.dates == np.datetime64(day)
    assert symbols.tolist() == at_t.symbols[mask].tolist()
    np.testing.assert_array_equal(matrix, at_t.matrix[mask])


def test_window_keeps_warm_up(cache: FeatureCache, market: MarketData) -> None:
    """La fenêtre `[since, until]` du cache commence à `since`, alors qu'un calcul sur la vue
    bornée à `since` perdrait ses 251 premières séances (warm-up recalculé)."""
    since, until = DAYS[WARM_UP + 10], DAYS[-1]

    rows = cache.rows_between(since, until)
    on_view = build_arrays(market.view(until, since), until)

    assert _dates_of(cache, rows)[0] == since
    assert on_view.dates.size == 0  # 158 séances < 252 : rien sans le cache


def test_rows_on_is_constant_time(cache: FeatureCache) -> None:
    """Pas de parcours ni de masque : un index de début par date, et `rows_on` renvoie des vues
    (tranches contiguës) du cache."""
    day = DAYS[350]

    symbols, matrix = cache.rows_on(day)

    assert np.shares_memory(matrix, cache.matrix)
    assert np.shares_memory(symbols, cache.symbols)
    assert len(cache.day_slices) == np.unique(cache.dates).size
    rows = cache.day_slices[day]
    assert (rows.start, rows.stop) == (
        int(np.searchsorted(cache.dates, np.datetime64(day), "left")),
        int(np.searchsorted(cache.dates, np.datetime64(day), "right")),
    )


def test_empty_cache() -> None:
    market = synthetic_market(UNIVERSE, DAYS[:100], seed=2)
    cache = FeatureCache.from_arrays(build_arrays(market, DAYS[99]), DAYS[99])

    symbols, matrix = cache.rows_on(DAYS[50])
    rows = cache.rows_between(None, DAYS[99])

    assert symbols.size == 0
    assert matrix.shape == (0, len(FEATURE_COLUMNS))
    assert rows.stop - rows.start == 0


@pytest.mark.parametrize("defect", ["non_trie", "tailles", "colonnes", "apres_until"])
def test_from_arrays_rejects_inconsistent_arrays(arrays: FeatureArrays, defect: str) -> None:
    dates, symbols, matrix, until = arrays.dates, arrays.symbols, arrays.matrix, DAYS[-1]
    if defect == "non_trie":
        dates = dates[::-1]
    elif defect == "tailles":
        symbols = symbols[:-1]
    elif defect == "colonnes":
        matrix = matrix[:, :-1]
    else:
        until = DAYS[-2]

    with pytest.raises(ValueError, match="FeatureCache"):
        FeatureCache.from_arrays(FeatureArrays(dates, symbols, matrix), until)
