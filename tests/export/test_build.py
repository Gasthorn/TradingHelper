"""Tests de la construction pure des fichiers d'export (F08 — R6, R9 à R12, R14, R15)."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import BaseModel

from export_m3_fixture import sample_m3_export_files
from model_fixtures import baselines_data, card_data
from paper_fixtures import entry as strategy_entry
from synthetic import sample_export_files
from tradinghelper.backtest.metrics import compute, drawdown_series
from tradinghelper.backtest.ranking import random_percentile
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import UniverseConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.export.build import (
    MONEY_DECIMALS,
    PRICE_DECIMALS,
    RATIO_DECIMALS,
    RETURN_WINDOW_DAYS,
    RSI_DECIMALS,
    StrategyInfo,
    SymbolMeta,
    build_health,
    build_manifest,
    build_models,
    build_overview,
    build_portfolio,
    build_ticker,
    collect_markers,
    compute_data_as_of,
    digest,
    enrich_signals,
    render,
    return_30d,
    rounded,
    strategy_infos,
    symbol_metas,
)
from tradinghelper.features.indicators import bollinger, rsi_wilder, sma
from tradinghelper.schemas import (
    HEALTH_RUNS,
    MAX_EXPORT_EVENTS,
    MAX_EXPORT_TRADES,
    MAX_QUALITY_WARNINGS,
    PRICE_COLUMNS,
    SPARK_LENGTH,
    BaselinesFile,
    ExportMarker,
    HealthFile,
    HealthRun,
    HealthValidate,
    ManifestFile,
    Metrics,
    ModelCard,
    ModelsFile,
    PortfolioExportFile,
    PortfolioFile,
    PricesFile,
    Registry,
    RunReport,
    SignalsFile,
    TickerSeries,
)

# --- Rendu, empreinte, arrondi (T9) ------------------------------------------------------------


class _Sample(BaseModel):
    label: str
    value: float
    day: date
    items: list[int]


def test_decimal_grid_matches_spec() -> None:
    """Grille d'arrondi des Définitions de la spec (R14)."""
    assert (PRICE_DECIMALS, RSI_DECIMALS, RATIO_DECIMALS, MONEY_DECIMALS) == (4, 2, 4, 2)


def test_render_is_minified_utf8() -> None:
    sample = _Sample(label="Société générale", value=1.5, day=date(2026, 11, 23), items=[1, 2])

    content = render(sample)

    expected = '{"label":"Société générale","value":1.5,"day":"2026-11-23","items":[1,2]}'
    assert content == expected.encode("utf-8")


def test_render_refuses_nan() -> None:
    """Seconde barrière (R8, R14) : un NaN qui aurait échappé au modèle ne s'écrit jamais."""
    with pytest.raises(ValueError, match="JSON"):
        render(_Sample(label="x", value=math.nan, day=date(2026, 11, 23), items=[]))


def test_render_uses_json_aliases() -> None:
    run = HealthRun(
        session_date=date(2026, 11, 23),
        ingest=None,
        validate_=HealthValidate(exit_code=0, violations=0, warnings=2),
        paper=None,
    )

    payload = json.loads(render(run))

    assert payload["validate"] == {"exit_code": 0, "violations": 0, "warnings": 2}
    assert "validate_" not in payload


def test_render_is_deterministic() -> None:
    sample = _Sample(label="a", value=0.1, day=date(2026, 1, 2), items=[3])

    assert render(sample) == render(sample)


def test_digest_is_16_hex_of_sha256() -> None:
    content = b'{"a":1}'

    assert digest(content) == hashlib.sha256(content).hexdigest()[:16]
    assert len(digest(b"")) == 16


def test_rounded_nan_to_none() -> None:
    assert rounded(np.array([np.nan, 1.23456, np.nan]), 4) == [None, 1.2346, None]


@pytest.mark.parametrize(
    ("decimals", "values", "expected"),
    [
        (4, [0.1 + 0.2, 228.10000001, 0.123449999, 0.0987654], [0.3, 228.1, 0.1234, 0.0988]),
        (2, [61.4249, 63.875, 100.0, 0.0], [61.42, 63.88, 100.0, 0.0]),
    ],
)
def test_rounded_decimals(decimals: int, values: list[float], expected: list[float]) -> None:
    result = rounded(np.array(values), decimals)

    assert result == pytest.approx(expected)
    for value in result:
        assert value is not None
        assert round(value, decimals) == value, value


def test_rounded_returns_python_floats() -> None:
    result = rounded(np.array([1.0, np.nan]), 4)

    assert type(result[0]) is float
    assert json.dumps(result) == "[1.0, null]"


def test_rounded_empty() -> None:
    assert rounded(np.array([], dtype=np.float64), 4) == []


def test_rounded_refuses_infinity() -> None:
    with pytest.raises(ValueError, match="infini"):
        rounded(np.array([1.0, np.inf]), 4)


# --- Fiche ticker et marqueurs (T10) ------------------------------------------------------------

CAL = NyseCalendar()


def _prices(
    closes: list[float], *, symbol: str = "AAPL", first: date = date(2026, 1, 2)
) -> PricesFile:
    """Fichier de prix valide : une séance NYSE par clôture à partir de `first`, OHLC cohérents."""
    sessions = CAL.sessions(first, CAL.shift(first, len(closes) - 1)) if closes else []
    bars = []
    for i, (day, close) in enumerate(zip(sessions, closes, strict=True)):
        close = round(close, 4)
        open_ = round(close * 0.995, 4)
        high = round(max(open_, close) * 1.01, 4)
        low = round(min(open_, close) * 0.99, 4)
        bars.append((day, open_, high, low, close, round(close * 0.98, 4), 1_000_000 + i))
    return PricesFile.model_validate(
        {
            "schema_version": 1,
            "symbol": symbol,
            "currency": "USD",
            "source": "yfinance",
            "columns": list(PRICE_COLUMNS),
            "last_updated": "2026-11-23T22:41:05Z",
            "bars": bars,
        }
    )


def _closes(n: int) -> list[float]:
    """Série déterministe et non monotone (le RSI varie)."""
    return [100.0 + 10.0 * math.sin(i / 5.0) + 0.05 * i for i in range(n)]


def _signals_file(day: date, *signals: tuple[str, str, str, float | None]) -> SignalsFile:
    """Fichier de signaux ; entrées triées par `(strategy_id, symbol)` (contrat §4, F07)."""
    return SignalsFile.model_validate(
        {
            "schema_version": 1,
            "date": day.isoformat(),
            "generated_at": f"{day.isoformat()}T22:45:00Z",
            "signals": [
                {"strategy_id": strategy, "symbol": symbol, "action": action,
                 "confidence": confidence, "target_weight": 0.05, "horizon_days": 5}
                for strategy, symbol, action, confidence in sorted(signals)
            ],
        }
    )  # fmt: skip


def test_ticker_columns_and_lengths() -> None:
    """R6 : colonnes du §7, sans `adj_close` ni milieu de Bollinger, toutes de même longueur."""
    ticker = build_ticker(_prices(_closes(250)), [])

    series = ticker.series.model_dump()
    assert list(series) == list(TickerSeries.model_fields)
    assert "adj_close" not in series
    assert {len(column) for column in series.values()} == {250}
    assert ticker.symbol == "AAPL"
    assert ticker.schema_version == 1


def test_ticker_ohlcv_copied_from_bars() -> None:
    prices = _prices(_closes(30))

    series = build_ticker(prices, []).series

    assert series.date == [bar[0] for bar in prices.bars]
    assert series.open == [bar[1] for bar in prices.bars]
    assert series.high == [bar[2] for bar in prices.bars]
    assert series.low == [bar[3] for bar in prices.bars]
    assert series.close == [bar[4] for bar in prices.bars]
    assert series.volume == [bar[6] for bar in prices.bars]


def test_ticker_indicators_match_functions_and_are_rounded() -> None:
    """Indicateurs sur `close` (R7), arrondis : prix à 4 décimales, RSI à 2 (R14)."""
    prices = _prices(_closes(250))
    close = np.array([bar[4] for bar in prices.bars])

    series = build_ticker(prices, []).series

    _middle, upper, lower = bollinger(close, 20, 2.0)
    assert series.sma20 == rounded(sma(close, 20), 4)
    assert series.sma50 == rounded(sma(close, 50), 4)
    assert series.sma200 == rounded(sma(close, 200), 4)
    assert series.bb_upper == rounded(upper, 4)
    assert series.bb_lower == rounded(lower, 4)
    assert series.rsi14 == rounded(rsi_wilder(close, 14), 2)
    assert all(v is None or round(v, 2) == v for v in series.rsi14)
    assert all(v is None or round(v, 4) == v for v in series.sma20 + series.bb_upper)


