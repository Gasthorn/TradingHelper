"""Baseline `sma_cross` (F05 R10) : long si SMA50 > SMA200 sur `close`, sinon cash."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

import numpy as np

from market_fixtures import BENCHMARK, bars_from_closes, flat_bars, make_market, synthetic_market
from market_fixtures import sessions as make_sessions
from tradinghelper.backtest.engine import run
from tradinghelper.config import BacktestConfig
from tradinghelper.data.market import MarketData
from tradinghelper.features.indicators import sma
from tradinghelper.schemas import Bar
from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights
from tradinghelper.strategies.sma_cross import FAST, SLOW, SmaCross

DAYS = make_sessions(date(2023, 1, 3), 260)

# Croisements calculés à la main (indices de barre) :
# - barres 0 à 199 à 100 : à la barre 199 (200e), SMA50 == SMA200 == 100 → pas éligible ;
# - barres 200 à 219 à 110 : à la barre 200, SMA50 = 100,2 > SMA200 = 100,05 → croisement haussier ;
# - barres 220+ à 90 : avec k barres à 90 (barre 219 + k), SMA50 = (5200 - 10k) / 50 et
#   SMA200 = (20200 - 10k) / 200 ; SMA50 > SMA200 ⇔ k < 20 → éligible jusqu'à la barre 238,
#   égalité (donc sortie) à la barre 239.
CROSS_CLOSES = [100.0] * 200 + [110.0] * 20 + [90.0] * 40
GOLDEN, LAST_LONG, DEATH = 200, 238, 239


def _market(
    prices: Mapping[str, Sequence[Bar]],
) -> MarketData:
    return make_market({**prices, BENCHMARK: flat_bars(DAYS)}, universe=sorted(prices))


CROSS = _market({"AAA": bars_from_closes(DAYS, CROSS_CLOSES)})


def _ctx(
    market: MarketData, index: int, positions: Mapping[str, int] | None = None
) -> DecisionContext:
    day = DAYS[index]
    return DecisionContext(
        date=day,
        data=market.view(day),
        cash=10_000.0,
        positions=positions or {},
        weights={},
        equity=10_000.0,
    )


def _eligible(decision: TargetWeights | None, positions: Mapping[str, int]) -> set[str]:
    """Ensemble visé : poids de la décision, ou positions conservées si `None`."""
    if decision is None:
        return {s for s, qty in positions.items() if qty > 0}
    return set(decision.weights)


def test_constants_and_protocol() -> None:
    strategy: Strategy = SmaCross("sma_cross")

    assert (FAST, SLOW) == (50, 200)
    assert isinstance(strategy, Strategy)
    assert (strategy.id, strategy.seed) == ("sma_cross", None)
    assert strategy.fit(CROSS.view(DAYS[10]), DAYS[10]) is None


def test_no_weight_before_200th_bar() -> None:
    """Série strictement croissante : éligible dès la 200e barre (indice 199), jamais avant."""
    rising = _market({"AAA": bars_from_closes(DAYS, [50.0 + i for i in range(len(DAYS))])})
    strategy = SmaCross("sma_cross")

    assert all(strategy.decide(_ctx(rising, i)) is None for i in range(SLOW - 1))
    assert strategy.decide(_ctx(rising, SLOW - 1)) == TargetWeights(
        {"AAA": 1.0}, {"AAA": "sma50>sma200"}
    )


def test_golden_and_death_cross_dates() -> None:
    strategy = SmaCross("sma_cross")
    held = {"AAA": 10}

    assert strategy.decide(_ctx(CROSS, GOLDEN - 1)) is None
    assert strategy.decide(_ctx(CROSS, GOLDEN)) is not None
    assert all(strategy.decide(_ctx(CROSS, i, held)) is None for i in range(GOLDEN, LAST_LONG + 1))
    assert strategy.decide(_ctx(CROSS, DEATH, held)) == TargetWeights({})


def test_equality_not_eligible() -> None:
    """Barre 199 (égalité 100 / 100) et barre 239 (égalité au croisement baissier)."""
    strategy = SmaCross("sma_cross")

    assert _eligible(strategy.decide(_ctx(CROSS, GOLDEN - 1)), {}) == set()
    assert _eligible(strategy.decide(_ctx(CROSS, DEATH, {"AAA": 10})), {"AAA": 10}) == set()


def test_unchanged_set_returns_none() -> None:
    strategy = SmaCross("sma_cross")

    assert strategy.decide(_ctx(CROSS, 210, {"AAA": 3})) is None  # éligible et détenu
    assert strategy.decide(_ctx(CROSS, 250)) is None  # non éligible et non détenu


def test_uses_close_not_adj_close() -> None:
    """Un dividende à la barre 150 (`adj_close` antérieur abaissé de 10 %) rendrait AAA éligible
    à la barre 199 sur `adj_close` ; sur `close` (plat), il ne l'est pas."""
    adj = [c * (0.9 if i < 150 else 1.0) for i, c in enumerate(CROSS_CLOSES)]
    market = _market({"AAA": bars_from_closes(DAYS, CROSS_CLOSES, adj_closes=adj)})
    adj_closes = market.column("AAA", "adj_close")
    assert sma(adj_closes, FAST)[GOLDEN - 1] > sma(adj_closes, SLOW)[GOLDEN - 1]  # garde-fou

    assert SmaCross("sma_cross").decide(_ctx(market, GOLDEN - 1)) is None


