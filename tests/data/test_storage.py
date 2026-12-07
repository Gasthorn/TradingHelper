"""Tests du stockage des données (F01 — R8 ; contrat §2, sérialisation canonique)."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from synthetic import sample_universe, write_synthetic_prices
from tradinghelper.backtest.state import Event, PendingOrder, PortfolioState, Position, Trade
from tradinghelper.data import storage
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData, MarketDataError
from tradinghelper.data.storage import (
    PortfolioFileError,
    PricesFileError,
    RunReportError,
    SignalsFileError,
    append_run_report_entry,
    atomic_write_json,
    atomic_write_text,
    baselines_path,
    data_dir,
    dated_files,
    dumps_oos_equity,
    dumps_portfolio,
    dumps_prices,
    dumps_signals,
    latest_signals_path,
    load_market_data,
    portfolio_path,
    portfolios_dir,
    prices_data_hash,
    prices_dir,
    prices_path,
    read_portfolio,
    read_prices,
    read_run_reports,
    read_signals,
    run_report_path,
    signals_dir,
    signals_path,
    update_run_report,
    write_prices_if_changed,
    write_text_if_changed,
)
from tradinghelper.schemas import (
    PRICE_COLUMNS,
    Bar,
    IngestArgs,
    IngestRun,
    IngestTickerResult,
    OosEquityFile,
    PaperRun,
    PricesFile,
    RunReport,
    SignalsFile,
    ValidateRun,
    ValidateViolation,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "prices"
CANONICAL_AAPL = FIXTURES / "canonical_AAPL.json"


def _prices(bars: list[Bar], last_updated: datetime | None = None) -> PricesFile:
    return PricesFile(
        schema_version=1,
        symbol="AAPL",
        currency="USD",
        source="yfinance",
        columns=PRICE_COLUMNS,
        last_updated=last_updated or datetime(2026, 11, 23, 22, 41, 5, tzinfo=UTC),
        bars=bars,
    )


# --- Sérialisation canonique -------------------------------------------------------------------


def test_dumps_prices_matches_canonical_fixture() -> None:
    expected = CANONICAL_AAPL.read_bytes().decode("utf-8")
    prices = PricesFile.model_validate_json(expected)

    assert dumps_prices(prices) == expected


def test_canonical_fixture_has_one_bar_per_line() -> None:
    text = dumps_prices(PricesFile.model_validate_json(CANONICAL_AAPL.read_text(encoding="utf-8")))
    bar_lines = [line for line in text.splitlines() if line.startswith('    ["')]

    assert len(bar_lines) == 3
    assert "\r" not in text
    assert text.endswith("}\n")


@pytest.mark.parametrize(
    ("value", "expected"),
    [(228.1, "228.1"), (231.0, "231.0"), (229.7312, "229.7312"), (0.0001, "0.0001")],
)
def test_dumps_float_shortest_repr(value: float, expected: str) -> None:
    bar: Bar = (date(2026, 11, 20), value, value, value, value, value, 1)

    lines = dumps_prices(_prices([bar])).splitlines()
    line = next(line for line in lines if '"2026-11-20"' in line)

    assert line.strip().rstrip(",") == f'["2026-11-20", {", ".join([expected] * 5)}, 1]'


def test_dumps_empty_bars() -> None:
    text = dumps_prices(_prices([]))

    assert '  "bars": []\n}\n' in text
    assert PricesFile.model_validate_json(text).bars == []


def test_dumps_last_updated_is_utc_seconds_with_z() -> None:
    stamp = datetime(2026, 11, 23, 22, 41, 5, 987654, tzinfo=UTC)

    text = dumps_prices(_prices([], last_updated=stamp))

    assert '"last_updated": "2026-11-23T22:41:05Z"' in text


def test_roundtrip_is_byte_identical() -> None:
    first = dumps_prices(PricesFile.model_validate_json(CANONICAL_AAPL.read_text(encoding="utf-8")))
    second = dumps_prices(PricesFile.model_validate_json(first))

    assert first == second


def test_dumps_output_is_valid_json_matching_model() -> None:
    prices = PricesFile.model_validate_json(CANONICAL_AAPL.read_text(encoding="utf-8"))

    reparsed = PricesFile.model_validate(json.loads(dumps_prices(prices)))

    assert reparsed == prices


# --- Courbe OOS d'un modèle (contrat §5, F06 R6, R16) -------------------------------------------


def _oos_curve(rows: list[list[Any]]) -> OosEquityFile:
    return OosEquityFile.model_validate(
        {"schema_version": 1, "model_id": "lgbm_dir5_20261204_ab12cd", "equity_curve": rows}
    )


def test_dumps_oos_equity_canonical() -> None:
    curve = _oos_curve(
        [["2026-07-01", 10000.0, 10000.0], ["2026-07-02", 9987.4, 412.33],
         ["2026-07-06", 10012.125, 0.0]]
    )  # fmt: skip

    assert dumps_oos_equity(curve) == (
        "{\n"
        '  "schema_version": 1,\n'
        '  "model_id": "lgbm_dir5_20261204_ab12cd",\n'
        '  "equity_curve": [\n'
        '    ["2026-07-01", 10000.0, 10000.0],\n'
        '    ["2026-07-02", 9987.4, 412.33],\n'
        '    ["2026-07-06", 10012.125, 0.0]\n'
        "  ]\n"
        "}\n"
    )


def test_dumps_oos_equity_shortest_float_repr() -> None:
    text = dumps_oos_equity(_oos_curve([["2026-07-01", 0.1 + 0.2, 1e-7]]))

    assert '["2026-07-01", 0.30000000000000004, 1e-07]' in text


def test_dumps_oos_equity_roundtrip() -> None:
    curve = _oos_curve([["2026-07-01", 10000.0, 10000.0], ["2026-07-02", 9987.4, 412.33]])
    text = dumps_oos_equity(curve)

    assert OosEquityFile.model_validate_json(text) == curve
    assert json.loads(text) == curve.model_dump(mode="json")
    assert dumps_oos_equity(OosEquityFile.model_validate_json(text)) == text


def test_dumps_oos_equity_deterministic() -> None:
    rows: list[list[Any]] = [[f"2026-07-{d:02d}", 1000.0 + d / 3, d / 7] for d in range(1, 29)]

    assert dumps_oos_equity(_oos_curve(rows)) == dumps_oos_equity(_oos_curve(rows))
    assert dumps_oos_equity(_oos_curve(rows)).count("\n") == len(rows) + 6


# --- Écriture atomique -------------------------------------------------------------------------


def test_atomic_write_text_writes_exact_bytes_lf(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "file.json"

    atomic_write_text(target, "a\nb\n")

    assert target.read_bytes() == b"a\nb\n"


def test_atomic_write_text_replaces_existing(tmp_path: Path) -> None:
    target = tmp_path / "file.json"
    target.write_bytes(b"old")

    atomic_write_text(target, "new\n")

    assert target.read_bytes() == b"new\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["file.json"]


def test_atomic_write_failure_keeps_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "file.json"
    target.write_bytes(b"original")

    def failing_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("disque plein (simulé)")

    monkeypatch.setattr(storage.os, "replace", failing_replace)

    with pytest.raises(OSError, match="simulé"):
        atomic_write_text(target, "nouveau contenu\n")

    assert target.read_bytes() == b"original"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["file.json"]


def test_atomic_write_json_format(tmp_path: Path) -> None:
    target = tmp_path / "report.json"

    atomic_write_json(target, {"b": [1, 2], "a": "éè"})

    expected = '{\n  "b": [\n    1,\n    2\n  ],\n  "a": "éè"\n}\n'
    assert target.read_bytes().decode("utf-8") == expected


# --- Lecture validée (R9) ----------------------------------------------------------------------

BARS: list[Bar] = [
    (date(2026, 11, 20), 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000),
    (date(2026, 11, 23), 231.0, 233.12, 229.6, 232.4, 231.1734, 48765000),
]
NOW = datetime(2026, 11, 24, 22, 31, 2, tzinfo=UTC)
LATER = datetime(2026, 11, 25, 22, 31, 2, tzinfo=UTC)


def test_read_missing_returns_none(tmp_path: Path) -> None:
    assert read_prices(tmp_path / "AAPL.json") is None


def test_read_valid_file(tmp_path: Path) -> None:
    target = tmp_path / "AAPL.json"
    target.write_bytes(CANONICAL_AAPL.read_bytes())

    prices = read_prices(target)

    assert prices is not None
    assert prices.symbol == "AAPL"
    assert len(prices.bars) == 3


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b'{"schema_version": 1, "bars": [', "JSON invalide"),
        (b"", "JSON invalide"),
        (b"\xff\xfe\x00", "JSON invalide"),
    ],
    ids=["tronqué", "vide", "non UTF-8"],
)
def test_read_invalid_json_raises(tmp_path: Path, content: bytes, reason: str) -> None:
    target = tmp_path / "AAPL.json"
    target.write_bytes(content)

    with pytest.raises(PricesFileError) as excinfo:
        read_prices(target)

    assert reason in str(excinfo.value)
    assert excinfo.value.path == target
    assert target.as_posix() in str(excinfo.value)


def test_read_schema_violation_raises(tmp_path: Path) -> None:
    data = json.loads(CANONICAL_AAPL.read_text(encoding="utf-8"))
    data["bars"][1][2] = 1.0  # high < low
    target = tmp_path / "AAPL.json"
    target.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(PricesFileError) as excinfo:
        read_prices(target)

    assert "non conforme au contrat" in str(excinfo.value)
    assert "2026-11-20" in str(excinfo.value)


# --- Écriture conditionnelle (R8, R2) ----------------------------------------------------------


def test_write_if_changed_creates_parent_dir(tmp_path: Path) -> None:
    target = tmp_path / "raw" / "prices" / "AAPL.json"

    assert write_prices_if_changed(target, "AAPL", BARS, NOW) is True

    written = read_prices(target)
    assert written is not None
    assert written.bars == BARS
    assert written.last_updated == NOW
    assert target.read_bytes().decode("utf-8") == dumps_prices(written)


def test_write_if_changed_skips_identical_bars(tmp_path: Path) -> None:
    target = tmp_path / "AAPL.json"
    write_prices_if_changed(target, "AAPL", BARS, NOW)
    before = target.read_bytes()
    mtime = target.stat().st_mtime_ns

    assert write_prices_if_changed(target, "AAPL", list(BARS), LATER) is False

    assert target.read_bytes() == before
    assert target.stat().st_mtime_ns == mtime


def test_write_if_changed_updates_last_updated_when_bars_change(tmp_path: Path) -> None:
    target = tmp_path / "AAPL.json"
    write_prices_if_changed(target, "AAPL", BARS[:1], NOW)

    assert write_prices_if_changed(target, "AAPL", BARS, LATER) is True

    written = read_prices(target)
    assert written is not None
    assert written.bars == BARS
    assert written.last_updated == LATER


def test_write_if_changed_overwrites_corrupted_file(tmp_path: Path) -> None:
    """La décision de ne pas écraser un fichier corrompu (R9) appartient à l'ingestion ;
    une écriture explicite (ex. backfill `--full`) remplace le fichier."""
    target = tmp_path / "AAPL.json"
    target.write_bytes(b"{corrompu")

    assert write_prices_if_changed(target, "AAPL", BARS, NOW) is True
    assert read_prices(target) is not None


def test_write_if_changed_rejects_invalid_bars(tmp_path: Path) -> None:
    target = tmp_path / "AAPL.json"
    bad: list[Bar] = [(date(2026, 11, 20), 228.1, 1.0, 227.8, 230.95, 229.7312, 1)]

    with pytest.raises(ValueError, match="high"):
        write_prices_if_changed(target, "AAPL", bad, NOW)

    assert not target.exists()


# --- Emplacements ------------------------------------------------------------------------------


def test_data_dir_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TH_DATA_DIR", str(tmp_path))

    assert data_dir() == tmp_path


def test_data_dir_default_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(repo_root / "tests")

    assert data_dir() == repo_root / "data"


def test_data_dir_blank_env_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TH_DATA_DIR", "  ")
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(repo_root)

    assert data_dir() == repo_root / "data"


def test_prices_path_keeps_config_symbol(tmp_path: Path) -> None:
    assert prices_path(tmp_path, "BRK.B") == tmp_path / "raw" / "prices" / "BRK.B.json"


def test_run_report_path_named_after_session(tmp_path: Path) -> None:
    assert run_report_path(tmp_path, date(2026, 11, 23)) == tmp_path / "runs" / "2026-11-23.json"


def test_baselines_path(tmp_path: Path) -> None:
    assert baselines_path(tmp_path) == tmp_path / "backtests" / "baselines.json"


# --- Empreinte des données (F05 R14, contrat §8) -----------------------------------------------

#: `printf 'AAPL\nX\nSPY\nY' | sha256sum` avec X = `{"aapl": 1}\n` et Y = `{"spy": 2}\n`,
#: calculé hors Python.
REFERENCE_HASH = "sha256:be87f1f35bad4a1029fde941d3393b7bb640025c6c1d2d38206f18140f73772c"
AAPL_BYTES = b'{"aapl": 1}\n'
SPY_BYTES = b'{"spy": 2}\n'


def _write_raw(root: Path, files: dict[str, bytes]) -> None:
    prices_dir(root).mkdir(parents=True, exist_ok=True)
    for symbol, content in files.items():
        prices_path(root, symbol).write_bytes(content)


def test_prices_data_hash_reference_value(tmp_path: Path) -> None:
    _write_raw(tmp_path, {"AAPL": AAPL_BYTES, "SPY": SPY_BYTES})

    assert prices_data_hash(tmp_path, ["AAPL", "SPY"]) == REFERENCE_HASH


def test_prices_data_hash_changes_with_bytes(tmp_path: Path) -> None:
    _write_raw(tmp_path, {"AAPL": AAPL_BYTES, "SPY": SPY_BYTES})
    before = prices_data_hash(tmp_path, ["AAPL", "SPY"])

    _write_raw(tmp_path, {"SPY": SPY_BYTES + b" "})  # un seul octet ajouté

    assert prices_data_hash(tmp_path, ["AAPL", "SPY"]) != before


def test_prices_data_hash_symbol_prefix_separates_files(tmp_path: Path) -> None:
    """Le préfixe `"{SYMBOL}\n"` empêche deux découpages différents d'avoir la même empreinte."""
    one, two = tmp_path / "one", tmp_path / "two"
    _write_raw(one, {"AAPL": b"x\nSPY\n", "SPY": b"y"})
    _write_raw(two, {"AAPL": b"x", "SPY": b"\nSPY\ny"})

    assert prices_data_hash(one, ["AAPL", "SPY"]) != prices_data_hash(two, ["AAPL", "SPY"])
    assert prices_data_hash(one, ["AAPL"]) != prices_data_hash(one, ["AAPL", "SPY"])