def test_short_history_sma200_all_null() -> None:
    series = build_ticker(_prices(_closes(50)), []).series

    assert series.sma200 == [None] * 50
    assert series.sma20[:19] == [None] * 19
    assert series.sma20[19] is not None
    assert series.rsi14[:14] == [None] * 14


def test_single_bar_ticker() -> None:
    series = build_ticker(_prices([123.45]), []).series

    assert series.close == [123.45]
    assert series.rsi14 == [None]


def test_no_nan_in_output() -> None:
    content = render(build_ticker(_prices(_closes(220)), []))

    assert b"NaN" not in content
    assert b"Infinity" not in content
    assert b"null" in content  # warm-up


def test_ticker_carries_given_markers() -> None:
    marker = ExportMarker(date=date(2026, 1, 5), strategy_id="s", action="BUY", confidence=0.6)

    assert build_ticker(_prices(_closes(5)), [marker]).markers == [marker]


def test_markers_buy_sell_only_sorted() -> None:
    """R9 : HOLD exclus ; tri par date puis `strategy_id`, quel que soit l'ordre des fichiers."""
    nov23 = (("zeta", "AAPL", "SELL", 0.61), ("alpha", "AAPL", "BUY", 0.7))
    files = [
        _signals_file(date(2026, 11, 23), *nov23),
        _signals_file(date(2026, 11, 21), ("alpha", "AAPL", "HOLD", 0.5)),
        _signals_file(date(2026, 11, 20), ("alpha", "AAPL", "BUY", 0.67)),
    ]

    markers = collect_markers(files, {"AAPL"})["AAPL"]

    assert [(m.date, m.strategy_id, m.action) for m in markers] == [
        (date(2026, 11, 20), "alpha", "BUY"),
        (date(2026, 11, 23), "alpha", "BUY"),
        (date(2026, 11, 23), "zeta", "SELL"),
    ]
    assert markers[0].confidence == 0.67


def test_markers_ignore_unexported_symbols() -> None:
    files = [
        _signals_file(date(2026, 11, 20), ("a", "TSLA", "BUY", 0.6), ("a", "MSFT", "SELL", 0.6))
    ]

    markers = collect_markers(files, {"AAPL", "MSFT"})

    assert markers == {"AAPL": [], "MSFT": [markers["MSFT"][0]]}
    assert "TSLA" not in markers


def test_markers_date_from_file() -> None:
    (marker,) = collect_markers(
        [_signals_file(date(2026, 11, 20), ("a", "AAPL", "BUY", 0.6))], {"AAPL"}
    )["AAPL"]

    assert marker.date == date(2026, 11, 20)


def test_markers_confidence_rounded() -> None:
    (marker,) = collect_markers(
        [_signals_file(date(2026, 11, 20), ("a", "AAPL", "BUY", 0.123456))], {"AAPL"}
    )["AAPL"]

    assert marker.confidence == 0.1235


def test_marker_null_confidence() -> None:
    """F07 R17 : signal de baseline à confiance `null` → marqueur `null`, sans valeur inventée."""
    (marker,) = collect_markers(
        [_signals_file(date(2026, 11, 20), ("sma_cross", "AAPL", "BUY", None))], {"AAPL"}
    )["AAPL"]

    assert marker.confidence is None


def test_markers_without_signals() -> None:
    assert collect_markers([], {"AAPL", "SPY"}) == {"AAPL": [], "SPY": []}


# --- Accueil et `data_as_of` (T11) --------------------------------------------------------------


def test_overview_spark_60_values() -> None:
    prices = _prices(_closes(100))

    (ticker,) = build_overview({"AAPL": prices}, date(2026, 5, 27)).tickers

    assert ticker.spark == [bar[4] for bar in prices.bars[-SPARK_LENGTH:]]
    assert len(ticker.spark) == SPARK_LENGTH
    assert ticker.last_close == prices.bars[-1][4]


def test_overview_short_history_spark() -> None:
    prices = _prices(_closes(7))

    (ticker,) = build_overview({"AAPL": prices}, None).tickers

    assert ticker.spark == [bar[4] for bar in prices.bars]


def test_change_1d() -> None:
    prices = _prices([200.0, 210.5])

    (ticker,) = build_overview({"AAPL": prices}, None).tickers

    assert ticker.change_1d == 0.0525  # 210.5 / 200 - 1, arrondi à 4 décimales (R14)


def test_change_1d_rounded() -> None:
    (ticker,) = build_overview({"AAPL": _prices([3.0, 4.0])}, None).tickers

    assert ticker.change_1d == 0.3333


def test_change_1d_null_single_bar() -> None:
    (ticker,) = build_overview({"AAPL": _prices([123.45])}, None).tickers

    assert ticker.change_1d is None
    assert ticker.spark == [123.45]


def test_overview_keeps_given_symbol_order() -> None:
    prices = {
        "MSFT": _prices(_closes(3), symbol="MSFT"),
        "AAPL": _prices(_closes(3), symbol="AAPL"),
        "SPY": _prices(_closes(3), symbol="SPY"),
    }

    overview = build_overview(prices, None)

    assert [t.symbol for t in overview.tickers] == ["MSFT", "AAPL", "SPY"]


def test_overview_m1_sections_empty() -> None:
    overview = build_overview({"AAPL": _prices(_closes(3))}, date(2026, 1, 6))

    assert overview.schema_version == 1
    assert overview.data_as_of == date(2026, 1, 6)
    assert overview.leaderboard == []
    assert overview.latest_signals == []
    assert overview.kpis.best_strategy_30d is None


def test_overview_without_symbols() -> None:
    overview = build_overview({}, None)

    assert overview.tickers == []
    assert overview.data_as_of is None


def test_overview_refuses_empty_bars() -> None:
    with pytest.raises(ValueError, match="aucune barre"):
        build_overview({"AAPL": _prices([])}, None)


def test_data_as_of_is_min_last_date() -> None:
    """Définitions : date du symbole le plus en retard (vue prudente)."""
    last_dates = {"AAPL": date(2026, 11, 23), "MSFT": date(2026, 11, 19), "SPY": date(2026, 11, 23)}

    assert compute_data_as_of(last_dates) == date(2026, 11, 19)


def test_data_as_of_null_without_files() -> None:
    assert compute_data_as_of({}) is None


# --- Santé (T12) --------------------------------------------------------------------------------

S = date(2026, 11, 24)  # mardi ; S - 3 séances = jeudi 19, S - 4 séances = mercredi 18


def _ticker_result(symbol: str, status: str, *, rewritten: bool = False) -> dict[str, Any]:
    return {
        "symbol": symbol, "status": status,
        "mode": "incremental" if status != "unchanged" else None,
        "bars_added": 1 if status == "ok" else 0, "bars_revised": 0,
        "history_rewritten": rewritten, "rewrite_reason": "revision" if rewritten else None,
        "attempts": 1, "error": "HTTP 429" if status == "failed" else None,
    }  # fmt: skip


def _ingest_run(*tickers: dict[str, Any], exit_code: int = 0) -> dict[str, Any]:
    return {
        "started_at": "2026-11-24T22:31:02Z", "finished_at": "2026-11-24T22:32:10Z",
        "duration_s": 68.0, "args": {"symbols": None, "full": False, "start": None},
        "exit_code": exit_code, "tickers": list(tickers), "warnings": [],
    }  # fmt: skip


def _warning(i: int) -> dict[str, Any]:
    day = CAL.shift(S, -(i % 5))
    return {"symbol": "AAPL", "rule": "zero_volume", "start": day.isoformat(),
            "end": day.isoformat(), "value": None}  # fmt: skip


def _validate_run(*, warnings: int = 0, violations: int = 0) -> dict[str, Any]:
    return {
        "started_at": "2026-11-24T22:32:15Z", "finished_at": "2026-11-24T22:32:16Z",
        "duration_s": 0.9, "args": {"symbols": None, "all_history": False},
        "exit_code": 1 if violations else 0, "files_checked": 3,
        "violations": [
            {"symbol": "AAPL", "date": None, "rule": "schema", "detail": "x"}
        ] * violations,
        "warnings": [_warning(i) for i in range(warnings)],
    }  # fmt: skip


