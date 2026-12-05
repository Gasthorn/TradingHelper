"""F03 : matrice de features `features.builder` (R2 à R5, R8)."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from market_fixtures import BENCHMARK, make_market, sessions, synthetic_market
from synthetic import synthetic_bars
from tradinghelper.data.market import Column, DateArray, MarketData
from tradinghelper.features.adjusted import AdjustedBars, adjusted_bars
from tradinghelper.features.builder import (
    BB_FLAT_TOLERANCE,
    BENCHMARK_COLUMNS,
    FEATURE_COLUMNS,
    FEATURE_SET_VERSION,
    FeatureError,
    benchmark_features,
    build,
    symbol_features,
)
from tradinghelper.features.indicators import (
    atr_wilder,
    bollinger,
    ema,
    macd,
    rolling_max,
    rolling_std,
    rsi_wilder,
    sma,
)
from tradinghelper.features.labels import direction

FloatArray = np.ndarray[tuple[int], np.dtype[np.float64]]


def _bars(
    close: Sequence[float],
    *,
    high: Sequence[float] | None = None,
    low: Sequence[float] | None = None,
    volume: Sequence[float] | None = None,
) -> AdjustedBars:
    """Barres ajustées construites directement (dates de séance consécutives)."""
    c = np.asarray(close, dtype=np.float64)
    days = sessions(date(2010, 1, 4), c.size)
    return AdjustedBars(
        dates=np.array(days, dtype="datetime64[D]"),
        open=c.copy(),
        high=c * 1.01 if high is None else np.asarray(high, dtype=np.float64),
        low=c * 0.99 if low is None else np.asarray(low, dtype=np.float64),
        close=c,
        volume=np.full(c.size, 1e6) if volume is None else np.asarray(volume, dtype=np.float64),
    )


def _wavy(n: int, seed: int = 0) -> FloatArray:
    """Clôtures strictement positives, non monotones (marche aléatoire seedée)."""
    rng = np.random.default_rng(seed)
    out: FloatArray = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, n)))
    return out


# --- T8 : rendements, ratios SMA / EMA, RSI --------------------------------------------------

PART1_FIRST_INDEX = {
    "ret_1": 1,
    "ret_5": 5,
    "ret_20": 20,
    "logret_1": 1,
    "logret_5": 5,
    "logret_20": 20,
    "close_sma_10": 9,
    "close_sma_20": 19,
    "close_sma_50": 49,
    "close_sma_200": 199,
    "close_ema_10": 9,
    "close_ema_20": 19,
    "close_ema_50": 49,
    "close_ema_200": 199,
    "rsi_14": 14,
}


def test_returns_and_logreturns() -> None:
    """Valeurs construites à la main sur 25 clôtures : `c_t = 100 + t`."""
    close = [100.0 + t for t in range(25)]

    features = symbol_features(_bars(close))

    assert features["ret_1"][3] == pytest.approx(103.0 / 102.0 - 1)
    assert features["ret_5"][7] == pytest.approx(107.0 / 102.0 - 1)
    assert features["ret_20"][24] == pytest.approx(124.0 / 104.0 - 1)
    assert features["logret_1"][3] == pytest.approx(math.log(103.0 / 102.0))
    assert features["logret_5"][7] == pytest.approx(math.log(107.0 / 102.0))
    assert features["logret_20"][24] == pytest.approx(math.log(124.0 / 104.0))
    assert np.isnan(features["ret_20"][19])


@pytest.mark.parametrize("n", [10, 20, 50, 200])
def test_close_sma_ratio_reuses_sma(n: int) -> None:
    close = _wavy(260)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features[f"close_sma_{n}"], close / sma(close, n) - 1)


@pytest.mark.parametrize("n", [10, 20, 50, 200])
def test_close_ema_ratio(n: int) -> None:
    close = _wavy(260, seed=1)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features[f"close_ema_{n}"], close / ema(close, n) - 1)


def test_rsi_14_is_rsi_wilder_on_adjusted_close() -> None:
    close = _wavy(80, seed=2)

    features = symbol_features(_bars(close))

    np.testing.assert_array_equal(features["rsi_14"], rsi_wilder(close, 14))


@pytest.mark.parametrize("column", sorted(PART1_FIRST_INDEX))
def test_first_defined_index(column: str) -> None:
    """`NaN` avant le premier index défini de R2, valeur finie à partir de lui."""
    values = symbol_features(_bars(_wavy(300, seed=3)))[column]
    first = PART1_FIRST_INDEX[column]

    assert values.shape == (300,)
    assert values.dtype == np.float64
    assert np.isnan(values[:first]).all()
    assert np.isfinite(values[first:]).all()


# --- T9 : MACD, Bollinger, ATR, volatilité, volume relatif, drawdown --------------------------

#: Les 24 colonnes propres au symbole, dans l'ordre de R2.
SYMBOL_COLUMNS = (
    "ret_1", "ret_5", "ret_20", "logret_1", "logret_5", "logret_20",
    "close_sma_10", "close_sma_20", "close_sma_50", "close_sma_200",
    "close_ema_10", "close_ema_20", "close_ema_50", "close_ema_200",
    "rsi_14", "macd", "macd_signal", "macd_hist", "bb_pctb_20", "bb_width_20",
    "atr_14", "vol_20", "volume_rel_20", "drawdown_252",
)  # fmt: skip

PART2_FIRST_INDEX = {
    "macd": 25,
    "macd_signal": 33,
    "macd_hist": 33,
    "bb_pctb_20": 19,
    "bb_width_20": 19,
    "atr_14": 14,
    "vol_20": 20,
    "volume_rel_20": 19,
    "drawdown_252": 251,
}


def test_symbol_features_column_order() -> None:
    assert tuple(symbol_features(_bars(_wavy(30)))) == SYMBOL_COLUMNS


def test_macd_columns_divided_by_close() -> None:
    close = _wavy(120, seed=4)

    features = symbol_features(_bars(close))

    for name, series in zip(
        ("macd", "macd_signal", "macd_hist"), macd(close, 12, 26, 9), strict=True
    ):
        np.testing.assert_allclose(features[name], series / close, err_msg=name)


def test_bollinger_pctb_and_width() -> None:
    close = _wavy(80, seed=5)
    middle, upper, lower = bollinger(close, 20, 2.0)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features["bb_pctb_20"], (close - lower) / (upper - lower))
    np.testing.assert_allclose(features["bb_width_20"], (upper - lower) / middle)


@pytest.mark.parametrize("price", [0.1, 123.4567])
def test_flat_series_bollinger(price: float) -> None:
    """Amendement A1 : l'écart-type numpy d'une fenêtre constante n'est pas exactement nul ;
    bandes « confondues » si `haut - bas <= 1e-9 * milieu` → `%B = 0.5`, largeur 0."""
    _middle, upper, lower = bollinger(np.full(40, price), 20, 2.0)
    assert (upper - lower)[19:].max() <= BB_FLAT_TOLERANCE * price  # cas réel du piège

    features = symbol_features(_bars([price] * 40))

    np.testing.assert_array_equal(features["bb_pctb_20"][19:], 0.5)
    np.testing.assert_array_equal(features["bb_width_20"][19:], 0.0)
    for name, values in features.items():
        assert not np.isinf(values).any(), name


def test_atr_14_relative() -> None:
    close = _wavy(60, seed=6)
    high, low = close * 1.02, close * 0.97

    features = symbol_features(_bars(close, high=high, low=low))

    np.testing.assert_allclose(features["atr_14"], atr_wilder(high, low, close, 14) / close)


def test_vol_20_annualized_ddof1() -> None:
    close = _wavy(60, seed=7)
    logret = np.concatenate(([np.nan], np.log(close[1:] / close[:-1])))

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features["vol_20"], rolling_std(logret, 20, ddof=1) * np.sqrt(252))
    assert features["vol_20"][20] == pytest.approx(np.std(logret[1:21], ddof=1) * np.sqrt(252))


def test_volume_rel_20_includes_t() -> None:
    volume = np.arange(1.0, 31.0) * 1_000

    features = symbol_features(_bars(_wavy(30), volume=volume))

    assert features["volume_rel_20"][19] == pytest.approx(20_000 / np.mean(volume[:20]))
    assert features["volume_rel_20"][29] == pytest.approx(30_000 / np.mean(volume[10:30]))


def test_volume_rel_20_nan_when_window_all_zero() -> None:
    volume = np.concatenate((np.full(25, 1e6), np.zeros(20), np.full(5, 1e6)))

    rel = symbol_features(_bars(_wavy(50), volume=volume))["volume_rel_20"]

    assert rel[43] == 0.0  # un volume non nul dans la fenêtre : 0 / moyenne > 0
    assert np.isnan(rel[44])  # 20 volumes nuls : moyenne nulle
    assert rel[45] == pytest.approx(1e6 / (1e6 / 20))


def test_drawdown_252() -> None:
    close = _wavy(300, seed=8)

    features = symbol_features(_bars(close))

    np.testing.assert_allclose(features["drawdown_252"], close / rolling_max(close, 252) - 1)
    assert np.nanmax(features["drawdown_252"]) <= 0.0


@pytest.mark.parametrize("column", sorted(PART2_FIRST_INDEX))
def test_first_defined_index_part2(column: str) -> None:
    values = symbol_features(_bars(_wavy(300, seed=3)))[column]
    first = PART2_FIRST_INDEX[column]

    assert values.shape == (300,)
    assert values.dtype == np.float64
    assert np.isnan(values[:first]).all()
    assert np.isfinite(values[first:]).all()


def test_symbol_features_no_infinite_values() -> None:
    """Série synthétique avec des volumes nuls (isolés et sur 20 séances) : aucune valeur ±inf."""
    rng = np.random.default_rng(9)
    volume = rng.integers(0, 3, 400).astype(np.float64) * 1e6
    volume[100:130] = 0.0

    features = symbol_features(_bars(_wavy(400, seed=9), volume=volume))

    for name, values in features.items():
        assert not np.isinf(values).any(), name


# --- T10 : benchmark, liste figée des colonnes, version ----------------------------------------

EXPECTED_FEATURE_COLUMNS = (
    *SYMBOL_COLUMNS,
    "spy_ret_1", "spy_ret_5", "spy_ret_20", "spy_vol_20",
)  # fmt: skip


def test_columns_exact_order() -> None:
    """28 colonnes dans l'ordre de R2 : les 24 du symbole puis les 4 du benchmark."""
    bars = _bars(_wavy(30))

    assert FEATURE_COLUMNS == EXPECTED_FEATURE_COLUMNS
    assert len(FEATURE_COLUMNS) == 28
    assert len(set(FEATURE_COLUMNS)) == 28
    assert tuple(symbol_features(bars)) + BENCHMARK_COLUMNS == FEATURE_COLUMNS
    assert tuple(benchmark_features(bars)) == BENCHMARK_COLUMNS