def test_prices_data_hash_order_independent_of_input(tmp_path: Path) -> None:
    _write_raw(tmp_path, {"AAPL": AAPL_BYTES, "SPY": SPY_BYTES})

    assert prices_data_hash(tmp_path, ["SPY", "AAPL"]) == REFERENCE_HASH
    assert prices_data_hash(tmp_path, ("SPY", "AAPL", "SPY")) == REFERENCE_HASH


def test_prices_data_hash_format(tmp_path: Path) -> None:
    _write_raw(tmp_path, {"AAPL": b"{}"})

    digest = prices_data_hash(tmp_path, ["AAPL"])

    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)


def test_prices_data_hash_missing_file_raises(tmp_path: Path) -> None:
    _write_raw(tmp_path, {"AAPL": b"{}"})

    with pytest.raises(FileNotFoundError):
        prices_data_hash(tmp_path, ["AAPL", "MSFT"])


# --- Rapport de run (R15) ----------------------------------------------------------------------

SESSION = date(2026, 11, 23)


def _run(started_minute: int = 31, symbol: str = "AAPL") -> IngestRun:
    return IngestRun(
        started_at=datetime(2026, 11, 23, 22, started_minute, 2, tzinfo=UTC),
        finished_at=datetime(2026, 11, 23, 22, started_minute, 50, tzinfo=UTC),
        duration_s=48.0,
        args=IngestArgs(symbols=None, full=False, start=None),
        exit_code=0,
        tickers=[
            IngestTickerResult(
                symbol=symbol,
                status="ok",
                mode="incremental",
                bars_added=1,
                bars_revised=0,
                history_rewritten=False,
                rewrite_reason=None,
                attempts=1,
                error=None,
            )
        ],
        warnings=[],
    )