def _report(session: date, **sections: list[dict[str, Any]]) -> RunReport:
    return RunReport.model_validate(
        {"schema_version": 1, "session_date": session.isoformat(), **sections}
    )


def _health(
    last_dates: dict[str, date],
    reports: list[RunReport] | None = None,
    targets: tuple[str, ...] = ("AAPL", "MSFT", "SPY"),
) -> HealthFile:
    return build_health(targets, last_dates, reports or [], session=S, calendar=CAL)


def test_health_last_session_is_s() -> None:
    health = _health({"AAPL": S})

    assert health.last_session == S
    assert health.schema_version == 1


def test_health_tickers_follow_targets_order() -> None:
    health = _health({"AAPL": S, "MSFT": S, "SPY": S}, targets=("SPY", "MSFT", "AAPL"))

    assert [t.symbol for t in health.tickers] == ["SPY", "MSFT", "AAPL"]


def test_health_missing_file_ticker() -> None:
    """R12 : sans fichier, `last_date` et `sessions_behind` nuls, `stale: true`."""
    health = _health({"AAPL": S, "SPY": S})

    msft = next(t for t in health.tickers if t.symbol == "MSFT")
    assert (msft.last_date, msft.sessions_behind, msft.stale) == (None, None, True)


def test_health_up_to_date_ticker() -> None:
    aapl = _health({"AAPL": S}).tickers[0]

    assert (aapl.last_date, aapl.sessions_behind, aapl.stale) == (S, 0, False)


def test_health_sessions_behind_skips_holiday() -> None:
    """Thanksgiving (26/11) n'est pas une séance ; la demi-séance du 27/11 en est une."""
    friday = date(2026, 11, 27)
    health = build_health(("AAPL",), {"AAPL": date(2026, 11, 25)}, [], session=friday, calendar=CAL)

    assert health.tickers[0].sessions_behind == 1
    assert health.tickers[0].stale is False


@pytest.mark.parametrize(
    ("last_date", "behind", "stale"),
    [(date(2026, 11, 19), 3, False), (date(2026, 11, 18), 4, True)],
    ids=["S-3→false", "S-4→true"],
)
def test_health_stale_boundary(last_date: date, behind: int, stale: bool) -> None:
    """Même définition que F02 : `stale` si `last_date < S - 3 séances`."""
    aapl = _health({"AAPL": last_date}).tickers[0]

    assert (aapl.sessions_behind, aapl.stale) == (behind, stale)


def test_health_keeps_10_most_recent_runs_sorted() -> None:
    sessions = [CAL.shift(S, -i) for i in range(12)]
    reports = [_report(day, ingest=[_ingest_run()]) for day in reversed(sessions)]

    health = _health({"AAPL": S}, reports)

    assert [run.session_date for run in health.runs] == sessions[:HEALTH_RUNS]


def test_health_summarises_last_execution_of_each_section() -> None:
    first = _ingest_run(_ticker_result("AAPL", "failed"), exit_code=1)
    last = _ingest_run(
        _ticker_result("AAPL", "ok"),
        _ticker_result("MSFT", "unchanged"),
        _ticker_result("SPY", "failed"),
    )

    (run,) = _health({"AAPL": S}, [_report(S, ingest=[first, last])]).runs

    assert run.ingest is not None
    assert (run.ingest.exit_code, run.ingest.ok, run.ingest.unchanged, run.ingest.failed) == (
        0, 1, 1, 1,
    )  # fmt: skip
    assert run.validate_ is None


def test_health_summarises_validate_section() -> None:
    report = _report(S, validate=[_validate_run(violations=1), _validate_run(warnings=2)])

    (run,) = _health({"AAPL": S}, [report]).runs

    assert run.ingest is None
    assert run.validate_ is not None
    assert (run.validate_.exit_code, run.validate_.violations, run.validate_.warnings) == (0, 0, 2)


def test_health_history_rewritten_symbols() -> None:
    ingest = _ingest_run(
        _ticker_result("AAPL", "ok", rewritten=True),
        _ticker_result("MSFT", "ok"),
        _ticker_result("SPY", "ok", rewritten=True),
    )

    (run,) = _health({"AAPL": S}, [_report(S, ingest=[ingest])]).runs

    assert run.ingest is not None
    assert run.ingest.history_rewritten == ["AAPL", "SPY"]


def test_health_quality_warnings_from_latest_validate() -> None:
    """Le rapport le plus récent sans section `validate` est sauté."""
    reports = [
        _report(CAL.shift(S, -1), validate=[_validate_run(warnings=1), _validate_run(warnings=3)]),
        _report(S, ingest=[_ingest_run()]),
        _report(CAL.shift(S, -2), validate=[_validate_run(warnings=5)]),
    ]

    health = _health({"AAPL": S}, reports)

    assert len(health.quality_warnings) == 3
    assert health.quality_warnings_truncated == 0


def test_health_quality_warnings_truncated_at_100() -> None:
    health = _health({"AAPL": S}, [_report(S, validate=[_validate_run(warnings=150)])])

    assert len(health.quality_warnings) == MAX_QUALITY_WARNINGS
    assert health.quality_warnings_truncated == 50


def test_health_without_reports() -> None:
    health = _health({"AAPL": S})

    assert health.runs == []
    assert health.quality_warnings == []
    assert health.quality_warnings_truncated == 0


# --- Manifest (T13) -----------------------------------------------------------------------------

GENERATED_AT = datetime(2026, 11, 24, 22, 50, 12, tzinfo=UTC)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"


def _universe(benchmark: str = "SPY") -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": benchmark,
            "tickers": [
                {"symbol": "MSFT", "name": "Microsoft", "sector": "Tech", "start": "2010-01-01"},
                {"symbol": "AAPL", "name": "Apple Inc.", "sector": "Tech", "start": "2010-01-01"},
            ],
        }
    )


def _all_prices() -> dict[str, PricesFile]:
    return {
        "MSFT": _prices(_closes(3), symbol="MSFT", first=date(2026, 1, 5)),
        "AAPL": _prices(_closes(4), symbol="AAPL"),
        "SPY": _prices(_closes(2), symbol="SPY"),
    }


FILES = {
    "tickers/AAPL.json": b'{"a":1}',
    "health.json": b'{"h":2}',
    "overview.json": b"{}",
}


def _manifest(
    universe: UniverseConfig | None = None,
    prices: dict[str, PricesFile] | None = None,
    files: dict[str, bytes] | None = None,
) -> ManifestFile:
    return build_manifest(
        universe or _universe(),
        _all_prices() if prices is None else prices,
        FILES if files is None else files,
        generated_at=GENERATED_AT,
        git_sha=SHA,
        data_as_of=date(2026, 1, 5),
    )


def test_manifest_hashes_match_files() -> None:
    manifest = _manifest()

    for entry in manifest.files:
        assert entry.sha256 == digest(FILES[entry.path])
        assert entry.bytes == len(FILES[entry.path])


def test_manifest_files_sorted() -> None:
    paths = [entry.path for entry in _manifest().files]

    assert paths == ["health.json", "overview.json", "tickers/AAPL.json"]


def test_manifest_excludes_itself() -> None:
    """Le manifest ne figure pas dans sa propre liste (R11)."""
    with pytest.raises(ValueError, match="manifest"):
        _manifest(files={**FILES, "manifest.json": b"{}"})


def test_manifest_tickers_order_and_dates() -> None:
    """Ordre de `universe_targets` (tickers puis benchmark), dates des barres."""
    prices = _all_prices()

    tickers = _manifest(prices=prices).tickers

    assert [t.symbol for t in tickers] == ["MSFT", "AAPL", "SPY"]
    for ticker in tickers:
        bars = prices[ticker.symbol].bars
        assert (ticker.first_date, ticker.last_date) == (bars[0][0], bars[-1][0])


def test_manifest_skips_symbols_without_prices() -> None:
    prices = _all_prices()
    del prices["MSFT"]

    assert [t.symbol for t in _manifest(prices=prices).tickers] == ["AAPL", "SPY"]


def test_benchmark_meta_name_symbol_sector_null() -> None:
    spy = _manifest().tickers[-1]

    assert (spy.symbol, spy.name, spy.sector, spy.benchmark) == ("SPY", "SPY", None, True)
    assert all(not t.benchmark for t in _manifest().tickers[:-1])