def test_benchmark_features_definitions() -> None:
    """`spy_*` : mêmes définitions que `ret_1`, `ret_5`, `ret_20` et `vol_20` du symbole."""
    bars = _bars(_wavy(80, seed=10))

    own = symbol_features(bars)
    spy = benchmark_features(bars)

    for name in ("ret_1", "ret_5", "ret_20", "vol_20"):
        np.testing.assert_array_equal(spy[f"spy_{name}"], own[name], err_msg=name)
        assert spy[f"spy_{name}"].dtype == np.float64


def test_feature_set_version_is_1() -> None:
    assert FEATURE_SET_VERSION == 1


# --- T11 : fixture de référence de la matrice (calculée sans numpy) ---------------------------

MATRIX_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "features" / "matrix_reference.json"
)
MATRIX_TOL = 1e-6


@pytest.fixture(scope="module")
def matrix_reference() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(MATRIX_FIXTURE.read_text(encoding="utf-8"))
    return data


def _reference_market(reference: dict[str, Any], scale: float = 1.0) -> MarketData:
    """`MarketData` des barres brutes de la fixture (symbole `AAA` et benchmark)."""
    prices = {}
    for symbol, raw in (("AAA", reference["symbol"]), (BENCHMARK, reference["benchmark"])):
        days = sessions(date(2010, 1, 4), len(raw["close"]))
        columns = [raw[name] for name in ("open", "high", "low", "close", "adj_close")]
        prices[symbol] = [
            (day, *(column[i] * scale for column in columns), int(raw["volume"][i]))
            for i, day in enumerate(days)
        ]
    return make_market(prices)