def _load_report(path: Path) -> RunReport:
    return RunReport.model_validate_json(path.read_text(encoding="utf-8"))


def test_update_report_creates_file(tmp_path: Path) -> None:
    target = tmp_path / "runs" / "2026-11-23.json"

    update_run_report(target, SESSION, _run())

    report = _load_report(target)
    assert report.schema_version == 1
    assert report.session_date == SESSION
    assert report.ingest == [_run()]
    text = target.read_bytes().decode("utf-8")
    assert text.endswith("}\n")
    assert "\r" not in text


def test_update_report_appends_ingest_run(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run(31, "AAPL"))

    update_run_report(target, SESSION, _run(45, "MSFT"))

    assert [run.tickers[0].symbol for run in _load_report(target).ingest] == ["AAPL", "MSFT"]


def test_update_report_preserves_other_sections(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    signal_section = {"errors": [], "warnings": [{"symbol": "AAPL", "rule": "stale"}]}
    target.write_text(
        json.dumps({"schema_version": 1, "session_date": "2026-11-23", "signal": signal_section}),
        encoding="utf-8",
    )

    update_run_report(target, SESSION, _run())

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["signal"] == signal_section
    assert len(data["ingest"]) == 1


def test_update_report_preserves_typed_validate_section(tmp_path: Path) -> None:
    """La section `validate` (F02) est réécrite sous sa clé JSON, jamais sous `validate_`."""
    target = tmp_path / "2026-11-23.json"
    validate_run = {
        "started_at": "2026-11-23T22:33:00Z",
        "finished_at": "2026-11-23T22:33:01Z",
        "duration_s": 1.0,
        "args": {"symbols": None, "all_history": False},
        "exit_code": 0,
        "files_checked": 2,
        "violations": [],
        "warnings": [],
    }
    target.write_text(
        json.dumps({"schema_version": 1, "session_date": "2026-11-23", "validate": [validate_run]}),
        encoding="utf-8",
    )

    update_run_report(target, SESSION, _run())

    data = json.loads(target.read_text(encoding="utf-8"))
    assert "validate_" not in data
    assert data["validate"] == [validate_run]
    assert len(data["ingest"]) == 1


def test_update_report_does_not_add_empty_validate_section(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run(31))

    update_run_report(target, SESSION, _run(45))

    assert "validate" not in json.loads(target.read_text(encoding="utf-8"))


def test_update_report_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run())
    before = target.read_bytes()

    def failing_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("coupure (simulée)")

    monkeypatch.setattr(storage.os, "replace", failing_replace)

    with pytest.raises(OSError, match="simulée"):
        update_run_report(target, SESSION, _run(45))

    assert target.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-11-23.json"]