def test_benchmark_also_in_universe_keeps_name() -> None:
    universe = _universe(benchmark="AAPL")
    prices = _all_prices()
    del prices["SPY"]

    tickers = _manifest(universe=universe, prices=prices).tickers

    aapl = next(t for t in tickers if t.symbol == "AAPL")
    assert (aapl.name, aapl.sector, aapl.benchmark) == ("Apple Inc.", "Tech", True)
    assert len(tickers) == 2


def test_symbol_metas_follow_universe_targets() -> None:
    metas = symbol_metas(_universe())

    assert metas == [
        SymbolMeta("MSFT", "Microsoft", "Tech", benchmark=False),
        SymbolMeta("AAPL", "Apple Inc.", "Tech", benchmark=False),
        SymbolMeta("SPY", "SPY", None, benchmark=True),
    ]


def test_manifest_strategies_empty_in_m1() -> None:
    assert _manifest().strategies == []


def test_manifest_generated_at_and_git_sha_passthrough() -> None:
    manifest = _manifest()

    assert manifest.generated_at == GENERATED_AT
    assert manifest.git_sha == SHA
    assert manifest.data_as_of == date(2026, 1, 5)
    assert (manifest.currency, manifest.benchmark) == ("USD", "SPY")


def test_manifest_without_git_sha() -> None:
    manifest = build_manifest(
        _universe(), {}, {}, generated_at=GENERATED_AT, git_sha=None, data_as_of=None
    )

    assert (manifest.git_sha, manifest.tickers, manifest.files) == (None, [], [])


# --- Grille d'arrondi sur un export complet (T18) ------------------------------------------------

#: Clés dont les flottants ont 2 décimales ; tous les autres flottants d'un export M1 en ont 4
#: (prix, indicateurs de prix, ratios, confiances ; aucun montant monétaire avant M3).
TWO_DECIMAL_KEYS = frozenset({"rsi14"})


def _floats(node: Any, key: str = "") -> Iterator[tuple[str, float]]:
    """(clé parente, valeur) pour chaque flottant d'un document JSON."""
    if isinstance(node, dict):
        for child_key, child in node.items():
            yield from _floats(child, child_key)
    elif isinstance(node, list):
        for item in node:
            yield from _floats(item, key)
    elif isinstance(node, float):
        yield key, node


#: Montants (M3) : equity, cash, valeur de position, capital, frais et P&L réalisé à 2 décimales.
MONEY_KEYS = frozenset({"equity", "cash", "value", "initial_capital", "fees", "realized_pnl"})


@pytest.mark.parametrize("scenario", ["m1", "m3"])
def test_rounding_grid(scenario: str) -> None:
    """R14 : chaque flottant respecte les décimales de sa catégorie (M3 : portefeuilles,
    `models.json`, leaderboard et signaux enrichis compris)."""
    files = sample_export_files() if scenario == "m1" else sample_m3_export_files()
    for path, content in files.items():
        money = path.startswith("portfolios/") or path == "overview.json"
        for key, value in _floats(json.loads(content)):
            two = key in TWO_DECIMAL_KEYS or (money and key in MONEY_KEYS)
            decimals = 2 if two else 4
            assert round(value, decimals) == value, f"{path} : {key} = {value}"


def test_low_priced_ticker_keeps_four_decimals() -> None:
    """Un cours ancien ajusté des splits vers 0,1 $ (NVDA 2010) n'est pas écrasé à 2 décimales."""
    nvda = json.loads(sample_export_files()["tickers/NVDA.json"])["series"]

    values = nvda["close"] + [v for v in nvda["sma20"] if v is not None]
    assert max(values) < 1.0
    assert any(round(v, 2) != v for v in values)
    assert all(round(v, 4) == v for v in values)


def test_schema_version_in_every_file() -> None:
    for path, content in sample_export_files().items():
        assert json.loads(content)["schema_version"] == 1, path


def test_every_file_is_minified_utf8() -> None:
    for path, content in sample_export_files().items():
        text = content.decode("utf-8")
        assert "\n" not in text, path
        assert json.dumps(json.loads(text), separators=(",", ":"), ensure_ascii=False) == text


# --- Stratégies exportées et `return_30d` (M3, T29) ---------------------------------------------

ML_ENTRY = strategy_entry("ml_classifier", id="lgbm_dir5", params={"family": "lgbm_dir5"})
CHAMPION_ID = "lgbm_dir5_20261204_ab12cd"
CANDIDATE_ID = "lgbm_dir5_20261211_0f0f0f"


def _portfolio(strategy_id: str, rows: list[tuple[date, float]]) -> PortfolioFile:
    """Portefeuille tout en cash : `equity == cash` à chaque séance."""
    return PortfolioFile.model_validate(
        {
            "schema_version": 1, "strategy_id": strategy_id,
            "inception": (rows[0][0] if rows else date(2026, 12, 4)).isoformat(),
            "initial_capital": 10000.0, "seed": None,
            "as_of": rows[-1][0].isoformat() if rows else None,
            "cash": rows[-1][1] if rows else 10000.0, "positions": [],
            "equity_curve": [[d.isoformat(), e, e] for d, e in rows],
            "trades": [], "pending_orders": [], "events": [],
        }
    )  # fmt: skip


def _one_day(strategy_id: str) -> PortfolioFile:
    return _portfolio(strategy_id, [(date(2026, 12, 4), 10000.0)])


def _registry(champion: str | None) -> Registry:
    models = [
        {"model_id": CHAMPION_ID, "session": "2026-12-04",
         "status": "champion" if champion == CHAMPION_ID else "candidate", "deleted": False,
         "promotion": {"evaluated_on": "2026-12-04", "promoted": champion == CHAMPION_ID,
                       "random_percentile": 0.91, "common_period": None, "sharpe_common": None,
                       "champion_sharpe_common": None, "refresh": False,
                       "failed": [] if champion == CHAMPION_ID else ["excess_vs_buy_hold"]}},
        {"model_id": CANDIDATE_ID, "session": "2026-12-11", "status": "candidate",
         "deleted": False, "promotion": None},
    ]  # fmt: skip
    history = (
        [{"session": "2026-12-04", "family": "lgbm_dir5", "from_model_id": None,
          "to_model_id": champion}]
        if champion else []
    )  # fmt: skip
    return Registry.model_validate(
        {"schema_version": 1, "families": {"lgbm_dir5": {"champion": champion, "models": models}},
         "history": history}
    )  # fmt: skip


def _cards() -> dict[str, ModelCard]:
    return {
        CHAMPION_ID: ModelCard.model_validate(card_data(sharpe=1.25)),
        CANDIDATE_ID: ModelCard.model_validate(
            card_data(session=date(2026, 12, 11), h6="0f0f0f", sharpe=2.0)
        ),
    }


def _baselines() -> BaselinesFile:
    data = baselines_data([0.2, 0.4, 0.6, 0.8])
    sma = dict(data["baselines"][0], strategy_id="sma_cross", type="sma_cross")
    sma["metrics"] = dict(sma["metrics"], sharpe=0.5)
    data["baselines"].append(sma)
    return BaselinesFile.model_validate(data)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([(date(2026, 12, 4), 10000.0), (date(2027, 1, 2), 11000.0)], None),
        ([(date(2026, 12, 4), 10000.0), (date(2026, 12, 7), 10500.0), (date(2027, 1, 3), 11000.0)],
         0.1),
        ([(date(2026, 12, 4), 10000.0), (date(2026, 12, 11), 12500.0),
          (date(2026, 12, 14), 9000.0), (date(2027, 1, 12), 11250.0)], -0.1),
        ([], None),
    ],
    ids=["moins de 30 jours→null", "30 jours exacts", "t0 sur jour non coté", "vide→null"],
)  # fmt: skip
def test_return_30d(rows: list[tuple[date, float]], expected: float | None) -> None:
    """`t0` = dernière ligne datée au plus tard `as_of - 30 jours` (Définitions, Q10).

    2e cas : `as_of - 30 j` = 4/12 exactement. 3e cas : `as_of - 30 j` = dimanche 13/12, la ligne
    retenue est celle du vendredi 11/12."""
    curve = [(d, e, e) for d, e in rows]

    result = return_30d(curve)

    assert RETURN_WINDOW_DAYS == 30
    assert result == (None if expected is None else pytest.approx(expected))