def _reference_features(market: MarketData) -> dict[str, FloatArray]:
    last = market.last_date
    assert last is not None
    return {
        **symbol_features(adjusted_bars(market, "AAA", last)),
        **benchmark_features(adjusted_bars(market, BENCHMARK, last)),
    }


def test_matrix_fixture_has_dividend_and_zero_volume(matrix_reference: dict[str, Any]) -> None:
    raw = matrix_reference["symbol"]

    assert raw["adj_close"] != raw["close"]  # dividende : facteur d'ajustement != 1
    assert 0 in raw["volume"]
    assert set(matrix_reference["expected"]) == set(FEATURE_COLUMNS)


@pytest.mark.parametrize("column", FEATURE_COLUMNS)
def test_matrix_reference_values(matrix_reference: dict[str, Any], column: str) -> None:
    """Chaque colonne de R2 aux index `[premier défini, +1, 150, 200, 260, 299]` (150 : séance du
    dividende, 200 : volume nul ; seuls ceux >= premier défini), à 1e-6 ; `NaN` avant."""
    values = _reference_features(_reference_market(matrix_reference))[column]
    expected: dict[str, float] = matrix_reference["expected"][column]
    first = min(int(index) for index in expected)

    assert np.isnan(values[:first]).all()
    for index, wanted in expected.items():
        assert values[int(index)] == pytest.approx(wanted, abs=MATRIX_TOL), f"index {index}"


