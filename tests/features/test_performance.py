"""F03 R8 (P6) : budget de performance de `build` + `direction` — 20 tickers + benchmark
x 4 300 séances (environ 17 ans) en moins de 30 s (moins de 3 s visé en local)."""

from __future__ import annotations

import time
from datetime import date

from market_fixtures import BENCHMARK, sessions, synthetic_market
from tradinghelper.features.builder import FEATURE_COLUMNS, build
from tradinghelper.features.labels import direction

MAX_SECONDS = 30.0
SESSIONS = 4_300
SYMBOLS = tuple(f"S{i:02d}" for i in range(20))


def test_build_and_direction_under_budget() -> None:
    days = sessions(date(2008, 1, 2), SESSIONS)
    market = synthetic_market(list(SYMBOLS), days, seed=0)  # génération hors mesure

    started = time.perf_counter()
    frame = build(market, days[-1])
    labels = direction(market, days[-1])
    elapsed = time.perf_counter() - started

    assert len(market.symbols) == 21
    assert BENCHMARK in market.symbols
    assert frame.shape == (len(SYMBOLS) * (SESSIONS - 251), len(FEATURE_COLUMNS))
    assert len(labels) == len(SYMBOLS) * SESSIONS
    assert elapsed < MAX_SECONDS, f"build + direction : {elapsed:.2f} s (budget {MAX_SECONDS} s)"