def test_strategy_infos_kind_from_type() -> None:
    entries = [strategy_entry("buy_hold"), strategy_entry("sma_cross"), ML_ENTRY]
    portfolios = {e.id: _one_day(e.id) for e in entries}

    infos = strategy_infos(entries, portfolios, None, {}, None)

    assert [(i.strategy_id, i.kind) for i in infos] == [
        ("buy_hold", "baseline"), ("lgbm_dir5", "model"), ("sma_cross", "baseline"),
    ]  # fmt: skip


def test_strategy_infos_model_uses_champion() -> None:
    """Modèle : champion du registre (pas le candidat plus récent), Sharpe OOS de sa card,
    percentile random de sa promotion."""
    infos = strategy_infos(
        [ML_ENTRY], {"lgbm_dir5": _one_day("lgbm_dir5")}, _registry(CHAMPION_ID), _cards(), None
    )

    assert infos == [StrategyInfo("lgbm_dir5", "model", CHAMPION_ID, 1.25, 0.91)]


def test_ml_without_champion_has_null_model() -> None:
    infos = strategy_infos(
        [ML_ENTRY], {"lgbm_dir5": _one_day("lgbm_dir5")}, _registry(None), _cards(), _baselines()
    )

    assert infos == [StrategyInfo("lgbm_dir5", "model", None, None, None)]


def test_baseline_info_from_reference() -> None:
    """Baseline : Sharpe de `baselines.json`, percentile par `backtest.ranking` (P3, P8)."""
    entries = [strategy_entry("buy_hold"), strategy_entry("sma_cross")]
    portfolios = {e.id: _one_day(e.id) for e in entries}

    infos = strategy_infos(entries, portfolios, None, {}, _baselines())

    distribution = [0.2, 0.4, 0.6, 0.8]
    assert infos == [
        StrategyInfo("buy_hold", "baseline", None, 0.1, random_percentile(0.1, distribution)),
        StrategyInfo("sma_cross", "baseline", None, 0.5, random_percentile(0.5, distribution)),
    ]
    assert infos[1].random_percentile == 0.5


def test_baseline_info_null_without_reference() -> None:
    """Sans `baselines.json`, ou baseline absente du fichier : `sharpe_oos` et percentile nuls."""
    entries = [strategy_entry("buy_hold"), strategy_entry("random_trader")]
    portfolios = {e.id: _one_day(e.id) for e in entries}

    assert strategy_infos(entries, portfolios, None, {}, None) == [
        StrategyInfo("buy_hold", "baseline", None, None, None),
        StrategyInfo("random_s42", "baseline", None, None, None),
    ]
    with_reference = strategy_infos(entries, portfolios, None, {}, _baselines())
    assert with_reference[1] == StrategyInfo("random_s42", "baseline", None, None, None)


def test_orphan_portfolio_ignored() -> None:
    """Portefeuille sans entrée de config (stratégie retirée) : non exporté (Q15) ; entrée sans
    portefeuille : non exportée non plus."""
    portfolios = {"buy_hold": _one_day("buy_hold"), "old_strategy": _one_day("old_strategy")}

    entries = [strategy_entry("buy_hold"), strategy_entry("sma_cross")]

    infos = strategy_infos(entries, portfolios, None, {}, None)

    assert [i.strategy_id for i in infos] == ["buy_hold"]


def test_inactive_configured_strategy_kept() -> None:
    inactive = strategy_entry("sma_cross", active=False)

    infos = strategy_infos([inactive], {"sma_cross": _one_day("sma_cross")}, None, {}, None)

    assert [i.strategy_id for i in infos] == ["sma_cross"]


# --- `portfolios/{strategy_id}.json` : colonnes, positions, métriques (M3, T30) -----------------

DAYS_M3 = [
    date(2026, 12, 1),
    date(2026, 12, 2),
    date(2026, 12, 3),
    date(2026, 12, 4),
    date(2026, 12, 7),
]
BENCH_M3 = dict(zip(DAYS_M3, [600.0, 603.1, 598.7, 606.2, 610.4], strict=True))
REFERENCE_M3 = [(d, e, 0.0) for d, e in zip(DAYS_M3, [10000.0, 10021.5, 9980.2, 10044.7, 10071.3],
                                            strict=True)]  # fmt: skip
SWITCH_INFO = StrategyInfo("lgbm_dir5", "model", CHAMPION_ID, 1.25, 0.91)


def _traded_portfolio() -> PortfolioFile:
    """Achat de 10 AAA le 2/12, vente de 5 le 4/12, 5 AAA détenus à 120 au 7/12 ;
    `model_switch` le 1/12, ordre en attente décidé le 7/12."""
    return PortfolioFile.model_validate(
        {
            "schema_version": 1, "strategy_id": "lgbm_dir5", "inception": "2026-12-01",
            "initial_capital": 10000.0, "seed": 42, "as_of": "2026-12-07", "cash": 9548.0,
            "positions": [{"symbol": "AAA", "qty": 5, "avg_cost": 100.0, "last_close": 120.0}],
            "equity_curve": [
                ["2026-12-01", 10000.0, 10000.0], ["2026-12-02", 10010.0, 8999.0],
                ["2026-12-03", 9950.0, 8999.0], ["2026-12-04", 10100.0, 9548.0],
                ["2026-12-07", 10148.0, 9548.0],
            ],
            "trades": [
                {"date": "2026-12-02", "symbol": "AAA", "side": "BUY", "qty": 10, "price": 100.0,
                 "fees": 1.0, "reason": "signal p=0.67", "realized_pnl": None},
                {"date": "2026-12-04", "symbol": "AAA", "side": "SELL", "qty": 5, "price": 110.0,
                 "fees": 1.0, "reason": "signal p=0.38", "realized_pnl": 49.0},
            ],
            "pending_orders": [{"decided_on": "2026-12-07", "symbol": "AAA", "side": "SELL",
                                "qty": 5, "reason": "signal p=0.41"}],
            "events": [{"date": "2026-12-01", "type": "model_switch", "symbol": None,
                        "value": None, "from_model_id": None, "to_model_id": CHAMPION_ID}],
        }
    )  # fmt: skip


def _expected_metrics(file: PortfolioFile, reference: Any, rf: float) -> Metrics:
    trades = PortfolioState.from_file(file).trades
    return compute(file.equity_curve, trades, BENCH_M3, reference, rf)


def test_portfolio_metrics_equal_backtest_metrics() -> None:
    """R17 : métriques live = `metrics.compute` sur la même courbe, les mêmes trades, le même
    benchmark, la même référence et le même `rf`, arrondies à 4 décimales (P2)."""
    file = _traded_portfolio()

    exported = build_portfolio(
        file, SWITCH_INFO, benchmark=BENCH_M3, reference=REFERENCE_M3, rf=0.02
    )

    expected = _expected_metrics(file, REFERENCE_M3, 0.02)
    for name, value in expected.model_dump().items():
        got = getattr(exported.metrics, name)
        if value is None or name == "max_drawdown_duration":
            assert got == value, name
        else:
            assert got == round(value, RATIO_DECIMALS), name
    assert exported.metrics.excess_vs_buy_hold is not None
    assert exported.metrics.hit_rate == 1.0


def test_portfolio_without_buy_hold_reference() -> None:
    exported = build_portfolio(
        _traded_portfolio(), SWITCH_INFO, benchmark=BENCH_M3, reference=None, rf=0.0
    )

    assert exported.metrics.excess_vs_buy_hold is None
    assert exported.metrics.sharpe is not None


def test_portfolio_drawdown_equals_metrics_series() -> None:
    file = _traded_portfolio()

    exported = build_portfolio(file, SWITCH_INFO, benchmark=BENCH_M3, reference=None, rf=0.0)

    equity = np.array([row[1] for row in file.equity_curve], dtype=np.float64)
    assert exported.equity.date == DAYS_M3
    assert exported.equity.equity == [10000.0, 10010.0, 9950.0, 10100.0, 10148.0]
    assert exported.equity.drawdown == [
        round(x, RATIO_DECIMALS) + 0.0 for x in drawdown_series(equity).tolist()
    ]
    assert exported.equity.drawdown[2] == round(9950 / 10010 - 1, 4)
    assert min(exported.equity.drawdown) == exported.metrics.max_drawdown


