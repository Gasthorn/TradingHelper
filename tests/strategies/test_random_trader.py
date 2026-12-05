"""Random trader (F05 R7, R8) : tirages dérivés de `(seed, date)`, décisions sans état."""

from __future__ import annotations

import math
import random
from datetime import date

import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
from tradinghelper.strategies._common import candidates
from tradinghelper.strategies.base import DecisionContext
from tradinghelper.strategies.random_trader import RandomTrader

SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF")
REFERENCE_DAY = date(2024, 3, 15)
DAYS = sessions(date(2024, 1, 2), 60)


def _trader(seed: int = 42, p_trade: float = 0.1) -> RandomTrader:
    return RandomTrader(f"random_s{seed}", seed=seed, p_trade=p_trade)


# --- T9 : tirages (R7) ---------------------------------------------------------------------------


def test_identity() -> None:
    trader = _trader(7, 0.2)

    assert (trader.id, trader.seed, trader.p_trade) == ("random_s7", 7, 0.2)


@pytest.mark.parametrize(
    ("p_trade", "expected"),
    [
        (1.0, {"AAA": "BUY", "BBB": "SELL", "CCC": "SELL", "DDD": "BUY", "EEE": "BUY",
               "FFF": "SELL"}),
        (0.5, {"AAA": "BUY", "DDD": "BUY", "EEE": "BUY"}),
        (0.15, {"AAA": "BUY"}),
        (0.1, {}),
    ],
    ids=["p1", "p0.5", "p0.15", "p0.1"],
)  # fmt: skip
def test_draws_match_reference_values(p_trade: float, expected: dict[str, str]) -> None:
    """Valeurs figées : `default_rng([42, date.toordinal()])`, `(u, v)` par symbole trié, tiré si
    `u < p_trade`, BUY si `v < 0.5` (u : 0.1428, 0.9207, 0.7270, 0.4721, 0.1534, 0.9294 ;
    v : 0.0046, 0.8338, 0.6271, 0.4402, 0.3588, 0.7555)."""
    assert _trader(42, p_trade).draws(REFERENCE_DAY, SYMBOLS) == expected


def test_draws_depend_only_on_seed_and_date() -> None:
    a = _trader(42, 0.5).draws(REFERENCE_DAY, SYMBOLS)

    assert RandomTrader("other_id", seed=42, p_trade=0.5).draws(REFERENCE_DAY, SYMBOLS) == a
    assert _trader(43, 0.5).draws(REFERENCE_DAY, SYMBOLS) != a
    later = [_trader(42, 0.5).draws(day, SYMBOLS) for day in DAYS]
    assert len({tuple(sorted(d.items())) for d in later}) > 1  # la date change les tirages


def test_call_order_irrelevant() -> None:
    trader = _trader(42, 0.3)
    in_order = [trader.draws(day, SYMBOLS) for day in DAYS]

    shuffled = list(enumerate(DAYS))
    random.Random(0).shuffle(shuffled)
    by_index = {i: _trader(42, 0.3).draws(day, SYMBOLS) for i, day in shuffled}  # instances neuves

    assert [by_index[i] for i in range(len(DAYS))] == in_order
    assert [trader.draws(day, SYMBOLS) for day in DAYS] == in_order  # rejouer : identique


def test_draws_follow_sorted_order() -> None:
    assert _trader(42, 1.0).draws(REFERENCE_DAY, tuple(reversed(SYMBOLS))) == _trader(
        42, 1.0
    ).draws(REFERENCE_DAY, SYMBOLS)


def test_two_draws_consumed_per_candidate() -> None:
    """Un trou de données (BBB sans barre) ne retire pas BBB des candidats : les tirages des
    symboles suivants sont inchangés (R7)."""
    full = {s: flat_bars(DAYS) for s in [*SYMBOLS, BENCHMARK]}
    gap = dict(full)
    gap["BBB"] = [bar for bar in flat_bars(DAYS) if bar[0] != DAYS[10]]
    contexts = []
    for prices in (full, gap):
        market = make_market(prices, universe=list(SYMBOLS))
        contexts.append(
            DecisionContext(
                date=DAYS[10],
                data=market.view(DAYS[10]),
                cash=1.0,
                positions={},
                weights={},
                equity=1.0,
            )
        )
    trader = _trader(42, 1.0)

    full_draws, gap_draws = (trader.draws(ctx.date, candidates(ctx)) for ctx in contexts)

    assert full_draws == gap_draws
    assert set(full_draws) == set(SYMBOLS)


def test_draws_exclude_symbols_not_given() -> None:
    assert set(_trader(42, 1.0).draws(REFERENCE_DAY, ("AAA", "CCC"))) == {"AAA", "CCC"}


def test_trade_and_side_frequencies() -> None:
    """10 000 tirages (100 symboles x 100 séances) : fréquences à 3 écarts-types de `p_trade` et
    de 1/2."""
    symbols = tuple(f"S{i:03d}" for i in range(100))
    days = sessions(date(2020, 1, 2), 100)
    p_trade = 0.1
    drawn = [side for day in days for side in _trader(42, p_trade).draws(day, symbols).values()]

    n = len(symbols) * len(days)
    sigma_trade = math.sqrt(n * p_trade * (1 - p_trade))
    assert abs(len(drawn) - n * p_trade) < 3 * sigma_trade
    buys = drawn.count("BUY")
    sigma_side = math.sqrt(len(drawn) * 0.25)
    assert abs(buys - len(drawn) / 2) < 3 * sigma_side