def test_scale_invariance(matrix_reference: dict[str, Any]) -> None:
    """Prix (OHLC et `adj_close`) multipliés par 7,3 : features identiques à 1e-12 (R2 : aucune
    colonne en unité de prix)."""
    base = _reference_features(_reference_market(matrix_reference))
    scaled = _reference_features(_reference_market(matrix_reference, scale=7.3))

    for column in FEATURE_COLUMNS:
        np.testing.assert_allclose(
            scaled[column], base[column], rtol=1e-12, atol=1e-12, err_msg=column
        )


# --- T12 : assemblage de `build` -----------------------------------------------------------------

DAYS_300 = sessions(date(2015, 1, 5), 300)
UNIVERSE = ("AAA", "BBB", "CCC")


@pytest.fixture(scope="module")
def market() -> MarketData:
    return synthetic_market(UNIVERSE, DAYS_300, seed=11)


def _dates_of(frame: pd.DataFrame) -> list[date]:
    return list(frame.index.get_level_values("date"))


def _symbols_of(frame: pd.DataFrame) -> list[str]:
    return list(frame.index.get_level_values("symbol"))


def test_index_sorted_unique_and_typed(market: MarketData) -> None:
    frame = build(market, DAYS_300[-1])

    assert isinstance(frame.index, pd.MultiIndex)
    assert list(frame.index.names) == ["date", "symbol"]
    assert frame.index.is_unique
    assert frame.index.is_monotonic_increasing  # trié par date puis symbole
    assert all(type(day) is date for day in _dates_of(frame))
    assert all(isinstance(symbol, str) for symbol in _symbols_of(frame))
    assert tuple(frame.columns) == FEATURE_COLUMNS
    assert (frame.dtypes == np.float64).all()
    assert np.isfinite(frame.to_numpy()).all()
    assert len(frame) == 3 * (300 - 251)


def test_until_inclusive_and_non_session(market: MarketData) -> None:
    session = DAYS_300[280]
    saturday = next(d for d in (session + timedelta(days=k) for k in range(7)) if d.weekday() == 5)
    last_session_before = max(d for d in DAYS_300 if d <= saturday)

    assert max(_dates_of(build(market, session))) == session
    assert max(_dates_of(build(market, saturday))) == last_session_before


def test_until_row_present_for_up_to_date_symbol(market: MarketData) -> None:
    until = DAYS_300[280]

    frame = build(market, until)

    for symbol in UNIVERSE:
        assert (until, symbol) in frame.index


def test_no_row_before_index_251(market: MarketData) -> None:
    frame = build(market, DAYS_300[-1])

    for symbol in UNIVERSE:
        rows = [d for d, s in frame.index if s == symbol]
        assert rows[0] == DAYS_300[251]


