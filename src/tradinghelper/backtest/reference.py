"""Backtest de référence des baselines (F05 R13, R14) : sans E/S, la CLI lit et écrit.

`run_reference` simule avec le moteur F04, sur `[start, end]` :
1. `buy_hold`, toujours : sa courbe est la `reference` de `excess_vs_buy_hold` (P3) ;
2. chaque entrée active de `config/strategies.yaml` dont le `type` est une baseline (les autres
   types, F06, sont ignorés), `buy_hold` dédoublonné ;
3. `random_trader` pour les seeds `0..n-1` avec `p_trade`.

Les métriques sont calculées par `metrics.compute` (`benchmark` = `adj_close` du benchmark,
`reference` = courbe de `buy_hold`, `rf` = `risk_free_rate`). Toute exception d'un run est
propagée telle quelle : le fichier n'est jamais assemblé à partir de runs partiels (R15).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Final, get_args

from pydantic import JsonValue

from tradinghelper.backtest import engine
from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.ranking import percentile_summary
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.backtest.walk_forward import WalkForwardError, first_test_session
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.schemas import (
    BaselineRun,
    BaselinesFile,
    MetricName,
    Metrics,
    RandomDistribution,
    SimulationConfig,
)
from tradinghelper.strategies import build
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.registry import BASELINE_TYPES

#: Baseline de référence (P3), toujours simulée.
REFERENCE_ID: Final = "buy_hold"
REFERENCE_ENTRY: Final = StrategyEntry(id=REFERENCE_ID, type="buy_hold")

#: Métriques de F04 R18, dans l'ordre du contrat.
METRIC_NAMES: Final[tuple[MetricName, ...]] = get_args(MetricName)


class ReferenceError(ValueError):
    """Arguments ou période invalides (`th backtest random` : code 2)."""


def default_period(
    market_data: MarketData, config: BacktestConfig, calendar: NyseCalendar
) -> tuple[date, date]:
    """Période de référence : première séance de test du walk-forward (`train_years`) jusqu'à la
    dernière date des données (spec F05, Définitions)."""
    try:
        start = first_test_session(market_data, config.train_years, calendar)
    except WalkForwardError as exc:
        raise ReferenceError(str(exc)) from exc
    end = market_data.last_date
    assert end is not None  # données non vides (sinon first_test_session a levé)
    return start, end


def benchmark_series(market_data: MarketData) -> dict[date, float]:
    """`adj_close` du benchmark par date (`benchmark` de `metrics.compute`, F04 R18)."""
    symbol = market_data.benchmark
    dates = market_data.dates(symbol)
    values = market_data.column(symbol, "adj_close")
    return {d.astype(object): float(v) for d, v in zip(dates, values, strict=True)}


def _period(
    market_data: MarketData, start: date, end: date, calendar: NyseCalendar
) -> tuple[date, date]:
    """Première et dernière séance simulées de `[start, min(end, last_date)]`."""
    if start > end:
        raise ReferenceError(f"start {start.isoformat()} postérieur à end {end.isoformat()}")
    last = market_data.last_date
    try:
        days = calendar.sessions(start, min(end, last)) if last and start <= last else []
    except ValueError as exc:
        raise ReferenceError(str(exc)) from exc
    if not days:
        raise ReferenceError(
            f"aucune séance simulable entre {start.isoformat()} et {end.isoformat()}"
        )
    return days[0], days[-1]


def _baseline_entries(entries: Sequence[StrategyEntry]) -> list[StrategyEntry]:
    """`buy_hold` puis les entrées actives de type baseline, triées par `id`, sans doublon."""
    chosen = {REFERENCE_ID: REFERENCE_ENTRY}
    for entry in entries:
        if not entry.active or entry.type not in BASELINE_TYPES:
            continue
        if entry.id == REFERENCE_ID and entry.type != REFERENCE_ENTRY.type:
            raise ReferenceError(
                f"{REFERENCE_ID} : id réservé à la référence de type {REFERENCE_ENTRY.type!r} "
                f"(reçu {entry.type!r})"
            )
        chosen.setdefault(entry.id, entry)
    return [chosen[strategy_id] for strategy_id in sorted(chosen)]


def _random_trader(seed: int, p_trade: float) -> Strategy:
    """Random trader `random_s{seed}` construit par le registre (R2)."""
    params: dict[str, JsonValue] = {"seed": seed, "p_trade": p_trade}
    return build(StrategyEntry(id=f"random_s{seed}", type="random_trader", params=params))


def run_reference(
    market_data: MarketData,
    entries: Sequence[StrategyEntry],
    config: BacktestConfig,
    *,
    start: date,
    end: date,
    n: int,
    p_trade: float,
    calendar: NyseCalendar,
    generated_at: datetime,
    git_sha: str | None,
    data_hash: str,
) -> BaselinesFile:
    """Contenu de `data/backtests/baselines.json` (contrat §8).

    `ReferenceError` si `n < 1`, `p_trade` hors `]0, 1]`, `start > end` ou aucune séance dans la
    période ; `StrategyConfigError` si une entrée de baseline est invalide (R2). Toutes les
    stratégies sont construites avant le premier run : une erreur de config sort sans simulation.
    """
    if n < 1:
        raise ReferenceError(f"n doit valoir au moins 1 (reçu {n})")
    if not 0 < p_trade <= 1:
        raise ReferenceError(f"p_trade doit être dans ]0, 1] (reçu {p_trade})")
    first, last = _period(market_data, start, end, calendar)
    baselines = [(entry, build(entry)) for entry in _baseline_entries(entries)]
    seeds = list(range(n))
    randoms = [_random_trader(seed, p_trade) for seed in seeds]
    benchmark = benchmark_series(market_data)

    def simulate(strategy: Strategy) -> PortfolioState:
        return engine.run(strategy, market_data, first, last, config, calendar=calendar)

    reference_curve = simulate(build(REFERENCE_ENTRY)).equity_curve

    def evaluate(strategy: Strategy) -> Metrics:
        state = simulate(strategy)
        return compute(
            state.equity_curve, state.trades, benchmark, reference=reference_curve,
            rf=config.risk_free_rate,
        )  # fmt: skip

    runs = [
        BaselineRun(strategy_id=entry.id, type=entry.type, seed=strategy.seed,
                    metrics=evaluate(strategy))
        for entry, strategy in baselines
    ]  # fmt: skip
    per_seed = [evaluate(strategy) for strategy in randoms]
    values: dict[MetricName, list[float | None]] = {
        name: [_as_float(getattr(m, name)) for m in per_seed] for name in METRIC_NAMES
    }
    return BaselinesFile(
        schema_version=1,
        generated_at=generated_at,
        git_sha=git_sha,
        data_hash=data_hash,
        period=(first, last),
        config=SimulationConfig(**config.model_dump()),
        baselines=runs,
        random=RandomDistribution(
            p_trade=p_trade,
            seeds=seeds,
            metrics=values,
            percentiles={name: percentile_summary(values[name]) for name in METRIC_NAMES},
        ),
    )


def _as_float(value: object) -> float | None:
    """Valeur de métrique (`int` pour `max_drawdown_duration`) en `float | None` (contrat §8)."""
    if value is None:
        return None
    assert isinstance(value, int | float)
    return float(value)
