"""Test de cohérence de la distribution des random traders (F05 R13, critère d'acceptation).

Sur un marché où tous les tickers ont la même dérive, un trader qui achète et vend au hasard ne
doit, en médiane, ni battre ni perdre nettement contre Buy & Hold : sans frais ni slippage,
`|médiane(CAGR random) - CAGR(buy_hold)| < 3 points`.

Fixture seedée, donc déterministe ; seed 11 fixé avant toute mesure (écart mesuré avec les
100 seeds : -2,1 points, CAGR 10,45 % contre 12,56 %).
L'écart dépend de la réalisation du marché : Buy & Hold laisse courir le ticker gagnant alors que
le random trader rééquilibre à chaque changement et reste parfois en cash. Sur 12 réalisations
(25 seeds chacune), 11 restent sous 3 points et une atteint -6,5 points (mesure de T20). Un écart
plus large sur cette fixture signale donc un biais du random trader, pas du bruit.

Durée mesurée : environ 32 s en local (< 60 s, pas de marqueur `slow`, plan décision 4).
"""

from __future__ import annotations

import statistics
from datetime import UTC, date, datetime

from market_fixtures import gbm_market, sessions
from tradinghelper.backtest.reference import run_reference
from tradinghelper.config import BacktestConfig
from tradinghelper.data.calendar import NyseCalendar

SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE")
DAYS = sessions(date(2014, 1, 2), 10 * 252)
FREE = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=0.0, commission_pct=0.0, slippage_bps=0.0,
    min_rebalance=0.0,
)  # fmt: skip
MAX_GAP = 0.03


def test_median_random_cagr_close_to_buy_hold() -> None:
    market = gbm_market(SYMBOLS, DAYS, mu=0.0004, sigma=0.015, seed=11)

    result = run_reference(
        market, (), FREE, start=DAYS[0], end=DAYS[-1], n=100, p_trade=0.1,
        calendar=NyseCalendar(), generated_at=datetime(2026, 12, 5, tzinfo=UTC), git_sha=None,
        data_hash="sha256:" + "0" * 64,
    )  # fmt: skip

    buy_hold = next(b for b in result.baselines if b.strategy_id == "buy_hold").metrics.cagr
    cagrs = [c for c in result.random.metrics["cagr"] if c is not None]
    assert buy_hold is not None
    assert len(cagrs) == 100
    median = statistics.median(cagrs)
    assert median == result.random.percentiles["cagr"].p50
    assert abs(median - buy_hold) < MAX_GAP, f"médiane {median:.4f}, buy_hold {buy_hold:.4f}"
    assert buy_hold > 0.03  # la dérive est bien visible : le test n'est pas trivial