def test_update_report_rejects_other_session(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run())
    before = target.read_bytes()

    with pytest.raises(RunReportError, match="2026-11-24"):
        update_run_report(target, date(2026, 11, 24), _run())

    assert target.read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [b"{tronqu", b'{"schema_version": 2, "session_date": "2026-11-23"}'],
    ids=["JSON invalide", "non conforme"],
)
def test_update_report_refuses_corrupted_report(tmp_path: Path, content: bytes) -> None:
    target = tmp_path / "2026-11-23.json"
    target.write_bytes(content)

    with pytest.raises(RunReportError) as excinfo:
        update_run_report(target, SESSION, _run())

    assert target.as_posix() in str(excinfo.value)
    assert target.read_bytes() == content


# --- Ajout générique d'une entrée au rapport (F02 — R7) -----------------------------------------


def _validate_run(exit_code: int = 0) -> ValidateRun:
    violations = (
        [ValidateViolation(symbol="AAPL", date=SESSION, rule="ohlc_inconsistent", detail="x")]
        if exit_code
        else []
    )
    return ValidateRun.model_validate(
        {
            "started_at": "2026-11-23T22:33:00Z",
            "finished_at": "2026-11-23T22:33:01Z",
            "duration_s": 1.0,
            "args": {"symbols": None, "all_history": False},
            "exit_code": exit_code,
            "files_checked": 2,
            "violations": [v.model_dump(mode="json") for v in violations],
            "warnings": [],
        }
    )


def test_append_entry_creates_report_with_validate_only(tmp_path: Path) -> None:
    target = tmp_path / "runs" / "2026-11-23.json"

    append_run_report_entry(target, SESSION, "validate", _validate_run(1))

    data = json.loads(target.read_text(encoding="utf-8"))
    assert list(data) == ["schema_version", "session_date", "validate"]
    assert data["validate"][0]["exit_code"] == 1
    assert _load_report(target).validate_ == [_validate_run(1)]


def test_append_validate_keeps_ingest_section(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run())
    ingest_before = json.loads(target.read_text(encoding="utf-8"))["ingest"]

    append_run_report_entry(target, SESSION, "validate", _validate_run())
    append_run_report_entry(target, SESSION, "validate", _validate_run(1))

    data = json.loads(target.read_text(encoding="utf-8"))
    assert list(data) == ["schema_version", "session_date", "ingest", "validate"]
    assert data["ingest"] == ingest_before
    assert [run["exit_code"] for run in data["validate"]] == [0, 1]


