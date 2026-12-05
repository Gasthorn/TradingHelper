"""F03 R6 : label de direction `dir_h` (`features.labels`)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, sessions
from tradinghelper.data.market import MarketData
from tradinghelper.features.labels import direction, label_name

DAYS = sessions(date(2020, 1, 6), 30)


def _market(opens: Sequence[float], *, adj_factor: Sequence[float] | None = None) -> MarketData:
    """Symbole `AAA` dont seules les ouvertures comptent ; clôture = ouverture (OHLC cohérents),
    `adj_close = clôture * facteur`."""
    days = DAYS[: len(opens)]
    factors = adj_factor or [1.0] * len(opens)
    bars = bars_from_closes(
        days,
        list(opens),
        opens=list(opens),
        adj_closes=[o * f for o, f in zip(opens, factors, strict=True)],
    )
    return make_market({"AAA": bars, BENCHMARK: flat_bars(days)})


def _labels(series: pd.Series) -> list[float]:
    return [float(v) for v in series.xs("AAA", level="symbol")]


def test_up_down_equal_threshold() -> None:
    """h = 1 : label en `t` = signe de `a_open[t+2] / a_open[t+1] - 1` (strictement > 0)."""
    opens = [100.0, 100.0, 101.0, 99.0, 99.0, 99.0]

    labels = _labels(direction(_market(opens), DAYS[5], h=1))

    # t=0 : 101/100 hausse ; t=1 : 99/101 baisse ; t=2 : 99/99 égal au seuil → 0.
    assert labels[:3] == [1.0, 0.0, 0.0]


def test_h3_threshold_001() -> None:
    opens = [100.0, 100.0, 100.5, 101.0, 101.5, 102.0, 100.0, 100.0]

    labels = _labels(direction(_market(opens), DAYS[7], h=3, threshold=0.01))

    # t=0 : 101.5/100 = +1,5 % > 1 % ; t=1 : 102/100.5 = +1,49 % ; t=2 : 100/101 < 0 ;
    # t=3 : 100/101.5 < 0.
    assert labels[:4] == [1.0, 1.0, 0.0, 0.0]


@pytest.mark.parametrize("h", [1, 3, 5])
def test_nan_exactly_last_h_plus_1_before_until(h: int) -> None:
    opens = [100.0 + i for i in range(20)]

    labels = _labels(direction(_market(opens), DAYS[19], h=h))

    assert len(labels) == 20
    assert all(math.isnan(v) for v in labels[-(h + 1) :])
    assert not any(math.isnan(v) for v in labels[: -(h + 1)])


def test_bounded_by_until_even_with_later_data() -> None:
    """Les barres après `until` ne servent jamais : mêmes labels qu'avec les données coupées."""
    opens = [100.0 + i for i in range(20)]
    market = _market(opens)

    bounded = direction(market, DAYS[12], h=2)
    cut = direction(market.truncated(DAYS[12]), DAYS[12], h=2)

    pd.testing.assert_series_equal(bounded, cut)
    assert max(d for d, _s in bounded.index) == DAYS[12]
    assert all(math.isnan(v) for v in _labels(bounded)[-3:])


def test_uses_adjusted_open() -> None:
    """Dividende détaché en 3 : ouvertures brutes plates, ouvertures ajustées en hausse
    (0,98 → 1) → label 1 ; sur les ouvertures brutes il vaudrait 0."""
    opens = [100.0] * 6
    factors = [0.98, 0.98, 0.98, 1.0, 1.0, 1.0]

    labels = _labels(direction(_market(opens, adj_factor=factors), DAYS[5], h=2))

    assert labels[0] == 1.0  # a_open[3] / a_open[1] = 100 / 98
    assert labels[2] == 0.0  # a_open[5] / a_open[3] = 1


def test_gap_counts_rows() -> None:
    """Une séance manquante est enjambée : `t+1+h` se compte en lignes du symbole."""
    opens = [100.0, 100.0, 90.0, 110.0, 100.0, 100.0]
    days = [d for i, d in enumerate(DAYS[:7]) if i != 2]  # séance 2 absente
    bars = bars_from_closes(days, opens, opens=opens)
    market = make_market({"AAA": bars, BENCHMARK: flat_bars(DAYS[:7])})

    labels = _labels(direction(market, DAYS[6], h=1))

    assert labels[:3] == [0.0, 1.0, 0.0]  # 90/100, 110/90, 100/110 (lignes, pas calendrier)


def test_benchmark_excluded() -> None:
    series = direction(_market([100.0 + i for i in range(10)]), DAYS[9])

    assert set(series.index.get_level_values("symbol")) == {"AAA"}


def test_index_includes_warmup_rows() -> None:
    """Toutes les barres `<= until` de l'univers, warm-up compris (jointure par l'appelant)."""
    rng_days = DAYS[:10]
    prices = {
        "AAA": bars_from_closes(rng_days, [100.0 + i for i in range(10)]),
        "BBB": bars_from_closes(rng_days[3:], [50.0 + i for i in range(7)]),
        BENCHMARK: flat_bars(rng_days),
    }

    series = direction(make_market(prices), DAYS[9])

    assert len(series) == 17
    assert series.index.is_unique
    assert series.index.is_monotonic_increasing
    assert list(series.index.names) == ["date", "symbol"]
    assert all(type(d) is date for d in series.index.get_level_values("date"))
    assert series.dtype == np.float64


@pytest.mark.parametrize("h", [1, 5, 20])
def test_name_dir_h(h: int) -> None:
    assert label_name(h) == f"dir_{h}"
    assert direction(_market([100.0 + i for i in range(30)]), DAYS[29], h=h).name == f"dir_{h}"


@pytest.mark.parametrize(("h", "threshold"), [(0, 0.0), (-1, 0.0), (5, math.nan), (5, math.inf)])
def test_invalid_params_raise(h: int, threshold: float) -> None:
    with pytest.raises(ValueError, match=r"h invalide|threshold"):
        direction(_market([100.0] * 10), DAYS[9], h=h, threshold=threshold)


def test_empty_series_typed() -> None:
    series = direction(_market([100.0] * 10), DAYS[0] - timedelta(days=1))

    assert len(series) == 0
    assert series.dtype == np.float64
    assert series.name == "dir_5"
    assert list(series.index.names) == ["date", "symbol"]
