"""Random trader (F05 R7, R8) : tirages dérivés de `(seed, date)`, décisions sans état."""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date

import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions
from tradinghelper.strategies._common import candidates
from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights
from tradinghelper.strategies.random_trader import RandomTrader, Side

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


# --- T10 : décision (R8) -------------------------------------------------------------------------

# Séance de décision : AAA..FFF cotés, sauf CCC (trou de données) et FFF (cotée plus tard).
DECISION_DAY = DAYS[20]
DECISION_MARKET = make_market(
    {
        **{s: flat_bars(DAYS) for s in ("AAA", "BBB", "DDD", "EEE", BENCHMARK)},
        "CCC": [bar for bar in flat_bars(DAYS) if bar[0] != DECISION_DAY],
        "FFF": flat_bars(DAYS[30:]),
    },
    universe=list(SYMBOLS),
)


@dataclass(frozen=True)
class _FixedDraws(RandomTrader):
    """Random trader dont les tirages sont imposés (pour isoler la règle de décision)."""

    fixed: Mapping[str, Side] = field(default_factory=dict)

    def draws(self, day: date, symbols: Iterable[str]) -> dict[str, Side]:
        return {s: side for s, side in self.fixed.items() if s in set(symbols)}


def _fixed(**fixed: Side) -> _FixedDraws:
    return _FixedDraws("random_s1", seed=1, fixed=fixed)


def _decision_ctx(positions: Mapping[str, int] | None = None) -> DecisionContext:
    return DecisionContext(
        date=DECISION_DAY,
        data=DECISION_MARKET.view(DECISION_DAY),
        cash=10_000.0,
        positions=positions or {},
        weights={},
        equity=10_000.0,
    )


def test_satisfies_strategy_protocol() -> None:
    strategy: Strategy = _trader()

    assert isinstance(strategy, Strategy)
    assert strategy.fit(DECISION_MARKET.view(DECISION_DAY), DECISION_DAY) is None


def test_no_draw_returns_none() -> None:
    assert _fixed().decide(_decision_ctx({"AAA": 5})) is None
    assert _fixed().decide(_decision_ctx()) is None


def test_unchanged_set_returns_none() -> None:
    """BUY d'un symbole détenu et SELL d'un symbole non détenu : `H' == H` (R8)."""
    assert _fixed(AAA="BUY", BBB="SELL").decide(_decision_ctx({"AAA": 5})) is None


def test_unquoted_draw_ignored() -> None:
    """CCC (trou) et FFF (pas encore cotée) : tirages sans effet, achat comme vente."""
    assert _fixed(CCC="BUY", FFF="BUY").decide(_decision_ctx()) is None
    assert _fixed(CCC="SELL").decide(_decision_ctx({"CCC": 4, "AAA": 1})) is None


def test_equal_weights_on_new_set() -> None:
    decision = _fixed(BBB="BUY", DDD="BUY", AAA="SELL").decide(
        _decision_ctx({"AAA": 5, "EEE": 2, "CCC": 1})
    )

    # H = {AAA, CCC, EEE} ; H' = H + {BBB, DDD} - {AAA} : CCC (non cotée) reste détenue.
    assert decision is not None
    assert dict(decision.weights) == dict.fromkeys(["BBB", "CCC", "DDD", "EEE"], 0.25)


def test_empty_set_all_cash() -> None:
    decision = _fixed(AAA="SELL").decide(_decision_ctx({"AAA": 5}))

    assert decision == TargetWeights({})


def test_positions_outside_candidates_ignored() -> None:
    """Le benchmark et un symbole hors univers ne font pas partie de `H` : le moteur liquide le
    second (F04 R8), le random trader ne les pondère jamais."""
    decision = _fixed(AAA="BUY").decide(_decision_ctx({BENCHMARK: 3, "OLD": 2}))

    assert decision is not None
    assert dict(decision.weights) == {"AAA": 1.0}


def test_reason_random() -> None:
    decision = _fixed(AAA="BUY", BBB="BUY").decide(_decision_ctx())

    assert decision is not None
    assert dict(decision.reasons) == {"AAA": "random", "BBB": "random"}


def test_decide_uses_seeded_draws() -> None:
    """Avec les vrais tirages (`seed=42`, `p_trade=1`, 2024-03-15) : BUY AAA, DDD, EEE ;
    SELL BBB, CCC, FFF. Portefeuille {BBB, DDD} → {AAA, DDD, EEE}."""
    market = make_market({s: flat_bars(DAYS) for s in [*SYMBOLS, BENCHMARK]}, universe=SYMBOLS)
    ctx = DecisionContext(
        date=REFERENCE_DAY,
        data=market.view(REFERENCE_DAY),
        cash=1.0,
        positions={"BBB": 3, "DDD": 4},
        weights={},
        equity=1.0,
    )

    decision = _trader(42, 1.0).decide(ctx)

    assert decision is not None
    assert dict(decision.weights) == dict.fromkeys(["AAA", "DDD", "EEE"], 1 / 3)