def test_benchmark_not_a_row(market: MarketData) -> None:
    frame = build(market, DAYS_300[-1])

    assert BENCHMARK not in set(_symbols_of(frame))
    assert set(_symbols_of(frame)) == set(UNIVERSE)


def test_spy_columns_match_direct_computation(market: MarketData) -> None:
    until = DAYS_300[-1]
    direct = benchmark_features(adjusted_bars(market, BENCHMARK, until))
    position = {d: i for i, d in enumerate(DAYS_300)}

    frame = build(market, until)

    for (day, _symbol), row in frame.iterrows():
        for column in BENCHMARK_COLUMNS:
            assert row[column] == direct[column][position[day]], (day, column)


def test_date_without_benchmark_bar_dropped() -> None:
    rng = np.random.default_rng(12)
    hole = DAYS_300[270]
    prices = {
        "AAA": synthetic_bars(DAYS_300, rng),
        BENCHMARK: [bar for bar in synthetic_bars(DAYS_300, rng) if bar[0] != hole],
    }

    frame = build(make_market(prices), DAYS_300[-1])

    assert hole not in set(_dates_of(frame))
    assert DAYS_300[269] in set(_dates_of(frame))
    assert DAYS_300[271] in set(_dates_of(frame))


def test_zero_volume_window_drops_row() -> None:
    """20 volumes nuls (270 à 289) : `volume_rel_20` indéfini à 289 seulement, ligne supprimée
    sans remplissage par la précédente."""
    rng = np.random.default_rng(13)
    bars = synthetic_bars(DAYS_300, rng)
    bars = [(*bar[:6], 0 if 270 <= i <= 289 else bar[6]) for i, bar in enumerate(bars)]
    prices = {"AAA": bars, BENCHMARK: synthetic_bars(DAYS_300, rng)}

    dates = set(_dates_of(build(make_market(prices), DAYS_300[-1])))

    assert DAYS_300[289] not in dates
    assert {DAYS_300[288], DAYS_300[290]} <= dates


def test_rows_before_t_independent_of_until(market: MarketData) -> None:
    """Les lignes `<= t` ne dépendent pas de `until >= t` (R3)."""
    t = DAYS_300[270]
    short = build(market, t)
    full = build(market, DAYS_300[-1])

    head = full[[day <= t for day in _dates_of(full)]]

    pd.testing.assert_frame_equal(short, head)


# --- T13 : cas limites de `build` ---------------------------------------------------------------


def _assert_empty_typed(frame: pd.DataFrame) -> None:
    assert len(frame) == 0
    assert isinstance(frame.index, pd.MultiIndex)
    assert list(frame.index.names) == ["date", "symbol"]
    assert tuple(frame.columns) == FEATURE_COLUMNS
    assert (frame.dtypes == np.float64).all()


@pytest.mark.parametrize("case", ["100 séances", "until antérieur aux données"])
def test_short_history_empty_frame(case: str) -> None:
    if case == "100 séances":
        frame = build(synthetic_market(UNIVERSE, DAYS_300[:100], seed=14), DAYS_300[99])
    else:
        frame = build(synthetic_market(UNIVERSE, DAYS_300, seed=14), DAYS_300[0] - timedelta(1))

    _assert_empty_typed(frame)


def test_new_symbol_without_enough_history_has_no_rows() -> None:
    """Nouveau ticker (100 séances) : aucune ligne pour lui, les autres symboles restent."""
    rng = np.random.default_rng(15)
    prices = {
        "AAA": synthetic_bars(DAYS_300, rng),
        "NEW": synthetic_bars(DAYS_300[-100:], rng),
        BENCHMARK: synthetic_bars(DAYS_300, rng),
    }

    symbols = set(_symbols_of(build(make_market(prices), DAYS_300[-1])))

    assert symbols == {"AAA"}