def test_append_ingest_keeps_validate_section(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    append_run_report_entry(target, SESSION, "validate", _validate_run())
    validate_before = json.loads(target.read_text(encoding="utf-8"))["validate"]

    append_run_report_entry(target, SESSION, "ingest", _run())

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["validate"] == validate_before
    assert len(data["ingest"]) == 1
    assert "validate_" not in data


def test_ingest_only_report_bytes_unchanged_after_ingest_append(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run(31, "AAPL"))
    before = json.loads(target.read_text(encoding="utf-8"))

    append_run_report_entry(target, SESSION, "ingest", _run(45, "MSFT"))

    after = json.loads(target.read_text(encoding="utf-8"))
    expected = {**before, "ingest": [*before["ingest"], _run(45, "MSFT").model_dump(mode="json")]}
    assert after == expected
    assert target.read_text(encoding="utf-8") == json.dumps(expected, indent=2) + "\n"


def test_append_entry_refuses_other_session(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    append_run_report_entry(target, SESSION, "validate", _validate_run())
    before = target.read_bytes()

    with pytest.raises(RunReportError, match="2026-11-24"):
        append_run_report_entry(target, date(2026, 11, 24), "validate", _validate_run())

    assert target.read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [b"{tronqu", b'{"schema_version": 1, "session_date": "2026-11-23", "validate": [{}]}'],
    ids=["JSON invalide", "section validate non conforme"],
)
def test_append_entry_refuses_unreadable_report(tmp_path: Path, content: bytes) -> None:
    target = tmp_path / "2026-11-23.json"
    target.write_bytes(content)

    with pytest.raises(RunReportError):
        append_run_report_entry(target, SESSION, "validate", _validate_run())

    assert target.read_bytes() == content


def _paper_run(exit_code: int = 0) -> PaperRun:
    strategies = [
        {"strategy_id": "buy_hold", "status": "advanced", "sessions": 1, "as_of": "2026-11-23",
         "model_id": None, "error": None},
    ]  # fmt: skip
    if exit_code:
        strategies.append(
            {"strategy_id": "lgbm_dir5", "status": "failed", "sessions": 0, "as_of": None,
             "model_id": None, "error": "ModelLoadError: x"}
        )  # fmt: skip
    return PaperRun.model_validate(
        {
            "started_at": "2026-11-23T22:34:00Z",
            "finished_at": "2026-11-23T22:34:10Z",
            "duration_s": 10.0,
            "exit_code": exit_code,
            "signal_date": "2026-11-23",
            "signals_written": True,
            "strategies": strategies,
        }
    )


def test_append_paper_section_creates_report(tmp_path: Path) -> None:
    """F07 R14 : section `paper`, créée seule si le rapport n'existe pas."""
    target = tmp_path / "runs" / "2026-11-23.json"

    append_run_report_entry(target, SESSION, "paper", _paper_run(1))

    data = json.loads(target.read_text(encoding="utf-8"))
    assert list(data) == ["schema_version", "session_date", "paper"]
    assert _load_report(target).paper == [_paper_run(1)]


def test_append_paper_keeps_ingest_and_validate(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    update_run_report(target, SESSION, _run())
    append_run_report_entry(target, SESSION, "validate", _validate_run())
    before = json.loads(target.read_text(encoding="utf-8"))

    append_run_report_entry(target, SESSION, "paper", _paper_run())
    append_run_report_entry(target, SESSION, "paper", _paper_run(1))

    data = json.loads(target.read_text(encoding="utf-8"))
    assert list(data) == ["schema_version", "session_date", "ingest", "validate", "paper"]
    assert (data["ingest"], data["validate"]) == (before["ingest"], before["validate"])
    assert [run["exit_code"] for run in data["paper"]] == [0, 1]


def test_append_paper_refuses_other_session(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"
    append_run_report_entry(target, SESSION, "paper", _paper_run())
    before = target.read_bytes()

    with pytest.raises(RunReportError, match="2026-11-24"):
        append_run_report_entry(target, date(2026, 11, 24), "paper", _paper_run())

    assert target.read_bytes() == before


def test_append_entry_rejects_mismatched_section(tmp_path: Path) -> None:
    target = tmp_path / "2026-11-23.json"

    with pytest.raises(TypeError):
        append_run_report_entry(target, SESSION, "ingest", _validate_run())

    assert not target.exists()


# --- Liste des fichiers de prix et lecture JSON brute (F02 — R1, R5) ----------------------------


def test_price_files_lists_json_sorted(tmp_path: Path) -> None:
    for name in ("SPY.json", "AAPL.json", "BRK.B.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")

    files = storage.price_files(tmp_path)

    assert list(files) == ["AAPL", "BRK.B", "SPY"]
    assert files["BRK.B"] == tmp_path / "BRK.B.json"


def test_price_files_ignores_tmp_hidden_and_non_json(tmp_path: Path) -> None:
    (tmp_path / "AAPL.json").write_text("{}", encoding="utf-8")
    for name in (".AAPL.json.abc123.tmp", ".hidden.json", "notes.txt", "AAPL.json.bak"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "sub.json").mkdir()

    assert list(storage.price_files(tmp_path)) == ["AAPL"]


def test_price_files_missing_dir_is_empty(tmp_path: Path) -> None:
    assert storage.price_files(tmp_path / "absent") == {}


@pytest.mark.parametrize(
    "content",
    [b"{tronqu", b'{"a": "\xff"}', b""],
    ids=["JSON invalide", "UTF-8 invalide", "vide"],
)
def test_read_json_invalid_raises(tmp_path: Path, content: bytes) -> None:
    target = tmp_path / "AAPL.json"
    target.write_bytes(content)

    with pytest.raises(PricesFileError) as excinfo:
        storage.read_json(target)

    assert excinfo.value.path == target


def test_read_json_returns_value(tmp_path: Path) -> None:
    target = tmp_path / "AAPL.json"
    target.write_text('{"symbol": "AAPL", "bars": [["2026-11-23", 1.5, 2]]}', encoding="utf-8")

    assert storage.read_json(target) == {"symbol": "AAPL", "bars": [["2026-11-23", 1.5, 2]]}


def test_read_json_keeps_nan_literal(tmp_path: Path) -> None:
    """`NaN` est lu tel quel : c'est la règle `non_positive_price` qui le refuse (F02 R2)."""
    target = tmp_path / "AAPL.json"
    target.write_text('{"bars": [[NaN]]}', encoding="utf-8")

    value = storage.read_json(target)

    assert isinstance(value, dict)
    bars = value["bars"]
    assert isinstance(bars, list)
    assert isinstance(bars[0], list)
    assert bars[0][0] != bars[0][0]  # NaN


# --- Lecture de tous les rapports (F10 R5) -------------------------------------------------------


def test_read_run_reports_all_valid(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    update_run_report(runs / "2026-11-23.json", SESSION, _run(symbol="MSFT"))
    update_run_report(runs / "2026-11-20.json", date(2026, 11, 20), _run())

    reports = read_run_reports(runs)

    assert [report.session_date for report in reports] == [date(2026, 11, 20), SESSION]
    assert reports[1].ingest is not None
    assert reports[1].ingest[0].tickers[0].symbol == "MSFT"


def test_read_run_reports_missing_dir_is_empty(tmp_path: Path) -> None:
    assert read_run_reports(tmp_path / "runs") == []


@pytest.mark.parametrize(
    "content",
    [b"{ pas du json", b'{"schema_version": 1}'],
    ids=["json-invalide", "hors-contrat"],
)
def test_read_run_reports_invalid_raises(tmp_path: Path, content: bytes) -> None:
    runs = tmp_path / "runs"
    update_run_report(runs / "2026-11-20.json", date(2026, 11, 20), _run())
    bad = runs / "2026-11-23.json"
    bad.write_bytes(content)

    with pytest.raises(RunReportError) as excinfo:
        read_run_reports(runs)

    assert excinfo.value.path == bad
    assert "2026-11-23.json" in str(excinfo.value)


def test_read_run_reports_rejects_session_mismatch(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    update_run_report(runs / "2026-11-23.json", SESSION, _run())
    (runs / "2026-11-23.json").rename(runs / "2026-11-24.json")

    with pytest.raises(RunReportError, match="2026-11-23"):
        read_run_reports(runs)


def test_read_run_reports_ignores_non_dated_files(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    update_run_report(runs / "2026-11-23.json", SESSION, _run())
    (runs / "notes.txt").write_text("x", encoding="utf-8")
    (runs / ".2026-11-24.json.abc123.tmp").write_text("{", encoding="utf-8")
    (runs / "2026-13-45.json").write_text("{", encoding="utf-8")
    (runs / "latest.json").write_text("{", encoding="utf-8")

    assert [report.session_date for report in read_run_reports(runs)] == [SESSION]


# --- Chargement des données de marché (F04 T7, R2) -----------------------------------------------

_CAL = NyseCalendar()
_S = date(2026, 11, 24)
_DAYS = _CAL.sessions(date(2026, 11, 2), _S)


def _write_market(root: Path, symbols: list[str]) -> dict[str, Path]:
    return write_synthetic_prices(prices_dir(root), symbols, _DAYS, np.random.default_rng(7))


def _load(root: Path, extra: tuple[str, ...] = ()) -> MarketData:
    return load_market_data(
        root, sample_universe(), calendar=_CAL, last_session=_S, extra_symbols=extra
    )


def _corrupt(path: Path, row: int, values: list[Any]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["bars"][row] = values
    path.write_text(json.dumps(data), encoding="utf-8")


def test_load_market_data_ok(tmp_path: Path) -> None:
    paths = _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY"])

    market = _load(tmp_path)

    assert market.benchmark == "SPY"
    assert market.universe == ("AAPL", "MSFT", "NVDA")
    assert market.symbols == ("AAPL", "MSFT", "NVDA", "SPY")
    assert market.missing == ()
    for symbol, path in paths.items():
        expected = read_prices(path)
        assert expected is not None
        assert [market.bar_at(symbol, i) for i in range(len(_DAYS))] == expected.bars


def test_blocking_violation_raises_listing_all(tmp_path: Path) -> None:
    paths = _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY"])
    _corrupt(paths["AAPL"], 3, ["2026-11-05", 10.0, 9.0, 9.5, 9.8, 9.8, 100])  # high < max
    paths["NVDA"].write_text("{ pas du json", encoding="utf-8")

    with pytest.raises(MarketDataError) as excinfo:
        _load(tmp_path)

    assert [(p.symbol, p.date, p.rule) for p in excinfo.value.problems] == [
        ("AAPL", date(2026, 11, 5), "ohlc_inconsistent"),
        ("NVDA", None, "unreadable"),
    ]


def test_after_last_session_uses_given_s(tmp_path: Path) -> None:
    _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY"])

    with pytest.raises(MarketDataError) as excinfo:
        load_market_data(
            tmp_path, sample_universe(), calendar=_CAL, last_session=_CAL.shift(_S, -1)
        )

    rules = {(p.symbol, p.rule) for p in excinfo.value.problems}
    assert rules == {(s, "after_last_session") for s in ("AAPL", "MSFT", "NVDA", "SPY")}


def test_missing_universe_file_listed(tmp_path: Path) -> None:
    _write_market(tmp_path, ["AAPL", "NVDA", "SPY"])

    market = _load(tmp_path)

    assert market.missing == ("MSFT",)
    assert market.universe == ("AAPL", "NVDA")
    assert "MSFT" in market.tradable


def test_missing_benchmark_raises(tmp_path: Path) -> None:
    _write_market(tmp_path, ["AAPL", "MSFT", "NVDA"])

    with pytest.raises(MarketDataError) as excinfo:
        _load(tmp_path)

    (problem,) = excinfo.value.problems
    assert (problem.symbol, problem.rule) == ("SPY", "unreadable")
    assert "benchmark" in problem.detail


def test_missing_prices_dir_raises_for_benchmark(tmp_path: Path) -> None:
    with pytest.raises(MarketDataError):
        _load(tmp_path)


def test_extra_symbols_loaded_and_not_tradable(tmp_path: Path) -> None:
    _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY", "OLD"])

    market = _load(tmp_path, extra=("OLD", "AAPL"))

    assert market.symbols == ("AAPL", "MSFT", "NVDA", "OLD", "SPY")
    assert market.universe == ("AAPL", "MSFT", "NVDA")
    assert "OLD" not in market.tradable


def test_missing_extra_symbol_listed(tmp_path: Path) -> None:
    _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY"])

    market = _load(tmp_path, extra=("OLD",))

    assert market.missing == ("OLD",)
    assert "OLD" not in market.symbols


def test_load_market_data_is_read_only(tmp_path: Path) -> None:
    paths = _write_market(tmp_path, ["AAPL", "MSFT", "NVDA", "SPY"])
    before = {symbol: path.read_bytes() for symbol, path in paths.items()}

    _load(tmp_path)

    assert {symbol: path.read_bytes() for symbol, path in paths.items()} == before
    assert sorted(p.name for p in prices_dir(tmp_path).iterdir()) == sorted(
        f"{s}.json" for s in paths
    )


# --- Portefeuilles fictifs (F07 T9, R7 ; contrat §3) --------------------------------------------

PF_INCEPTION = date(2026, 12, 1)
PF_AS_OF = date(2026, 12, 2)


def _portfolio_state(*, as_of: date | None = PF_AS_OF) -> PortfolioState:
    """État complet : position, deux séances, trades d'achat et de vente, ordre en attente,
    événements `model_switch`, `split`, `dividend` ; flottants non ronds (repr la plus courte)."""
    if as_of is None:
        return PortfolioState.initial("lgbm_dir5", PF_INCEPTION, 10000.0, seed=None)
    return PortfolioState(
        strategy_id="lgbm_dir5",
        inception=PF_INCEPTION,
        initial_capital=10000.0,
        seed=None,
        as_of=PF_AS_OF,
        cash=7798.3,
        positions=(Position(symbol="AAPL", qty=10, avg_cost=220.1, last_close=223.34),),
        equity_curve=(
            (PF_INCEPTION, 10000.0, 10000.0),
            (PF_AS_OF, 10031.7, 7798.3),
        ),
        trades=(
            Trade(
                date=PF_AS_OF,
                symbol="AAPL",
                side="BUY",
                qty=10,
                price=220.1,
                fees=1.0,
                reason="signal p=0.6700",
                realized_pnl=None,
            ),
            Trade(
                date=PF_AS_OF,
                symbol="MSFT",
                side="SELL",
                qty=2,
                price=0.1 + 0.2,
                fees=1.0,
                reason="signal p=0.3000",
                realized_pnl=-0.7,
            ),
        ),
        pending_orders=(
            PendingOrder(
                decided_on=PF_AS_OF, symbol="MSFT", side="BUY", qty=4, reason="signal p=0.6100"
            ),
        ),
        events=(
            Event(
                date=PF_AS_OF,
                type="model_switch",
                symbol=None,
                value=None,
                from_model_id=None,
                to_model_id="lgbm_dir5_20261122_ab12cd",
            ),
            Event(date=PF_AS_OF, type="split", symbol="AAPL", value=4.0),
            Event(date=PF_AS_OF, type="dividend", symbol="AAPL", value=2.4),
        ),
    )


CANONICAL_PORTFOLIO = """{
  "schema_version": 1,
  "strategy_id": "lgbm_dir5",
  "inception": "2026-12-01",
  "initial_capital": 10000.0,
  "seed": null,
  "as_of": "2026-12-02",
  "cash": 7798.3,
  "positions": [
    {"symbol": "AAPL", "qty": 10, "avg_cost": 220.1, "last_close": 223.34}
  ],
  "equity_curve": [
    ["2026-12-01", 10000.0, 10000.0],
    ["2026-12-02", 10031.7, 7798.3]
  ],
  "trades": [
    {"date": "2026-12-02", "symbol": "AAPL", "side": "BUY", "qty": 10, "price": 220.1, "fees": 1.0, "reason": "signal p=0.6700", "realized_pnl": null},
    {"date": "2026-12-02", "symbol": "MSFT", "side": "SELL", "qty": 2, "price": 0.30000000000000004, "fees": 1.0, "reason": "signal p=0.3000", "realized_pnl": -0.7}
  ],
  "pending_orders": [
    {"decided_on": "2026-12-02", "symbol": "MSFT", "side": "BUY", "qty": 4, "reason": "signal p=0.6100"}
  ],
  "events": [
    {"date": "2026-12-02", "type": "model_switch", "symbol": null, "value": null, "from_model_id": null, "to_model_id": "lgbm_dir5_20261122_ab12cd"},
    {"date": "2026-12-02", "type": "split", "symbol": "AAPL", "value": 4.0, "from_model_id": null, "to_model_id": null},
    {"date": "2026-12-02", "type": "dividend", "symbol": "AAPL", "value": 2.4, "from_model_id": null, "to_model_id": null}
  ]
}
"""  # noqa: E501


def test_portfolio_paths(tmp_path: Path) -> None:
    assert portfolios_dir(tmp_path) == tmp_path / "portfolios"
    assert portfolio_path(tmp_path, "lgbm_dir5") == tmp_path / "portfolios" / "lgbm_dir5.json"


def test_dumps_portfolio_canonical() -> None:
    """Clés dans l'ordre §3, indentation 2, un élément de liste par ligne, LF, saut final,
    flottants en représentation la plus courte."""
    text = dumps_portfolio(_portfolio_state().to_file())

    assert text == CANONICAL_PORTFOLIO
    assert "\r" not in text
    assert json.loads(text) == _portfolio_state().to_file().model_dump(mode="json")


def test_dumps_portfolio_empty_lists() -> None:
    text = dumps_portfolio(_portfolio_state(as_of=None).to_file())

    assert '  "as_of": null,\n' in text
    for key in ("positions", "equity_curve", "trades", "pending_orders"):
        assert f'  "{key}": [],\n' in text
    assert text.endswith('  "events": []\n}\n')
    assert json.loads(text)["cash"] == 10000.0


@pytest.mark.parametrize("as_of", [PF_AS_OF, None], ids=["complet", "initial"])
def test_portfolio_round_trip(tmp_path: Path, as_of: date | None) -> None:
    state = _portfolio_state(as_of=as_of)
    path = portfolio_path(tmp_path, state.strategy_id)

    assert write_text_if_changed(path, dumps_portfolio(state.to_file())) is True

    assert read_portfolio(path) == state
    reread = read_portfolio(path)
    assert reread is not None
    assert dumps_portfolio(reread.to_file()) == path.read_bytes().decode("utf-8")


def test_read_portfolio_missing_none(tmp_path: Path) -> None:
    assert read_portfolio(portfolio_path(tmp_path, "absent")) is None


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"{not json", "JSON invalide"),
        (b"\xff\xfe", "JSON invalide"),
        (b'{"schema_version": 1}', "non conforme au contrat"),
        (CANONICAL_PORTFOLIO.replace('"cash": 7798.3', '"cash": 1.0').encode(), "non conforme"),
    ],
    ids=["json", "utf8", "champs", "invariant"],
)
def test_read_portfolio_invalid_raises(tmp_path: Path, content: bytes, reason: str) -> None:
    path = portfolio_path(tmp_path, "lgbm_dir5")
    path.parent.mkdir(parents=True)
    path.write_bytes(content)

    with pytest.raises(PortfolioFileError, match=reason) as info:
        read_portfolio(path)
    assert info.value.path == path


def test_write_text_if_changed(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "file.json"

    assert write_text_if_changed(path, "a\n") is True  # dossier créé
    assert path.read_bytes() == b"a\n"
    past = 1_000_000_000
    os.utime(path, (past, past))

    assert write_text_if_changed(path, "a\n") is False
    assert path.stat().st_mtime == past

    assert write_text_if_changed(path, "b\n") is True
    assert path.read_bytes() == b"b\n"
    assert path.stat().st_mtime != past
    assert [p.name for p in path.parent.iterdir()] == ["file.json"]  # aucun temporaire


def test_write_text_if_changed_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "file.json"
    path.write_bytes(b"old\n")

    def failing_replace(src: str, dst: str) -> None:
        raise OSError("disque plein")

    monkeypatch.setattr(storage.os, "replace", failing_replace)
    with pytest.raises(OSError, match="disque plein"):
        write_text_if_changed(path, "new\n")

    assert path.read_bytes() == b"old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["file.json"]


# --- Signaux (F07 T10, R11, R12 ; contrat §4) ---------------------------------------------------

SIGNAL_DAY = date(2026, 11, 23)


def _signals_file(*, empty: bool = False) -> SignalsFile:
    signals: list[dict[str, Any]] = [
        {
            "strategy_id": "lgbm_dir5", "symbol": "AAPL", "action": "BUY", "confidence": 0.67,
            "target_weight": 0.08, "horizon_days": 5, "model_id": "lgbm_dir5_20261122_ab12cd",
            "explanation": [
                {"feature": "rsi_14", "contribution": 0.12},
                {"feature": "ret_5", "contribution": -0.1 - 0.2},
            ],
        },
        {
            "strategy_id": "sma_cross", "symbol": "AAPL", "action": "HOLD", "confidence": None,
            "target_weight": 0.25, "horizon_days": None, "model_id": None, "explanation": None,
        },
    ]  # fmt: skip
    return SignalsFile.model_validate(
        {
            "schema_version": 1,
            "date": SIGNAL_DAY.isoformat(),
            "generated_at": "2026-11-23T22:45:00Z",
            "signals": [] if empty else signals,
        }
    )


CANONICAL_SIGNALS = """{
  "schema_version": 1,
  "date": "2026-11-23",
  "generated_at": "2026-11-23T22:45:00Z",
  "signals": [
    {"strategy_id": "lgbm_dir5", "symbol": "AAPL", "action": "BUY", "confidence": 0.67, "target_weight": 0.08, "horizon_days": 5, "model_id": "lgbm_dir5_20261122_ab12cd", "explanation": [{"feature": "rsi_14", "contribution": 0.12}, {"feature": "ret_5", "contribution": -0.30000000000000004}]},
    {"strategy_id": "sma_cross", "symbol": "AAPL", "action": "HOLD", "confidence": null, "target_weight": 0.25, "horizon_days": null, "model_id": null, "explanation": null}
  ]
}
"""  # noqa: E501


def test_signals_paths(tmp_path: Path) -> None:
    assert signals_dir(tmp_path) == tmp_path / "signals"
    assert signals_path(tmp_path, SIGNAL_DAY) == tmp_path / "signals" / "2026-11-23.json"
    assert latest_signals_path(tmp_path) == tmp_path / "signals" / "latest.json"
    for path in (signals_path(tmp_path, SIGNAL_DAY), latest_signals_path(tmp_path)):
        atomic_write_text(path, dumps_signals(_signals_file()))

    assert dated_files(signals_dir(tmp_path)) == [
        (SIGNAL_DAY, signals_path(tmp_path, SIGNAL_DAY))
    ]  # latest.json exclu


def test_dumps_signals_canonical() -> None:
    """Clés dans l'ordre §4, un signal par ligne, `generated_at` à la seconde en `Z`, LF."""
    text = dumps_signals(_signals_file())

    assert text == CANONICAL_SIGNALS
    assert "\r" not in text
    assert SignalsFile.model_validate_json(text) == _signals_file()


def test_dumps_signals_empty_and_utc() -> None:
    file = _signals_file(empty=True).model_copy(
        update={"generated_at": datetime(2026, 11, 23, 22, 45, 7, 123456, tzinfo=UTC)}
    )

    text = dumps_signals(file)

    assert '  "generated_at": "2026-11-23T22:45:07Z",\n' in text
    assert text.endswith('  "signals": []\n}\n')


def test_signals_round_trip(tmp_path: Path) -> None:
    path = signals_path(tmp_path, SIGNAL_DAY)
    assert write_text_if_changed(path, dumps_signals(_signals_file())) is True

    reread = read_signals(path)

    assert reread == _signals_file()
    assert reread is not None
    assert dumps_signals(reread) == CANONICAL_SIGNALS


def test_read_signals_missing_none(tmp_path: Path) -> None:
    assert read_signals(latest_signals_path(tmp_path)) is None


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"[", "JSON invalide"),
        (b"\xff", "JSON invalide"),
        (b'{"schema_version": 2}', "non conforme au contrat"),
        (
            CANONICAL_SIGNALS.replace('"lgbm_dir5", "symbol"', '"zz", "symbol"').encode(),
            "triés",
        ),
    ],
    ids=["json", "utf8", "champs", "ordre"],
)
def test_read_signals_invalid_raises(tmp_path: Path, content: bytes, reason: str) -> None:
    path = signals_path(tmp_path, SIGNAL_DAY)
    path.parent.mkdir(parents=True)
    path.write_bytes(content)

    with pytest.raises(SignalsFileError, match=reason) as info:
        read_signals(path)
    assert info.value.path == path