def test_portfolio_header_and_passthrough() -> None:
    """Identité, modèle de la stratégie (champion), ordres en attente et événements recopiés."""
    exported = build_portfolio(
        _traded_portfolio(), SWITCH_INFO, benchmark=BENCH_M3, reference=None, rf=0.0
    )

    assert (exported.strategy_id, exported.kind, exported.model_id) == (
        "lgbm_dir5", "model", CHAMPION_ID,
    )  # fmt: skip
    assert (exported.inception, exported.as_of, exported.cash) == (
        date(2026, 12, 1), date(2026, 12, 7), 9548.0,
    )  # fmt: skip
    assert [t.side for t in exported.trades] == ["BUY", "SELL"]
    assert exported.trades_total == 2
    assert exported.pending_orders[0].reason == "signal p=0.41"
    assert exported.events[0].to_model_id == CHAMPION_ID
    assert exported.events_total == 1


def test_position_weights_and_cash_sum_to_one() -> None:
    exported = build_portfolio(
        _traded_portfolio(), SWITCH_INFO, benchmark=BENCH_M3, reference=None, rf=0.0
    )

    position = exported.positions[0]
    assert (position.value, position.weight) == (600.0, round(600 / 10148, 4))
    total = sum(p.weight for p in exported.positions) + exported.cash / exported.equity.equity[-1]
    assert total == pytest.approx(1.0, abs=1e-4)


def test_empty_portfolio_exports_empty_columns() -> None:
    """Portefeuille créé sans séance simulée : `as_of` nul, colonnes vides, métriques nulles."""
    exported = build_portfolio(
        _portfolio("buy_hold", []), StrategyInfo("buy_hold", "baseline", None, None, None),
        benchmark=BENCH_M3, reference=None, rf=0.0,
    )  # fmt: skip

    assert exported.as_of is None
    assert (exported.equity.date, exported.equity.equity, exported.equity.drawdown) == ([], [], [])
    assert exported.metrics == Metrics()
    assert (exported.trades_total, exported.events_total) == (0, 0)


def test_portfolio_rounding_grid() -> None:
    """Prix 4 décimales, montants 2, ratios 4, quantités entières ; jamais `-0.0` (R14)."""
    file = PortfolioFile.model_validate(
        {
            "schema_version": 1, "strategy_id": "sma_cross", "inception": "2026-12-01",
            "initial_capital": 10000.0, "seed": None, "as_of": "2026-12-02", "cash": 9000.004,
            "positions": [{"symbol": "AAA", "qty": 3, "avg_cost": 100.123456,
                           "last_close": 333.333333}],
            "equity_curve": [["2026-12-01", 10000.0, 10000.0],
                             ["2026-12-02", 10000.003999, 9000.004]],
            "trades": [{"date": "2026-12-02", "symbol": "AAA", "side": "BUY", "qty": 3,
                        "price": 100.123456, "fees": 1.004, "reason": "sma", "realized_pnl": None}],
            "pending_orders": [], "events": [],
        }
    )  # fmt: skip

    exported = build_portfolio(
        file, StrategyInfo("sma_cross", "baseline", None, 0.5, 0.5),
        benchmark=BENCH_M3, reference=None, rf=0.0,
    )  # fmt: skip

    assert exported.cash == 9000.0
    assert exported.equity.equity == [10000.0, 10000.0]
    assert exported.equity.drawdown == [0.0, 0.0]
    assert all(math.copysign(1.0, x) == 1.0 for x in exported.equity.drawdown)
    position = exported.positions[0]
    assert (position.avg_cost, position.last_close) == (100.1235, 333.3333)
    assert (position.value, position.weight) == (1000.0, 0.1)
    assert (exported.trades[0].price, exported.trades[0].fees) == (100.1235, 1.0)
    PortfolioExportFile.model_validate_json(render(exported))


def test_export_computes_no_metric() -> None:
    """P2 : aucune statistique calculée dans `export/build.py` ; métriques, drawdown et
    percentiles viennent de `backtest.metrics` et `backtest.ranking`."""
    import tradinghelper.export.build as module

    source = Path(module.__file__).read_text(encoding="utf-8")

    for forbidden in ("np.std", "np.mean", "np.percentile", "maximum.accumulate", "np.cov"):
        assert forbidden not in source, forbidden
    assert "drawdown_series(" in source
    assert "compute(" in source


# --- Troncatures des trades et des événements (M3, T31) ------------------------------------------

LONG_DAYS = [date(2026, 1, 1) + timedelta(days=i) for i in range(200)]


def _long_portfolio(n_trades: int, n_switches: int, n_dividends: int) -> PortfolioFile:
    """Portefeuille en cash de 200 jours : `n_trades` achats (un `reason` numéroté chacun),
    `n_switches` `model_switch` en tête puis `n_dividends` dividendes, dans l'ordre des dates."""
    trades = [
        {"date": LONG_DAYS[i % 200].isoformat(), "symbol": "AAA", "side": "BUY", "qty": 1,
         "price": 100.0, "fees": 1.0, "reason": f"t{i}", "realized_pnl": None}
        for i in range(n_trades)
    ]  # fmt: skip
    trades.sort(key=lambda trade: trade["date"])
    switches = [
        {"date": LONG_DAYS[i].isoformat(), "type": "model_switch", "symbol": None, "value": None,
         "from_model_id": None if i == 0 else CHAMPION_ID, "to_model_id": CHAMPION_ID}
        for i in range(n_switches)
    ]  # fmt: skip
    dividends = [
        {"date": LONG_DAYS[10 + i].isoformat(), "type": "dividend", "symbol": "AAA",
         "value": float(i + 1), "from_model_id": None, "to_model_id": None}
        for i in range(n_dividends)
    ]  # fmt: skip
    data = _portfolio("lgbm_dir5", [(d, 10000.0) for d in LONG_DAYS]).model_dump(mode="json")
    data.update(trades=trades, events=[*switches, *dividends])
    return PortfolioFile.model_validate(data)


def _export_long(file: PortfolioFile) -> PortfolioExportFile:
    return build_portfolio(file, SWITCH_INFO, benchmark={}, reference=None, rf=0.0)


def test_trades_truncated_to_250_most_recent() -> None:
    """R17, Q12 : les 250 trades les plus récents, dans l'ordre du fichier ; total conservé."""
    file = _long_portfolio(300, 0, 0)

    exported = _export_long(file)

    assert MAX_EXPORT_TRADES == 250
    assert exported.trades_total == 300
    assert [t.reason for t in exported.trades] == [t.reason for t in file.trades[-250:]]


def test_events_keep_all_model_switch() -> None:
    """Tous les `model_switch` (même anciens) et les 100 autres événements les plus récents,
    dans l'ordre du fichier ; `events_total` = nombre total."""
    file = _long_portfolio(0, 3, 150)

    exported = _export_long(file)

    assert MAX_EXPORT_EVENTS == 100
    assert exported.events_total == 153
    assert [e.type for e in exported.events[:3]] == ["model_switch"] * 3
    assert [e.value for e in exported.events[3:]] == [float(i) for i in range(51, 151)]
    assert len(exported.events) == 103


def test_no_truncation_below_limits() -> None:
    file = _long_portfolio(250, 2, 100)

    exported = _export_long(file)

    assert (len(exported.trades), exported.trades_total) == (250, 250)
    assert (len(exported.events), exported.events_total) == (102, 102)


# --- `models.json` (M3, T32) ----------------------------------------------------------------------

OLD_ID = "lgbm_dir5_20261120_000001"
ALPHA_ID = "alpha_cls_20261204_aaaaaa"
BASELINE_IDS = ["buy_hold", "buy_hold_spy", "random_s42", "sma_cross"]
BASELINE_TYPES = {"buy_hold": "buy_hold", "buy_hold_spy": "buy_hold_spy",
                  "random_s42": "random_trader", "sma_cross": "sma_cross"}  # fmt: skip


def _full_baselines() -> BaselinesFile:
    """Les 4 baselines de la config ; distribution des Sharpe random 0,2 / 0,4 / 0,6 / 0,8."""
    data = baselines_data([0.2, 0.4, 0.6, 0.8])
    template = data["baselines"][0]
    data["baselines"] = [
        dict(template, strategy_id=sid, type=BASELINE_TYPES[sid],
             seed=42 if sid == "random_s42" else None,
             metrics=dict(template["metrics"], sharpe=sharpe, cagr=0.123456789))
        for sid, sharpe in zip(BASELINE_IDS, [0.7, 0.9, 0.4, 0.5], strict=True)
    ]  # fmt: skip
    return BaselinesFile.model_validate(data)


