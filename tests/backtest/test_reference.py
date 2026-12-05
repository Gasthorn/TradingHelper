"""Backtest de référence des baselines (F05 R13, R14) : `backtest/reference.py`, sans E/S."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from market_fixtures import (
    BASELINE_DAYS,
    BENCHMARK,
    baseline_market,
    sessions,
    synthetic_market,
)
from tradinghelper.backtest import reference
from tradinghelper.backtest.engine import run
from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.reference import (
    ReferenceError,
    benchmark_series,
    default_period,
    run_reference,
)
from tradinghelper.backtest.walk_forward import split_segments
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.schemas import BaselinesFile, Metrics, SimulationConfig
from tradinghelper.strategies import StrategyConfigError, build

CALENDAR = NyseCalendar()
CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.001, slippage_bps=5.0,
    train_years=1,
)  # fmt: skip
MARKET = baseline_market()
START, END = BASELINE_DAYS[150], BASELINE_DAYS[-1]
NOW = datetime(2026, 12, 5, 3, 20, 41, tzinfo=UTC)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
DATA_HASH = "sha256:" + "ab" * 32

DEFAULT_ENTRIES = (
    StrategyEntry(id="buy_hold", type="buy_hold"),
    StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),
    StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42}),
    StrategyEntry(id="sma_cross", type="sma_cross"),
)


def _reference(
    entries: tuple[StrategyEntry, ...] = DEFAULT_ENTRIES,
    *,
    start: date = START,
    end: date = END,
    n: int = 5,
    p_trade: float = 0.1,
) -> BaselinesFile:
    return run_reference(
        MARKET, entries, CONFIG, start=start, end=end, n=n, p_trade=p_trade, calendar=CALENDAR,
        generated_at=NOW, git_sha=SHA, data_hash=DATA_HASH,
    )  # fmt: skip


def _metrics_of(strategy_entry: StrategyEntry, buy_hold_curve: object = None) -> Metrics:
    state = run(build(strategy_entry), MARKET, START, END, CONFIG, calendar=CALENDAR)
    return compute(
        state.equity_curve, state.trades, benchmark_series(MARKET),
        reference=buy_hold_curve,  # type: ignore[arg-type]
        rf=CONFIG.risk_free_rate,
    )  # fmt: skip


@pytest.fixture(scope="module")
def file() -> BaselinesFile:
    return _reference()


def test_runs_buy_hold_active_baselines_and_seeds(file: BaselinesFile) -> None:
    assert [(b.strategy_id, b.type, b.seed) for b in file.baselines] == [
        ("buy_hold", "buy_hold", None),
        ("buy_hold_spy", "buy_hold_spy", None),
        ("random_s42", "random_trader", 42),
        ("sma_cross", "sma_cross", None),
    ]
    assert file.random.seeds == [0, 1, 2, 3, 4]
    assert file.random.p_trade == 0.1


def test_inactive_and_non_baseline_entries_ignored() -> None:
    entries = (
        StrategyEntry(id="sma_cross", type="sma_cross", active=False),
        StrategyEntry(id="lgbm_v1", type="lightgbm", params={"anything": 1}),  # F06, non construit
        StrategyEntry(id="random_s7", type="random_trader", params={"seed": 7, "p_trade": 0.3}),
    )

    result = _reference(entries)

    assert [b.strategy_id for b in result.baselines] == ["buy_hold", "random_s7"]


@pytest.mark.parametrize(
    "entries",
    [
        (StrategyEntry(id="sma_cross", type="sma_cross"),),
        (
            StrategyEntry(id="sma_cross", type="sma_cross"),
            StrategyEntry(id="buy_hold", type="buy_hold"),
        ),
    ],
    ids=["absent", "present"],
)
def test_buy_hold_always_present_and_deduplicated(entries: tuple[StrategyEntry, ...]) -> None:
    result = _reference(entries)

    assert [b.strategy_id for b in result.baselines] == ["buy_hold", "sma_cross"]


def test_buy_hold_id_with_other_type_rejected() -> None:
    entries = (StrategyEntry(id="buy_hold", type="sma_cross"),)

    with pytest.raises(ReferenceError, match="buy_hold"):
        _reference(entries)


def test_invalid_baseline_entry_raises_config_error() -> None:
    entries = (StrategyEntry(id="random_s1", type="random_trader", params={"seed": 2}),)

    with pytest.raises(StrategyConfigError, match="random_s1"):
        _reference(entries)


def test_reference_curve_is_buy_hold(file: BaselinesFile) -> None:
    by_id = {b.strategy_id: b.metrics for b in file.baselines}
    buy_hold_state = run(build(DEFAULT_ENTRIES[0]), MARKET, START, END, CONFIG, calendar=CALENDAR)

    assert by_id["buy_hold"].excess_vs_buy_hold == 0.0
    assert by_id["sma_cross"] == _metrics_of(DEFAULT_ENTRIES[3], buy_hold_state.equity_curve)
    assert by_id["buy_hold"] == _metrics_of(DEFAULT_ENTRIES[0], buy_hold_state.equity_curve)


def test_random_seed_values_match_independent_runs(file: BaselinesFile) -> None:
    buy_hold_state = run(build(DEFAULT_ENTRIES[0]), MARKET, START, END, CONFIG, calendar=CALENDAR)
    for index, seed in enumerate(file.random.seeds):
        entry = StrategyEntry(
            id=f"random_s{seed}", type="random_trader", params={"seed": seed, "p_trade": 0.1}
        )
        expected = _metrics_of(entry, buy_hold_state.equity_curve)
        for name, values in file.random.metrics.items():
            assert values[index] == getattr(expected, name), (seed, name)


def test_default_period_matches_walk_forward_first_segment() -> None:
    days = sessions(date(2018, 1, 2), 3 * 252)
    market = synthetic_market(["AAA", "BBB"], days, seed=2)
    config = CONFIG.model_copy(update={"train_years": 2})

    start, end = default_period(market, config, CALENDAR)

    segments = list(
        split_segments(
            days[0], days[0], days[-1], CALENDAR, train_years=2, test_months=3, step_months=3
        )
    )
    assert start == segments[0].test_start
    assert end == days[-1] == market.last_date


def test_default_period_without_session_raises() -> None:
    config = CONFIG.model_copy(update={"train_years": 3})

    with pytest.raises(ReferenceError, match="aucune séance"):
        default_period(MARKET, config, CALENDAR)


def test_explicit_period_respected() -> None:
    saturday = BASELINE_DAYS[150] + timedelta(days=(5 - BASELINE_DAYS[150].weekday()) % 7)
    result = _reference(start=saturday, end=END + timedelta(days=30), n=1)

    first = CALENDAR.sessions(saturday, END)[0]
    assert result.period == (first, END)  # début ramené à une séance, fin bornée aux données


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"n": 0}, "n"),
        ({"p_trade": 0.0}, "p_trade"),
        ({"p_trade": 1.5}, "p_trade"),
        ({"start": END, "end": START}, "start"),
        ({"start": END + timedelta(days=10), "end": END + timedelta(days=20)}, "aucune séance"),
    ],
    ids=["n_0", "p_trade_0", "p_trade_gt_1", "start_after_end", "no_session"],
)
def test_invalid_arguments_raise(kwargs: dict[str, object], match: str) -> None:
    with pytest.raises(ReferenceError, match=match):
        _reference(**kwargs)  # type: ignore[arg-type]


def test_benchmark_series_is_adj_close() -> None:
    series = benchmark_series(MARKET)

    dates = [d.astype(object) for d in MARKET.dates(BENCHMARK)]
    assert list(series) == dates
    assert list(series.values()) == MARKET.column(BENCHMARK, "adj_close").tolist()


def test_file_contents(file: BaselinesFile) -> None:
    assert file.schema_version == 1
    assert file.generated_at == NOW
    assert file.git_sha == SHA
    assert file.data_hash == DATA_HASH
    assert file.period == (START, END)
    assert file.config == SimulationConfig(**CONFIG.model_dump())
    ids = [b.strategy_id for b in file.baselines]
    assert ids == sorted(ids)
    assert "random_s42" in ids
    assert set(file.random.metrics) == set(Metrics.model_fields)
    assert all(len(values) == 5 for values in file.random.metrics.values())
    # Contrat §8 : le fichier relu depuis son JSON est identique.
    assert BaselinesFile.model_validate_json(file.model_dump_json()) == file


def test_percentiles_equal_numpy(file: BaselinesFile) -> None:
    for name, values in file.random.metrics.items():
        known = [v for v in values if v is not None]
        summary = file.random.percentiles[name]
        if not known:
            assert summary.p50 is None
            continue
        expected = np.percentile(np.array(known), [5, 25, 50, 75, 95], method="linear")
        actual = [summary.p5, summary.p25, summary.p50, summary.p75, summary.p95]
        assert actual == [float(x) for x in expected], name


def test_two_calls_identical(file: BaselinesFile) -> None:
    assert _reference().model_dump_json() == file.model_dump_json()


def test_run_exception_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    real_run = reference.engine.run

    def failing(strategy, *args, **kwargs):  # type: ignore[no-untyped-def]
        if strategy.id == "random_s3":
            raise RuntimeError("panne simulée")
        return real_run(strategy, *args, **kwargs)

    monkeypatch.setattr(reference.engine, "run", failing)

    with pytest.raises(RuntimeError, match="panne simulée"):
        _reference()
