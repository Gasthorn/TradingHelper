"""F06 R2 : cache de features lu par date (`models.dataset`, ADR 0004)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from market_fixtures import make_market, sessions, synthetic_market
from tradinghelper.backtest.walk_forward import add_months
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import FEATURE_COLUMNS, FeatureArrays, build_arrays
from tradinghelper.features.labels import direction_arrays
from tradinghelper.models.dataset import FeatureCache, TrainingSet, temporal_split, training_rows
from tradinghelper.models.family import ModelLoadError, TrainingError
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


# --- T7 : lignes d'entraînement et découpage temporel avec purge (R2, R3) --------------------


def _keys(dates: np.ndarray, symbols: np.ndarray) -> list[tuple[date, str]]:
    return list(zip((d.item() for d in dates), symbols.tolist(), strict=True))


def test_training_rows_within_view(cache: FeatureCache, market: MarketData) -> None:
    since, until = DAYS[300], DAYS[380]
    labels = direction_arrays(market.view(until, since), until, h=5)

    rows = training_rows(cache, labels, since, until)

    assert isinstance(rows, TrainingSet)
    assert (rows.dates >= np.datetime64(since)).all()
    assert (rows.dates <= np.datetime64(until)).all()
    assert np.isfinite(rows.y).all()
    assert set(np.unique(rows.y).tolist()) == {0.0, 1.0}
    keys = _keys(rows.dates, rows.symbols)
    assert keys == sorted(keys)
    by_key_label = dict(zip(_keys(labels.dates, labels.symbols), labels.values, strict=True))
    by_key_end = dict(zip(_keys(labels.dates, labels.symbols), labels.horizon_end, strict=True))
    window = cache.rows_between(since, until)
    by_key_x = dict(
        zip(_keys(cache.dates[window], cache.symbols[window]), cache.matrix[window], strict=True)
    )
    expected = [k for k in by_key_x if k in by_key_label and np.isfinite(by_key_label[k])]
    assert keys == expected
    for i, key in enumerate(keys):
        np.testing.assert_array_equal(rows.x[i], by_key_x[key])
        assert rows.y[i] == by_key_label[key]
        assert rows.horizon_end[i] == by_key_end[key]
    # Les h+1 dernières séances de la vue n'ont pas de label : exclues.
    assert rows.dates.max() == np.datetime64(DAYS[380 - 6])


def test_training_rows_since_none_and_empty(cache: FeatureCache, market: MarketData) -> None:
    until = DAYS[300]
    labels = direction_arrays(market.view(until), until, h=5)

    rows = training_rows(cache, labels, None, until)
    empty = training_rows(cache, labels, None, DAYS[100])

    assert rows.dates.min() == np.datetime64(DAYS[WARM_UP])
    assert len(rows) == rows.x.shape[0] > 0
    assert len(empty) == 0
    assert empty.x.shape == (0, len(FEATURE_COLUMNS))


def _set(rows: list[tuple[str, str, float]], width: int = 2) -> TrainingSet:
    """`TrainingSet` construit à la main : (date, horizon_end, y) pour le symbole `AAA`."""
    n = len(rows)
    return TrainingSet(
        dates=np.array([r[0] for r in rows], dtype="datetime64[D]"),
        symbols=np.full(n, "AAA"),
        x=np.arange(n * width, dtype=np.float64).reshape(n, width),
        y=np.array([r[2] for r in rows], dtype=np.float64),
        horizon_end=np.array([r[1] for r in rows], dtype="datetime64[D]"),
    )


UNTIL = date(2020, 12, 31)  # v0 = 30/06/2020 pour val_months = 6


def test_purge_h_plus_1() -> None:
    rows = _set(
        [
            ("2020-06-10", "2020-06-19", 1.0),  # apprentissage
            ("2020-06-19", "2020-06-29", 0.0),  # apprentissage : horizon_end < v0
            ("2020-06-22", "2020-06-30", 1.0),  # purgée : horizon_end == v0
            ("2020-06-29", "2020-07-07", 0.0),  # purgée : horizon_end > v0
            ("2020-06-30", "2020-07-08", 1.0),  # validation : date == v0
            ("2020-12-21", "2020-12-29", 0.0),  # validation
        ]
    )

    train, valid = temporal_split(rows, 6, UNTIL)

    assert [d.item() for d in train.dates] == [date(2020, 6, 10), date(2020, 6, 19)]
    assert [d.item() for d in valid.dates] == [date(2020, 6, 30), date(2020, 12, 21)]
    np.testing.assert_array_equal(train.x, rows.x[:2])
    np.testing.assert_array_equal(valid.x, rows.x[4:])
    np.testing.assert_array_equal(valid.y, [1.0, 0.0])


def test_validation_after_training(cache: FeatureCache, market: MarketData) -> None:
    since, until = DAYS[WARM_UP], DAYS[-1]
    h = 5
    rows = training_rows(
        cache, direction_arrays(market.view(until, since), until, h=h), since, until
    )

    train, valid = temporal_split(rows, 3, until)

    v0 = np.datetime64(add_months(until, -3))
    assert len(train) > 0
    assert len(valid) > 0
    assert (valid.dates >= v0).all()
    assert (train.horizon_end < v0).all()
    assert train.dates.max() < valid.dates.min()
    purged = len(rows) - len(train) - len(valid)
    assert purged == 3 * (h + 1)  # h+1 lignes par symbole entre apprentissage et validation
    assert (np.diff(train.dates) >= np.timedelta64(0, "D")).all()  # ordre chronologique gardé


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        (
            [("2020-07-01", "2020-07-09", 1.0), ("2020-08-03", "2020-08-11", 0.0)],
            "apprentissage vide",
        ),
        ([("2020-01-02", "2020-01-10", 1.0), ("2020-02-03", "2020-02-11", 0.0)], "validation vide"),
        (
            [
                ("2020-01-02", "2020-01-10", 1.0),
                ("2020-02-03", "2020-02-11", 1.0),
                ("2020-07-01", "2020-07-09", 1.0),
                ("2020-08-03", "2020-08-11", 0.0),
            ],
            "apprentissage à une seule classe",
        ),
        (
            [
                ("2020-01-02", "2020-01-10", 1.0),
                ("2020-02-03", "2020-02-11", 0.0),
                ("2020-07-01", "2020-07-09", 0.0),
                ("2020-08-03", "2020-08-11", 0.0),
            ],
            "validation à une seule classe",
        ),
    ],
    ids=["train_empty", "valid_empty", "train_one_class", "valid_one_class"],
)
def test_empty_or_single_class_raises(rows: list[tuple[str, str, float]], reason: str) -> None:
    with pytest.raises(TrainingError, match=rf"segment 2015-01-05\.\.2020-12-31 : .*{reason}"):
        temporal_split(_set(rows), 6, UNTIL, since=date(2015, 1, 5))


def test_training_error_without_since_names_until() -> None:
    with pytest.raises(TrainingError, match=r"segment début\.\.2020-12-31 : "):
        temporal_split(_set([]), 6, UNTIL)


def test_errors_are_value_errors() -> None:
    assert issubclass(TrainingError, ValueError)
    assert issubclass(ModelLoadError, ValueError)
