"""F03 T16 : propriétés anti-look-ahead de `build` et `direction` (R3, R4, R6 ; P1).

Pour toute séance `t` et `k ∈ [1, 50]`, le résultat à `until = d_t` est le même que sur la copie
**physiquement** tronquée `market_data.truncated(d_{t+k})` (amendement A2) : aucune barre
postérieure à `until` n'influence les features ni les labels.
"""

from __future__ import annotations

from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from market_fixtures import sessions, synthetic_market
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import build
from tradinghelper.features.labels import direction

ALL_DAYS = sessions(date(2012, 1, 3), 600)
SYMBOLS = ["AAA", "BBB", "CCC"]


@st.composite
def _cases(draw: st.DrawFn) -> tuple[MarketData, date, date]:
    """Marché de 1 à 3 symboles + benchmark sur 260 à 600 séances communes, `d_t` et `d_{t+k}`."""
    count = draw(st.integers(min_value=260, max_value=600))
    n_symbols = draw(st.integers(min_value=1, max_value=3))
    seed = draw(st.integers(min_value=0, max_value=2**32 - 1))
    t = draw(st.integers(min_value=0, max_value=count - 2))
    k = draw(st.integers(min_value=1, max_value=min(50, count - 1 - t)))
    days = ALL_DAYS[:count]
    market = synthetic_market(SYMBOLS[:n_symbols], days, seed=seed)
    return market, days[t], days[t + k]


@settings(max_examples=40, deadline=None)
@given(_cases())
def test_build_no_look_ahead(case: tuple[MarketData, date, date]) -> None:
    market, until, later = case

    full = build(market, until)
    cut = build(market.truncated(later), until)

    assert full.equals(cut)
    assert list(full.columns) == list(cut.columns)
    assert full.index.equals(cut.index)


@settings(max_examples=40, deadline=None)
@given(_cases())
def test_direction_no_look_ahead(case: tuple[MarketData, date, date]) -> None:
    market, until, later = case

    full = direction(market, until)
    cut = direction(market.truncated(later), until)

    assert full.equals(cut)
    assert full.index.equals(cut.index)
    assert full.name == cut.name