def _models_registry() -> tuple[Registry, dict[str, ModelCard]]:
    """`lgbm_dir5` : ancien modèle supprimé (rétention), champion du 4/12, candidat du 11/12 ;
    `alpha_cls` : un candidat sans évaluation. Cards des modèles non supprimés seulement."""
    promotion = _registry(CHAMPION_ID).model_dump(mode="json")["families"]["lgbm_dir5"]["models"][
        0
    ]["promotion"]
    registry = Registry.model_validate(
        {
            "schema_version": 1,
            "families": {
                "lgbm_dir5": {"champion": CHAMPION_ID, "models": [
                    {"model_id": OLD_ID, "session": "2026-11-20", "status": "retired",
                     "deleted": True, "promotion": None},
                    {"model_id": CHAMPION_ID, "session": "2026-12-04", "status": "champion",
                     "deleted": False, "promotion": promotion},
                    {"model_id": CANDIDATE_ID, "session": "2026-12-11", "status": "candidate",
                     "deleted": False, "promotion": None},
                ]},
                "alpha_cls": {"champion": None, "models": [
                    {"model_id": ALPHA_ID, "session": "2026-12-04", "status": "candidate",
                     "deleted": False, "promotion": None},
                ]},
            },
            "history": [{"session": "2026-12-04", "family": "lgbm_dir5", "from_model_id": None,
                         "to_model_id": CHAMPION_ID}],
        }
    )  # fmt: skip
    cards = {
        **_cards(),
        ALPHA_ID: ModelCard.model_validate(card_data(family="alpha_cls", h6="aaaaaa")),
    }
    return registry, cards


def test_models_contains_cards_distribution_and_calibration() -> None:
    """R18 : model cards (§5), statut et promotion du registre, percentiles random, calibration."""
    registry, cards = _models_registry()

    models = build_models(registry, cards, _full_baselines())

    family = next(f for f in models.families if f.family == "lgbm_dir5")
    assert family.champion == CHAMPION_ID
    champion = next(m for m in family.models if m.card.model_id == CHAMPION_ID)
    assert champion.status == "champion"
    assert champion.promotion is not None
    assert champion.promotion.random_percentile == 0.91
    assert champion.card.metrics_oos.calibration == cards[CHAMPION_ID].metrics_oos.calibration
    assert champion.card.features == cards[CHAMPION_ID].features
    assert models.ranking_metric == "sharpe"
    assert models.reference is not None
    assert models.reference.random.percentiles["sharpe"].p50 == 0.5


def test_models_reference_has_all_baselines() -> None:
    """P3 : toutes les baselines de `baselines.json`, quelle que soit leur performance."""
    models = build_models(None, {}, _full_baselines())

    assert models.reference is not None
    assert [b.strategy_id for b in models.reference.baselines] == BASELINE_IDS
    assert models.reference.period == (date(2026, 7, 1), date(2026, 12, 4))
    assert models.families == []


def test_baseline_random_percentile_uses_ranking() -> None:
    models = build_models(None, {}, _full_baselines())

    assert models.reference is not None
    distribution = [0.2, 0.4, 0.6, 0.8]
    assert [b.random_percentile for b in models.reference.baselines] == [
        random_percentile(sharpe, distribution) for sharpe in (0.7, 0.9, 0.4, 0.5)
    ]


def test_models_random_percentiles_only() -> None:
    """Distribution réduite aux percentiles (boîtes à moustaches F09) : pas de valeurs par seed."""
    baselines = _full_baselines()

    models = build_models(None, {}, baselines)

    assert models.reference is not None
    random = models.reference.random
    assert (random.p_trade, random.n_seeds) == (0.1, 4)
    assert set(random.percentiles) == set(baselines.random.percentiles)
    assert "seeds" not in random.model_dump()


def test_models_skips_deleted() -> None:
    """Un modèle supprimé par la rétention (F06 R10) n'a plus de card : il n'est pas exporté."""
    registry, cards = _models_registry()

    models = build_models(registry, cards, None)

    exported = [m.card.model_id for f in models.families for m in f.models]
    assert OLD_ID not in exported
    assert sorted(exported) == sorted([ALPHA_ID, CHAMPION_ID, CANDIDATE_ID])


def test_models_sorted() -> None:
    """Familles par nom ; modèles par séance décroissante puis `model_id`."""
    registry, cards = _models_registry()

    models = build_models(registry, cards, None)

    assert [f.family for f in models.families] == ["alpha_cls", "lgbm_dir5"]
    assert [m.card.model_id for m in models.families[1].models] == [CANDIDATE_ID, CHAMPION_ID]


def test_models_rounding() -> None:
    """Métriques, ML et calibration à 4 décimales, `max_drawdown_duration` entier (R14)."""
    registry, cards = _models_registry()
    raw = card_data(sharpe=1.234567891)
    raw["metrics_oos"]["ml"]["auc"] = 0.531234567
    raw["metrics_oos"]["calibration"][0]["p_mean"] = 0.441234567
    cards[CHAMPION_ID] = ModelCard.model_validate(raw)

    models = build_models(registry, cards, _full_baselines())

    card = next(m.card for m in models.families[1].models if m.card.model_id == CHAMPION_ID)
    assert card.metrics_oos.financial.sharpe == 1.2346
    assert card.metrics_oos.financial.max_drawdown_duration == 12
    assert card.metrics_oos.ml.auc == 0.5312
    assert card.metrics_oos.ml.n_predictions == 20
    assert card.metrics_oos.calibration[0].p_mean == 0.4412
    assert models.reference is not None
    assert models.reference.baselines[0].metrics.cagr == 0.1235
    ModelsFile.model_validate_json(render(models))


def test_models_empty_without_sources() -> None:
    """Q13 : toujours produit ; sans registre ni `baselines.json`, sections vides."""
    models = build_models(None, {}, None)

    assert (models.reference, models.families) == (None, [])
    assert json.loads(render(models)) == {
        "schema_version": 1, "ranking_metric": "sharpe", "reference": None, "families": [],
    }  # fmt: skip


# --- Accueil et manifest M3 : leaderboard, KPI, signaux enrichis (T33) --------------------------


def _latest() -> SignalsFile:
    """Signal ML du champion, signal ML d'un modèle supprimé, HOLD de baseline."""
    return SignalsFile.model_validate(
        {
            "schema_version": 1, "date": "2026-12-04", "generated_at": "2026-12-04T22:45:00Z",
            "signals": [
                {"strategy_id": "lgbm_dir5", "symbol": "AAPL", "action": "BUY",
                 "confidence": 0.671234, "target_weight": 0.08, "horizon_days": 5,
                 "model_id": CHAMPION_ID,
                 "explanation": [{"feature": "rsi_14", "contribution": 0.123456}]},
                {"strategy_id": "lgbm_dir5", "symbol": "MSFT", "action": "HOLD",
                 "confidence": 0.5, "target_weight": 0.0, "horizon_days": 5,
                 "model_id": OLD_ID, "explanation": None},
                {"strategy_id": "sma_cross", "symbol": "AAPL", "action": "HOLD",
                 "confidence": None, "target_weight": 0.25, "horizon_days": None,
                 "model_id": None, "explanation": None},
            ],
        }
    )  # fmt: skip


def _m3_infos_and_portfolios() -> tuple[list[StrategyInfo], dict[str, PortfolioFile]]:
    """Les 4 baselines et `lgbm_dir5` ; `buy_hold_spy` sans séance, `sma_cross` en tête sur
    30 jours, `buy_hold` à égalité avec `random_s42`."""
    start, as_of = date(2026, 12, 4), date(2027, 1, 5)
    portfolios = {
        "buy_hold": _portfolio("buy_hold", [(start, 10000.0), (as_of, 10500.0)]),
        "buy_hold_spy": _portfolio("buy_hold_spy", []),
        "lgbm_dir5": _portfolio("lgbm_dir5", [(start, 10000.0), (as_of, 10000.0)]),
        "random_s42": _portfolio("random_s42", [(start, 10000.0), (as_of, 10500.0)]),
        "sma_cross": _portfolio("sma_cross", [(start, 10000.0), (as_of, 10812.346)]),
    }
    entries = [
        strategy_entry(t) for t in ("buy_hold", "buy_hold_spy", "random_trader", "sma_cross")
    ]
    entries.append(ML_ENTRY)
    registry, cards = _models_registry()
    return strategy_infos(entries, portfolios, registry, cards, _full_baselines()), portfolios