def test_stale_symbol_has_no_until_row() -> None:
    """Symbole en retard (dernière barre 5 séances avant `until`) : pas de ligne à `until`, pas
    de valeur reportée depuis sa dernière barre."""
    rng = np.random.default_rng(16)
    prices = {
        "AAA": synthetic_bars(DAYS_300, rng),
        "OLD": synthetic_bars(DAYS_300[:-5], rng),
        BENCHMARK: synthetic_bars(DAYS_300, rng),
    }

    frame = build(make_market(prices), DAYS_300[-1])

    assert (DAYS_300[-1], "AAA") in frame.index
    assert (DAYS_300[-1], "OLD") not in frame.index
    old_dates = [d for d, s in frame.index if s == "OLD"]
    assert max(old_dates) == DAYS_300[-6]


def test_gap_spanned_by_rows() -> None:
    """Décision Q7 : fenêtres comptées en lignes du symbole. Une séance manquante est enjambée
    (`ret_1` couvre deux séances), sans neutraliser les fenêtres longues."""
    rng = np.random.default_rng(17)
    gap = 280
    bars = [bar for i, bar in enumerate(synthetic_bars(DAYS_300, rng)) if i != gap]
    prices = {"AAA": bars, BENCHMARK: synthetic_bars(DAYS_300, rng)}
    market = make_market(prices)

    frame = build(market, DAYS_300[-1])

    after = frame.loc[(DAYS_300[gap + 1], "AAA")]
    closes = market.column("AAA", "adj_close")
    assert after["ret_1"] == pytest.approx(closes[gap] / closes[gap - 1] - 1)  # 281 / 279
    assert (DAYS_300[gap], "AAA") not in frame.index
    assert len([d for d, _s in frame.index]) == 300 - 1 - 251


class _NoBenchmark:
    """`PriceHistory` factice dont le benchmark n'a aucune donnée."""

    def __init__(self, market: MarketData) -> None:
        self._market = market
        self.benchmark = "MISSING"
        self.universe = market.universe
        self.symbols = market.universe
        self.last_date = market.last_date

    def dates(self, symbol: str) -> DateArray:
        return self._market.dates(symbol)

    def column(self, symbol: str, name: Column) -> FloatArray:
        return self._market.column(symbol, name)


def test_missing_benchmark_raises() -> None:
    market = synthetic_market(UNIVERSE, DAYS_300, seed=18)

    with pytest.raises(FeatureError, match="MISSING"):
        build(_NoBenchmark(market), DAYS_300[-1])  # type: ignore[arg-type]


def test_accepts_view_and_market_data(market: MarketData) -> None:
    until = DAYS_300[280]

    expected = build(market, until)

    pd.testing.assert_frame_equal(build(market.view(until), until), expected)
    pd.testing.assert_frame_equal(build(market.view(DAYS_300[-1]), until), expected)


# --- T14 : déterminisme ---------------------------------------------------------------------------


def test_deterministic(market: MarketData) -> None:
    """Deux appels sur les mêmes entrées : `DataFrame.equals` (valeurs, ordre des lignes et des
    colonnes), condition de modèles reproductibles (P4, R5)."""
    first = build(market, DAYS_300[-1])
    second = build(market, DAYS_300[-1])

    assert first.equals(second)
    assert list(first.index) == list(second.index)
    assert list(first.columns) == list(second.columns)


def test_symbol_order_independent() -> None:
    """Prix fournis dans un autre ordre (dictionnaire inversé) : même matrice."""
    rng = np.random.default_rng(19)
    prices = {symbol: synthetic_bars(DAYS_300, rng) for symbol in (*UNIVERSE, BENCHMARK)}
    reversed_prices = dict(reversed(list(prices.items())))

    forward = build(make_market(prices, universe=UNIVERSE), DAYS_300[-1])
    backward = build(make_market(reversed_prices, universe=UNIVERSE[::-1]), DAYS_300[-1])

    assert forward.equals(backward)
    assert list(forward.index) == list(backward.index)


# --- T17 : aucune écriture (R8) -----------------------------------------------------------------


def test_no_file_written(
    market: MarketData, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Features et labels sont recalculés en mémoire : rien n'est écrit sur disque (R8, P5)."""
    monkeypatch.chdir(tmp_path)

    frame = build(market, DAYS_300[-1])
    labels = direction(market, DAYS_300[-1])

    assert len(frame) > 0
    assert len(labels) > 0
    assert list(tmp_path.iterdir()) == []