def test_tail_sma_equals_full_series_sma() -> None:
    """La fenêtre de queue donne exactement la décision de `indicators.sma` sur toute la série."""
    symbols = ["AAA", "BBB", "CCC"]
    market = synthetic_market(symbols, DAYS, seed=5)
    strategy = SmaCross("sma_cross")
    checked = 0
    for index in range(SLOW - 1, len(DAYS), 3):
        expected = set()
        for symbol in symbols:
            closes = market.column(symbol, "close")[: index + 1]
            if sma(closes, FAST)[-1] > sma(closes, SLOW)[-1]:
                expected.add(symbol)
        decision = strategy.decide(_ctx(market, index))
        assert _eligible(decision, {}) == expected
        checked += bool(expected)
    assert checked  # la fixture exerce des positions


def test_full_series_sma_identical_bits() -> None:
    """La moyenne de la fenêtre de queue est bit à bit celle de la série complète (même fenêtre)."""
    closes = np.asarray(synthetic_market(["AAA"], DAYS, seed=9).column("AAA", "close"))
    for index in range(SLOW - 1, len(DAYS)):
        tail = closes[index + 1 - SLOW : index + 1]
        assert sma(tail[-FAST:], FAST)[-1] == sma(closes[: index + 1], FAST)[-1]
        assert sma(tail, SLOW)[-1] == sma(closes[: index + 1], SLOW)[-1]


def test_unquoted_held_keeps_status() -> None:
    """BBB n'a pas de barre à la barre 210 : détenue, elle reste visée ; non détenue, elle n'est
    pas achetée. AAA (éligible) n'est pas encore détenue, donc la décision n'est pas `None`."""
    gap_day = DAYS[210]
    falling = bars_from_closes(DAYS, [300.0 - i for i in range(len(DAYS))])
    market = _market(
        {
            "AAA": bars_from_closes(DAYS, CROSS_CLOSES),
            "BBB": [bar for bar in falling if bar[0] != gap_day],
        }
    )
    strategy = SmaCross("sma_cross")

    held_decision = strategy.decide(_ctx(market, 210, {"BBB": 5}))
    free_decision = strategy.decide(_ctx(market, 210))

    assert held_decision is not None
    assert dict(held_decision.weights) == {"AAA": 0.5, "BBB": 0.5}
    assert free_decision is not None
    assert dict(free_decision.weights) == {"AAA": 1.0}


def test_benchmark_never_weighted() -> None:
    rising = _market({"AAA": bars_from_closes(DAYS, [50.0 + i for i in range(len(DAYS))])})
    decision = SmaCross("sma_cross").decide(_ctx(rising, 220, {BENCHMARK: 2}))

    assert decision is not None
    assert set(decision.weights) == {"AAA"}


def test_reason_sma() -> None:
    decision = SmaCross("sma_cross").decide(_ctx(CROSS, GOLDEN))

    assert decision is not None
    assert dict(decision.reasons) == {"AAA": "sma50>sma200"}


def test_first_position_at_201st_open() -> None:
    """Dans le moteur : décision à la 200e barre, première position à l'ouverture de la 201e."""
    rising = _market({"AAA": bars_from_closes(DAYS, [50.0 + i for i in range(len(DAYS))])})
    config = BacktestConfig(
        initial_capital=10_000.0, commission_fixed=0.0, commission_pct=0.0, slippage_bps=0.0
    )

    state = run(SmaCross("sma_cross"), rising, DAYS[0], DAYS[-1], config)

    assert state.trades
    assert state.trades[0].date == DAYS[SLOW]  # indice 200 : 201e barre
    assert (state.trades[0].symbol, state.trades[0].side) == ("AAA", "BUY")
    curve = {day: (equity, cash) for day, equity, cash in state.equity_curve}
    assert all(curve[day] == (10_000.0, 10_000.0) for day in DAYS[:SLOW])  # tout en cash avant