def _m3_overview(latest: SignalsFile | None = None) -> Any:
    infos, portfolios = _m3_infos_and_portfolios()
    _registry_unused, cards = _models_registry()
    signals = enrich_signals(latest, cards, _full_baselines())
    prices = {"AAPL": _prices(_closes(30))}
    return build_overview(prices, None, infos=infos, portfolios=portfolios, signals=signals)


def test_leaderboard_contains_all_baselines() -> None:
    """P3 : toute baseline ayant un portefeuille figure au leaderboard, même sans séance."""
    overview = _m3_overview()

    rows = {row.strategy_id: row for row in overview.leaderboard}
    assert set(rows) == {*BASELINE_IDS, "lgbm_dir5"}
    assert {row.kind for sid, row in rows.items() if sid != "lgbm_dir5"} == {"baseline"}
    assert rows["lgbm_dir5"].kind == "model"
    assert rows["sma_cross"].sharpe_oos == 0.5
    assert rows["sma_cross"].random_percentile == 0.5
    assert (rows["lgbm_dir5"].sharpe_oos, rows["lgbm_dir5"].random_percentile) == (1.25, 0.91)


def test_leaderboard_sorted_by_strategy_id() -> None:
    overview = _m3_overview()

    assert [row.strategy_id for row in overview.leaderboard] == sorted([*BASELINE_IDS, "lgbm_dir5"])


def test_leaderboard_equity_null_before_first_session() -> None:
    rows = {row.strategy_id: row for row in _m3_overview().leaderboard}

    assert (rows["buy_hold_spy"].equity, rows["buy_hold_spy"].return_30d) == (None, None)
    assert rows["sma_cross"].equity == 10812.35  # montant, 2 décimales
    assert rows["sma_cross"].return_30d == 0.0812  # ratio, 4 décimales


def test_best_strategy_30d_tie_and_null() -> None:
    """Plus grand `return_30d`, baselines comprises ; égalité → plus petit `strategy_id` ;
    `null` si aucune stratégie n'a 30 jours."""
    assert _m3_overview().kpis.best_strategy_30d == "sma_cross"

    infos, portfolios = _m3_infos_and_portfolios()
    del portfolios["sma_cross"]
    infos = [i for i in infos if i.strategy_id != "sma_cross"]
    tie = build_overview({}, None, infos=infos, portfolios=portfolios, signals=[])
    assert tie.kpis.best_strategy_30d == "buy_hold"

    young = {sid: _one_day(sid) for sid in portfolios}
    none = build_overview({}, None, infos=infos, portfolios=young, signals=[])
    assert none.kpis.best_strategy_30d is None


def test_latest_signals_carry_model_and_perf() -> None:
    """P8 : signal ML → `model_id` du signal et Sharpe OOS de sa card ; ordre de `latest.json`."""
    _registry_unused, cards = _models_registry()

    signals = enrich_signals(_latest(), cards, _full_baselines())

    assert [(s.strategy_id, s.symbol) for s in signals] == [
        ("lgbm_dir5", "AAPL"), ("lgbm_dir5", "MSFT"), ("sma_cross", "AAPL"),
    ]  # fmt: skip
    first = signals[0]
    assert (first.model_id, first.sharpe_oos) == (CHAMPION_ID, 1.25)
    assert first.confidence == 0.6712
    assert first.explanation is not None
    assert first.explanation[0].contribution == 0.1235
    assert _m3_overview(_latest()).latest_signals == signals


def test_baseline_signal_sharpe_from_reference() -> None:
    """Q14 : signal de baseline → Sharpe de référence de `baselines.json`."""
    signals = enrich_signals(_latest(), {}, _full_baselines())

    baseline = signals[2]
    assert (baseline.model_id, baseline.sharpe_oos, baseline.confidence) == (None, 0.5, None)
    assert enrich_signals(_latest(), {}, None)[2].sharpe_oos is None


def test_signal_of_deleted_model_has_null_sharpe() -> None:
    _registry_unused, cards = _models_registry()

    signals = enrich_signals(_latest(), cards, _full_baselines())

    assert (signals[1].model_id, signals[1].sharpe_oos) == (OLD_ID, None)


def test_latest_signals_empty_without_latest() -> None:
    assert enrich_signals(None, {}, None) == []
    assert _m3_overview(None).latest_signals == []


def test_manifest_strategies_match_leaderboard() -> None:
    """Le manifest liste les mêmes stratégies, `kind`, `model_id` et `sharpe_oos` (R16)."""
    infos, _portfolios = _m3_infos_and_portfolios()
    leaderboard = _m3_overview().leaderboard

    manifest = build_manifest(
        _universe(), _all_prices(), FILES, generated_at=GENERATED_AT, git_sha=SHA,
        data_as_of=date(2026, 1, 5), strategies=infos,
    )  # fmt: skip

    assert [(s.id, s.kind, s.sharpe_oos) for s in manifest.strategies] == [
        (row.strategy_id, row.kind, row.sharpe_oos) for row in leaderboard
    ]
    model = next(s for s in manifest.strategies if s.id == "lgbm_dir5")
    assert model.model_id == CHAMPION_ID
    assert {s.model_id for s in manifest.strategies if s.kind == "baseline"} == {None}


# --- `health.json` : résumé `paper` (M3, R12, T34) ----------------------------------------------


def _paper_run(
    started: str, strategies: list[tuple[str, str]], *, signal_date: str | None = "2026-12-04"
) -> dict[str, Any]:
    """Exécution `paper` (§6) ; `strategies` = `(strategy_id, statut)`."""

    def result(sid: str, status: str) -> dict[str, Any]:
        moved = status in ("created", "advanced")
        return {"strategy_id": sid, "status": status, "sessions": 1 if moved else 0,
                "as_of": None if status == "pending_inception" else "2026-12-04",
                "model_id": None, "error": "Boom: x" if status == "failed" else None}  # fmt: skip

    failed = signal_date is None or any(status == "failed" for _sid, status in strategies)
    return {
        "started_at": started, "finished_at": started, "duration_s": 0.0,
        "exit_code": 1 if failed else 0, "signal_date": signal_date,
        "signals_written": signal_date is not None,
        "strategies": [result(sid, status) for sid, status in sorted(strategies)],
    }  # fmt: skip


def test_health_summarises_last_paper_execution() -> None:
    """Seule la dernière exécution `paper` est résumée : comptes par statut, échecs triés."""
    first = _paper_run("2026-12-04T22:30:00Z", [("buy_hold", "failed")])
    last = _paper_run(
        "2026-12-04T23:10:00Z",
        [("buy_hold", "advanced"), ("buy_hold_spy", "created"), ("lgbm_dir5", "failed"),
         ("random_s42", "unchanged"), ("sma_cross", "pending_inception"),
         ("alpha", "failed")],
    )  # fmt: skip

    health = _health({"AAPL": S}, [_report(S, paper=[first, last])])

    paper = health.runs[0].paper
    assert paper is not None
    assert (paper.exit_code, paper.signal_date, paper.signals_written) == (
        1,
        date(2026, 12, 4),
        True,
    )
    assert (paper.created, paper.advanced, paper.unchanged, paper.pending_inception) == (1, 1, 1, 1)
    assert paper.failed == ["alpha", "lgbm_dir5"]


def test_health_paper_null_when_absent() -> None:
    health = _health({"AAPL": S}, [_report(S, paper=[_paper_run("2026-12-04T22:30:00Z", [])]),
                                   _report(CAL.shift(S, -1))])  # fmt: skip

    assert [run.paper is not None for run in health.runs] == [True, False]


def test_health_paper_without_signal_date() -> None:
    """Données inutilisables (`MarketDataError`) : code 1, aucun signal, aucune stratégie."""
    run = _paper_run("2026-12-04T22:30:00Z", [], signal_date=None)

    paper = _health({"AAPL": S}, [_report(S, paper=[run])]).runs[0].paper

    assert paper is not None
    assert (paper.exit_code, paper.signal_date, paper.signals_written, paper.failed) == (
        1, None, False, [],
    )  # fmt: skip
