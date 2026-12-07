"""Tests des contrats de données (F01 — R17, R8, R15 ; contrats §2 et §6)."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from typer.testing import CliRunner

from export_m3_fixture import sample_m3_export_files
from synthetic import sample_export_files
from tradinghelper.cli import app
from tradinghelper.config import BacktestConfig
from tradinghelper.schemas import (
    HEALTH_RUNS,
    MAX_EXPORT_EVENTS,
    MAX_EXPORT_TRADES,
    MAX_QUALITY_WARNINGS,
    PRICE_COLUMNS,
    SCHEMA_MODELS,
    SPARK_LENGTH,
    BaselinesFile,
    ExportSignal,
    HealthFile,
    HealthPaper,
    HealthRun,
    IngestTickerResult,
    IngestWarning,
    ManifestFile,
    Metrics,
    ModelCard,
    ModelsFile,
    OosEquityFile,
    OverviewFile,
    PortfolioExportFile,
    PortfolioFile,
    PricesFile,
    Registry,
    RunReport,
    Signal,
    SignalsFile,
    SimulationConfig,
    TickerFile,
    TickerSeries,
    ValidateRun,
    ValidateViolation,
    ValidateWarning,
    render_json_schemas,
    write_json_schemas,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = REPO_ROOT / "specs" / "03-data-contracts.md"


def _valid_prices() -> dict[str, Any]:
    """Fichier de prix valide, sous la forme JSON du contrat §2."""
    return {
        "schema_version": 1,
        "symbol": "AAPL",
        "currency": "USD",
        "source": "yfinance",
        "columns": list(PRICE_COLUMNS),
        "last_updated": "2026-11-23T22:41:05Z",
        "bars": [
            ["2026-11-20", 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000],
            ["2026-11-23", 231.0, 233.12, 229.6, 232.4, 231.1734, 48765000],
        ],
    }


def _with(**changes: Any) -> dict[str, Any]:
    data = _valid_prices()
    data.update(copy.deepcopy(changes))
    return data


def _without(key: str) -> dict[str, Any]:
    data = _valid_prices()
    del data[key]
    return data


def _with_bar(index: int, position: int, value: Any) -> dict[str, Any]:
    data = _valid_prices()
    data["bars"][index][position] = value
    return data


def test_price_columns_match_contract() -> None:
    assert PRICE_COLUMNS == ("date", "open", "high", "low", "close", "adj_close", "volume")


def test_prices_model_accepts_valid_file() -> None:
    prices = PricesFile.model_validate(_valid_prices())

    assert prices.symbol == "AAPL"
    assert len(prices.bars) == 2
    assert prices.bars[0][0].isoformat() == "2026-11-20"
    assert prices.bars[1][6] == 48765000
    assert prices.last_updated.utcoffset() is not None
    assert prices.last_updated.utcoffset().total_seconds() == 0  # type: ignore[union-attr]


def test_prices_model_accepts_empty_bars() -> None:
    assert PricesFile.model_validate(_with(bars=[])).bars == []


INVALID_CASES: dict[str, tuple[dict[str, Any], str]] = {
    "dates non croissantes": (
        _with(
            bars=[
                ["2026-11-23", 231.0, 233.12, 229.6, 232.4, 231.1734, 48765000],
                ["2026-11-20", 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000],
            ]
        ),
        "2026-11-20",
    ),
    "date dupliquée": (
        _with(
            bars=[
                ["2026-11-20", 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000],
                ["2026-11-20", 228.1, 231.45, 227.8, 230.95, 229.7312, 51234000],
            ]
        ),
        "2026-11-20",
    ),
    "prix nul": (_with_bar(0, 1, 0.0), "bars"),
    "prix négatif": (_with_bar(0, 5, -1.0), "bars"),
    "prix NaN": (_with_bar(0, 4, float("nan")), "bars"),
    "prix non arrondi à 4 décimales": (_with_bar(0, 4, 230.95001), "2026-11-20"),
    "low > open": (_with_bar(0, 3, 228.2), "2026-11-20"),
    "low > close": (_with_bar(1, 3, 232.5), "2026-11-23"),
    "high < open": (_with_bar(1, 2, 230.0), "2026-11-23"),
    "high < close": (_with_bar(0, 2, 230.0), "2026-11-20"),
    "volume négatif": (_with_bar(0, 6, -1), "bars"),
    "volume non entier": (_with_bar(0, 6, 1.5), "bars"),
    "barre trop courte": (_with(bars=[["2026-11-20", 228.1, 231.45]]), "bars"),
    "date invalide": (_with_bar(0, 0, "2026-02-30"), "bars"),
    "columns différentes": (_with(columns=["date", "close"]), "columns"),
    "columns dans le désordre": (
        _with(columns=["date", "open", "high", "low", "adj_close", "close", "volume"]),
        "columns",
    ),
    "currency EUR": (_with(currency="EUR"), "currency"),
    "source inconnue": (_with(source="stooq"), "source"),
    "schema_version 2": (_with(schema_version=2), "schema_version"),
    "symbole invalide": (_with(symbol="aapl"), "symbol"),
    "last_updated sans fuseau": (_with(last_updated="2026-11-23T22:41:05"), "last_updated"),
    "last_updated hors UTC": (_with(last_updated="2026-11-23T22:41:05+01:00"), "last_updated"),
    "clé inconnue": (_with(extra_field=1), "extra_field"),
    "schema_version absent": (_without("schema_version"), "schema_version"),
    "columns absent": (_without("columns"), "columns"),
    "last_updated absent": (_without("last_updated"), "last_updated"),
}


@pytest.mark.parametrize(
    ("data", "expected"),
    list(INVALID_CASES.values()),
    ids=list(INVALID_CASES),
)
def test_prices_model_rejects_rule_violations(data: dict[str, Any], expected: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        PricesFile.model_validate(data)

    assert expected in str(excinfo.value)


def test_prices_model_is_immutable() -> None:
    prices = PricesFile.model_validate(_valid_prices())

    with pytest.raises(ValidationError):
        prices.symbol = "MSFT"  # type: ignore[misc]


# --- Exemples du contrat (le document et les modèles ne doivent pas diverger) -------------------


def _contract_example(section: str, index: int = 0) -> Any:
    """Bloc ```json n° `index` de la section `## {section}.` de `03-data-contracts.md`."""
    text = CONTRACTS.read_text(encoding="utf-8")
    start = text.index(f"\n## {section}.")
    end = text.find("\n## ", start + 1)
    blocks = re.findall(r"```json\n(.*?)\n```", text[start : end if end != -1 else None], re.S)
    assert len(blocks) > index, f"pas de bloc JSON n°{index} dans la section {section}"
    return json.loads(blocks[index])


def test_contract_example_prices_is_valid() -> None:
    PricesFile.model_validate(_contract_example("2"))


def test_contract_validate_example_is_valid() -> None:
    """F02 R8 : l'exemple de section `validate` du contrat §6 est accepté par `RunReport`."""
    report = RunReport.model_validate(_contract_example("6", index=1))

    (run,) = report.validate_
    assert run.exit_code == 1
    assert {v.rule for v in run.violations} == {"ohlc_inconsistent"}
    assert {w.rule for w in run.warnings} == {"missing_session", "large_move", "stale"}


def _paper_report(**changes: Any) -> dict[str, Any]:
    """Exemple de section `paper` du contrat §6 (F07 R14), dans un rapport complet."""
    run: dict[str, Any] = _contract_example("6", index=2)["paper"][0]
    run.update(copy.deepcopy(changes))
    return {"schema_version": 1, "session_date": "2026-12-07", "paper": [run]}


def _paper_strategy(index: int, **changes: Any) -> dict[str, Any]:
    data = _paper_report()
    data["paper"][0]["strategies"][index].update(changes)
    return data


def test_contract_paper_example_is_valid() -> None:
    """F07 R14 : l'exemple de section `paper` du contrat §6 est accepté par `RunReport`."""
    (run,) = RunReport.model_validate(_paper_report()).paper

    assert run.exit_code == 1
    assert run.signal_date == date(2026, 12, 7)
    assert [s.status for s in run.strategies] == ["advanced", "failed"]


def test_contract_paper_example_valid_json_schema() -> None:
    schema = json.loads((REPO_ROOT / "schemas" / "run_report.schema.json").read_text("utf-8"))

    assert list(Draft202012Validator(schema).iter_errors(_paper_report())) == []


def test_paper_run_market_data_error_has_no_signal_date() -> None:
    """Plan F07, décision 2 : `MarketDataError` → `signal_date: null`, code 1, aucune stratégie."""
    data = _paper_report(signal_date=None, signals_written=False, strategies=[])

    (run,) = RunReport.model_validate(data).paper
    assert (run.signal_date, run.exit_code, run.strategies) == (None, 1, [])


def test_paper_run_all_ok_exit_0() -> None:
    data = _paper_report(exit_code=0)
    data["paper"][0]["strategies"] = data["paper"][0]["strategies"][:1]

    assert RunReport.model_validate(data).paper[0].exit_code == 0


INVALID_PAPER_RUNS: dict[str, dict[str, Any]] = {
    "statut_inconnu": _paper_strategy(0, status="skipped"),
    "exit_code_2": _paper_report(exit_code=2),
    "exit_code_0_avec_echec": _paper_report(exit_code=0),
    "sans_date_exit_0": _paper_report(
        signal_date=None, signals_written=False, strategies=[], exit_code=0
    ),
    "sans_date_signaux_ecrits": _paper_report(signal_date=None, strategies=[]),
    "strategies_non_triees": _paper_report(
        strategies=list(reversed(_paper_report()["paper"][0]["strategies"]))
    ),
    "strategies_en_double": _paper_report(
        strategies=[_paper_report()["paper"][0]["strategies"][1]] * 2
    ),
    "echec_sans_erreur": _paper_strategy(1, error=None),
    "erreur_sans_echec": _paper_strategy(0, error="x"),
    "seances_negatives": _paper_strategy(0, sessions=-1),
    "avancee_sans_seance": _paper_strategy(0, sessions=0),
    "inchangee_avec_seance": _paper_strategy(0, status="unchanged"),
    "en_attente_avec_as_of": _paper_strategy(0, status="pending_inception", sessions=0),
    "model_id_invalide": _paper_strategy(1, model_id="lgbm"),
    "fin_avant_debut": _paper_report(finished_at="2026-12-07T22:33:00Z"),
    "cle_inconnue": _paper_report(extra=1),
}


@pytest.mark.parametrize("data", list(INVALID_PAPER_RUNS.values()), ids=list(INVALID_PAPER_RUNS))
def test_paper_run_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RunReport.model_validate(data)


def test_contract_example_run_report_is_valid() -> None:
    report = RunReport.model_validate(_contract_example("6"))

    assert report.session_date.isoformat() == "2026-11-23"
    assert [t.status for t in report.ingest[0].tickers] == ["ok", "failed"]


# --- Rapport de run (contrat §6) ----------------------------------------------------------------


def _ticker(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "symbol": "AAPL",
        "status": "ok",
        "mode": "incremental",
        "bars_added": 1,
        "bars_revised": 0,
        "history_rewritten": False,
        "rewrite_reason": None,
        "attempts": 1,
        "error": None,
    }
    data.update(changes)
    return data


def _report(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": 1,
        "session_date": "2026-11-23",
        "ingest": [
            {
                "started_at": "2026-11-23T22:31:02Z",
                "finished_at": "2026-11-23T22:32:10Z",
                "duration_s": 68.0,
                "args": {"symbols": None, "full": False, "start": None},
                "exit_code": 0,
                "tickers": [_ticker()],
                "warnings": [{"symbol": "NVDA", "date": "2026-11-22", "rule": "non_session_date"}],
            }
        ],
    }
    data.update(changes)
    return data


def test_run_report_roundtrip() -> None:
    report = RunReport.model_validate(_report())
    dumped = report.model_dump(mode="json")

    assert RunReport.model_validate(dumped) == report
    assert dumped["ingest"][0]["started_at"] == "2026-11-23T22:31:02Z"
    assert dumped["session_date"] == "2026-11-23"


def test_run_report_without_ingest_section() -> None:
    report = RunReport.model_validate({"schema_version": 1, "session_date": "2026-11-23"})

    assert report.ingest == []


def test_run_report_preserves_unknown_sections() -> None:
    signal_section = {"errors": [], "warnings": [{"symbol": "AAPL", "rule": "stale"}]}
    report = RunReport.model_validate(_report(signal=signal_section))

    assert report.model_dump(mode="json")["signal"] == signal_section


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "skipped"),
        ("mode", "partial"),
        ("rewrite_reason", "manual"),
        ("bars_added", -1),
        ("attempts", -1),
        ("symbol", "aapl"),
    ],
)
def test_ingest_ticker_result_enums(field: str, value: Any) -> None:
    with pytest.raises(ValidationError) as excinfo:
        IngestTickerResult.model_validate(_ticker(**{field: value}))

    assert field in str(excinfo.value)


def test_warning_rule_enum() -> None:
    with pytest.raises(ValidationError):
        IngestWarning.model_validate({"symbol": "AAPL", "date": None, "rule": "unknown_rule"})


def test_unchanged_ticker_has_no_mode() -> None:
    result = IngestTickerResult.model_validate(_ticker(status="unchanged", mode=None, bars_added=0))

    assert result.mode is None


INCONSISTENT_TICKERS: dict[str, dict[str, Any]] = {
    "réécrit sans raison": _ticker(history_rewritten=True, rewrite_reason=None),
    "raison sans réécriture": _ticker(history_rewritten=False, rewrite_reason="revision"),
    "échec sans erreur": _ticker(status="failed", error=None),
    "succès avec erreur": _ticker(status="ok", error="boom"),
}


@pytest.mark.parametrize(
    "data", list(INCONSISTENT_TICKERS.values()), ids=list(INCONSISTENT_TICKERS)
)
def test_ingest_ticker_result_consistency(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        IngestTickerResult.model_validate(data)


def _run_with(**changes: Any) -> dict[str, Any]:
    data = _report()
    data["ingest"][0].update(changes)
    return data


INVALID_RUNS: dict[str, dict[str, Any]] = {
    "fin avant début": _run_with(finished_at="2026-11-23T22:30:00Z"),
    "horodatage hors UTC": _run_with(started_at="2026-11-23T23:31:02+01:00"),
    "code de sortie 2": _run_with(exit_code=2),
    "durée négative": _run_with(duration_s=-1.0),
    "clé inconnue dans une exécution": _run_with(extra=1),
}


@pytest.mark.parametrize("data", list(INVALID_RUNS.values()), ids=list(INVALID_RUNS))
def test_ingest_run_rejects_invalid(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        RunReport.model_validate(data)


# --- Section `validate` du rapport de run (F02 — R8) -------------------------------------------


def _validate_run(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "started_at": "2026-11-23T22:33:00Z",
        "finished_at": "2026-11-23T22:33:01Z",
        "duration_s": 1.2,
        "args": {"symbols": None, "all_history": False},
        "exit_code": 1,
        "files_checked": 3,
        "violations": [
            {
                "symbol": "AAPL",
                "date": "2026-11-20",
                "rule": "ohlc_inconsistent",
                "detail": "high 227.0 < max(open, close) 230.95",
            },
            {"symbol": "readme", "date": None, "rule": "unreadable", "detail": "JSON invalide"},
        ],
        "warnings": [
            {
                "symbol": "MSFT",
                "rule": "missing_session",
                "start": "2026-11-17",
                "end": "2026-11-18",
                "value": 2,
            },
            {
                "symbol": "NVDA",
                "rule": "large_move",
                "start": "2026-11-23",
                "end": "2026-11-23",
                "value": 0.6,
            },
            {"symbol": "SPY", "rule": "zero_volume", "start": "2026-11-23", "end": "2026-11-23"},
            {"symbol": "TSLA", "rule": "stale", "start": None, "end": None, "value": 5},
            {"symbol": "META", "rule": "missing_file", "start": None, "end": None},
        ],
    }
    data.update(changes)
    return data


def _warning(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "symbol": "AAPL",
        "rule": "large_move",
        "start": "2026-11-23",
        "end": "2026-11-23",
        "value": 0.6,
    }
    data.update(changes)
    return data


def test_validate_run_accepts_valid_entry() -> None:
    run = ValidateRun.model_validate(_validate_run())

    assert run.exit_code == 1
    assert [v.rule for v in run.violations] == ["ohlc_inconsistent", "unreadable"]
    assert run.violations[1].symbol == "readme"  # nom de fichier quelconque (orphelin)
    assert run.warnings[3].start is None
    assert ValidateRun.model_validate(run.model_dump(mode="json")) == run


def test_validate_run_without_violation_exits_0() -> None:
    run = ValidateRun.model_validate(_validate_run(exit_code=0, violations=[]))

    assert run.exit_code == 0


INVALID_VALIDATE_RUNS: dict[str, dict[str, Any]] = {
    "code 1 sans violation": _validate_run(violations=[]),
    "code 0 avec violation": _validate_run(exit_code=0),
    "code de sortie 2": _validate_run(exit_code=2),
    "fin avant début": _validate_run(finished_at="2026-11-23T22:32:00Z"),
    "horodatage hors UTC": _validate_run(started_at="2026-11-23T23:33:00+01:00"),
    "fichiers vérifiés négatif": _validate_run(files_checked=-1),
    "règle bloquante inconnue": _validate_run(
        violations=[{"symbol": "AAPL", "date": None, "rule": "bad_rule", "detail": "x"}]
    ),
    "règle d'avertissement inconnue": _validate_run(warnings=[_warning(rule="bad_rule")]),
    "début après fin": _validate_run(warnings=[_warning(start="2026-11-24")]),
    "large_move sans dates": _validate_run(warnings=[_warning(start=None, end=None)]),
    "large_move sans fin": _validate_run(warnings=[_warning(end=None)]),
    "stale avec dates": _validate_run(warnings=[_warning(rule="stale")]),
    "missing_file avec dates": _validate_run(warnings=[_warning(rule="missing_file")]),
    "symbole d'avertissement invalide": _validate_run(warnings=[_warning(symbol="aapl")]),
    "clé inconnue": _validate_run(extra=1),
    "argument inconnu": _validate_run(args={"symbols": None, "all_history": False, "full": True}),
}


@pytest.mark.parametrize(
    "data", list(INVALID_VALIDATE_RUNS.values()), ids=list(INVALID_VALIDATE_RUNS)
)
def test_validate_run_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ValidateRun.model_validate(data)


def test_validate_violation_symbol_is_free_text() -> None:
    violation = ValidateViolation.model_validate(
        {"symbol": "readme", "date": None, "rule": "schema", "detail": "bars: champ requis"}
    )

    assert violation.symbol == "readme"


def test_validate_warning_value_is_optional() -> None:
    warning = ValidateWarning.model_validate(
        {"symbol": "SPY", "rule": "zero_volume", "start": "2026-11-23", "end": "2026-11-23"}
    )

    assert warning.value is None


def test_run_report_validate_alias_roundtrip() -> None:
    report = RunReport.model_validate(_report(validate=[_validate_run()]))

    assert report.validate_[0].files_checked == 3
    dumped = report.model_dump(mode="json", by_alias=True)
    assert "validate_" not in dumped
    assert dumped["validate"][0]["exit_code"] == 1
    assert RunReport.model_validate(dumped) == report
    assert "validate_" not in report.model_dump_json(by_alias=True)


def test_run_report_validate_section_is_typed() -> None:
    with pytest.raises(ValidationError):
        RunReport.model_validate(_report(validate=[_validate_run(exit_code=2)]))


def test_existing_ingest_only_report_still_valid() -> None:
    report = RunReport.model_validate(_report())

    assert report.validate_ == []


def test_run_report_dump_exclude_unset_omits_validate() -> None:
    dumped = RunReport.model_validate(_report()).model_dump(
        mode="json", by_alias=True, exclude_unset=True
    )

    assert "validate" not in dumped
    assert dumped == _report()


def test_run_report_defines_validate_without_shadow_warning() -> None:
    """Le champ Python `validate_` (alias JSON `validate`) ne masque pas `BaseModel.validate`."""
    # Sous-processus : recharger le module ici changerait l'identité des classes des autres tests.
    result = subprocess.run(
        [sys.executable, "-W", "error", "-c", "import tradinghelper.schemas"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_run_report_schema_has_optional_validate_section() -> None:
    schema = json.loads(render_json_schemas()["run_report.schema.json"])

    assert "validate" in schema["properties"]
    assert "validate_" not in schema["properties"]
    assert "validate" not in schema.get("required", [])


def test_run_report_requires_schema_version_and_session_date() -> None:
    with pytest.raises(ValidationError) as excinfo:
        RunReport.model_validate({"ingest": []})

    assert "schema_version" in str(excinfo.value)
    assert "session_date" in str(excinfo.value)


# --- Génération des JSON Schemas (`th schemas`) -------------------------------------------------

EXPECTED_SCHEMA_FILES = [
    "baselines.schema.json",
    "export_health.schema.json",
    "export_manifest.schema.json",
    "export_models.schema.json",
    "export_overview.schema.json",
    "export_portfolio.schema.json",
    "export_ticker.schema.json",
    "model_card.schema.json",
    "oos_equity.schema.json",
    "portfolio.schema.json",
    "prices.schema.json",
    "registry.schema.json",
    "run_report.schema.json",
    "signals.schema.json",
]


def test_schema_models_registry() -> None:
    assert {"prices": PricesFile, "run_report": RunReport}.items() <= SCHEMA_MODELS.items()


def test_schema_models_include_export_and_signals() -> None:
    """F08 R4 : contrats §4 (signaux) et §7 (export) générés par `th schemas`."""
    assert {
        "signals": SignalsFile,
        "export_manifest": ManifestFile,
        "export_ticker": TickerFile,
        "export_overview": OverviewFile,
        "export_health": HealthFile,
        "export_portfolio": PortfolioExportFile,
        "export_models": ModelsFile,
    }.items() <= SCHEMA_MODELS.items()
    assert sorted(f"{name}.schema.json" for name in SCHEMA_MODELS) == EXPECTED_SCHEMA_FILES


def test_no_stale_committed_schema() -> None:
    """Chaque fichier de `schemas/` correspond à un modèle (aucun schéma orphelin)."""
    committed = sorted(path.name for path in (REPO_ROOT / "schemas").glob("*.schema.json"))

    assert committed == EXPECTED_SCHEMA_FILES


def test_health_schema_uses_validate_alias() -> None:
    """Le JSON Schema expose la clé `validate` (alias), que les types TS reprendront."""
    schema = json.loads(render_json_schemas()["export_health.schema.json"])

    assert "validate" in schema["$defs"]["HealthRun"]["properties"]
    assert "validate_" not in json.dumps(schema)


def test_render_json_schemas_format() -> None:
    rendered = render_json_schemas()

    assert sorted(rendered) == EXPECTED_SCHEMA_FILES
    for name, text in rendered.items():
        assert text.endswith("}\n"), name
        assert "\r" not in text, name
        schema = json.loads(text)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert text == json.dumps(schema, indent=2, ensure_ascii=False) + "\n", name


def test_prices_schema_requires_every_contract_key() -> None:
    schema = json.loads(render_json_schemas()["prices.schema.json"])

    assert set(schema["required"]) == {
        "schema_version",
        "symbol",
        "currency",
        "source",
        "columns",
        "last_updated",
        "bars",
    }
    assert schema["additionalProperties"] is False


def test_run_report_schema_allows_other_sections() -> None:
    schema = json.loads(render_json_schemas()["run_report.schema.json"])

    assert schema.get("additionalProperties", True) is not False
    assert set(schema["required"]) == {"schema_version", "session_date"}


def test_write_json_schemas_creates_files(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    written = write_json_schemas(out_dir)

    assert sorted(p.name for p in written) == EXPECTED_SCHEMA_FILES
    rendered = render_json_schemas()
    for path in written:
        assert path.read_bytes() == rendered[path.name].encode("utf-8")


def test_generated_schemas_match_committed() -> None:
    """Les fichiers de `schemas/` sont à jour : sinon lancer `uv run th schemas`."""
    for name, text in render_json_schemas().items():
        committed = REPO_ROOT / "schemas" / name
        assert committed.is_file(), f"{name} absent : lancer `uv run th schemas`"
        assert committed.read_bytes() == text.encode("utf-8"), f"{name} désynchronisé"


def test_schemas_command_works_without_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TH_CONFIG_DIR", str(tmp_path / "missing"))
    out_dir = tmp_path / "schemas"

    result = CliRunner().invoke(app, ["schemas", "--out-dir", str(out_dir)])

    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in out_dir.iterdir()) == EXPECTED_SCHEMA_FILES
    assert "prices.schema.json" in result.stdout


# --- Signaux — contrat §4 (F08 T5 ; réutilisés par F07) ------------------------------------------


def _valid_signals() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("4")
    return data


def _signals_with(**changes: Any) -> dict[str, Any]:
    data = _valid_signals()
    data["signals"][0].update(copy.deepcopy(changes))
    return data


def test_signals_file_contract_example_valid() -> None:
    """F07 T2 : signal ML (confiance, explication, `model_id`) et HOLD de baseline (`null`)."""
    ml, baseline = SignalsFile.model_validate(_valid_signals()).signals

    assert ml.action == "BUY"
    assert ml.model_id == "lgbm_dir5_20261122_ab12cd"
    assert ml.explanation is not None
    assert ml.explanation[0].feature == "rsi_14"
    assert baseline.action == "HOLD"
    assert (baseline.confidence, baseline.horizon_days) == (None, None)
    assert (baseline.model_id, baseline.explanation) == (None, None)


def test_signals_contract_example_valid_json_schema() -> None:
    schema = json.loads((REPO_ROOT / "schemas" / "signals.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)

    assert list(Draft202012Validator(schema).iter_errors(_valid_signals())) == []


def test_signals_file_explanation_is_optional() -> None:
    data = _valid_signals()
    del data["signals"][0]["explanation"]

    signal = SignalsFile.model_validate(data).signals[0]

    assert signal.explanation is None


def test_signal_model_id_defaults_to_null() -> None:
    """F07 Q4 : `model_id` absent (fichiers écrits avant F07) → `null`."""
    data = _valid_signals()
    del data["signals"][0]["model_id"]

    assert SignalsFile.model_validate(data).signals[0].model_id is None


def test_signals_file_accepts_hold_and_sell() -> None:
    for action in ("HOLD", "SELL"):
        signal = SignalsFile.model_validate(_signals_with(action=action)).signals[0]
        assert signal.action == action


def test_m1_signal_fixtures_still_valid() -> None:
    """F07 T2 : les fixtures M1 (sans `model_id`) restent conformes au contrat."""
    files = sorted((REPO_ROOT / "tests" / "fixtures" / "export" / "signals").glob("*.json"))
    assert files
    for path in files:
        SignalsFile.model_validate_json(path.read_bytes())


def _without(key: str) -> dict[str, Any]:
    data = _valid_signals()
    del data["signals"][0][key]
    return data


def _signals_list(*pairs: tuple[str, str]) -> dict[str, Any]:
    data = _valid_signals()
    template = data["signals"][1]
    data["signals"] = [{**template, "strategy_id": s, "symbol": sym} for s, sym in pairs]
    return data


def _signals_top_level(**changes: Any) -> dict[str, Any]:
    data = _valid_signals()
    data.update(changes)
    return data


INVALID_SIGNALS: dict[str, dict[str, Any]] = {
    "action_inconnue": _signals_with(action="STRONG_BUY"),
    "confidence_sup_1": _signals_with(confidence=1.01),
    "confidence_negative": _signals_with(confidence=-0.01),
    "confidence_nan": _signals_with(confidence=float("nan")),
    "target_weight_negatif": _signals_with(target_weight=-0.1),
    "target_weight_sup_1": _signals_with(target_weight=1.5),
    "horizon_nul": _signals_with(horizon_days=0),
    "symbole_invalide": _signals_with(symbol="aapl"),
    "cle_inconnue_signal": _signals_with(model="x"),
    "confidence_absente": _without("confidence"),
    "horizon_absent": _without("horizon_days"),
    "model_id_invalide": _signals_with(model_id="lgbm"),
    "non_trie_strategie": _signals_list(("sma_cross", "AAPL"), ("buy_hold", "AAPL")),
    "non_trie_symbole": _signals_list(("sma_cross", "MSFT"), ("sma_cross", "AAPL")),
    "doublon": _signals_list(("sma_cross", "AAPL"), ("sma_cross", "AAPL")),
    "explication_6_entrees": _signals_with(
        explanation=[{"feature": f"f{i}", "contribution": 0.1} for i in range(6)]
    ),
    "cle_inconnue_fichier": _signals_top_level(extra=1),
    "schema_version_2": _signals_top_level(schema_version=2),
    "generated_at_non_utc": _signals_top_level(generated_at="2026-11-23T22:45:00+01:00"),
}


@pytest.mark.parametrize("data", list(INVALID_SIGNALS.values()), ids=list(INVALID_SIGNALS))
def test_signals_file_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SignalsFile.model_validate(data)


# --- Portefeuille fictif — contrat §3 (F04 T3, R15) ----------------------------------------------


def _portfolio_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("3")
    return data


def _portfolio_with(**changes: Any) -> dict[str, Any]:
    data = _portfolio_example()
    data.update(copy.deepcopy(changes))
    return data


def _portfolio_item(key: str, index: int, **changes: Any) -> dict[str, Any]:
    data = _portfolio_example()
    data[key][index].update(copy.deepcopy(changes))
    return data


def _portfolio_empty() -> dict[str, Any]:
    """Portefeuille tout juste créé (`PortfolioState.initial`) : aucune séance simulée."""
    return _portfolio_with(
        as_of=None, cash=10000.0, positions=[], equity_curve=[], trades=[],
        pending_orders=[], events=[],
    )  # fmt: skip


def test_portfolio_contract_example_valid() -> None:
    portfolio = PortfolioFile.model_validate(_portfolio_example())

    (position,) = portfolio.positions
    assert position.last_close == 223.34
    assert portfolio.equity_curve[-1] == (date(2026, 12, 2), 10031.4, 7798.0)
    (trade,) = portfolio.trades
    assert trade.realized_pnl is None
    (event,) = portfolio.events
    assert event.type == "model_switch"
    assert portfolio.seed is None


def test_portfolio_contract_example_valid_json_schema() -> None:
    schema = json.loads((REPO_ROOT / "schemas" / "portfolio.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)

    assert list(Draft202012Validator(schema).iter_errors(_portfolio_example())) == []


def test_portfolio_empty_state_valid() -> None:
    portfolio = PortfolioFile.model_validate(_portfolio_empty())

    assert portfolio.as_of is None
    assert portfolio.equity_curve == []


def test_portfolio_accepts_sell_with_pnl_and_corporate_events() -> None:
    data = _portfolio_with(
        trades=[
            {"date": "2026-12-02", "symbol": "AAPL", "side": "BUY", "qty": 10, "price": 220.1,
             "fees": 1.0, "reason": "rebalance", "realized_pnl": None},
            {"date": "2026-12-02", "symbol": "MSFT", "side": "SELL", "qty": 2, "price": 410.0,
             "fees": 1.0, "reason": "rebalance", "realized_pnl": -12.5},
        ],
        events=[
            {"date": "2026-12-02", "type": "dividend", "symbol": "AAPL", "value": 2.6,
             "from_model_id": None, "to_model_id": None},
            {"date": "2026-12-02", "type": "split", "symbol": "AAPL", "value": 4.0,
             "from_model_id": None, "to_model_id": None},
            {"date": "2026-12-02", "type": "order_cancelled", "symbol": "MSFT", "value": None,
             "from_model_id": None, "to_model_id": None},
        ],
    )  # fmt: skip

    portfolio = PortfolioFile.model_validate(data)

    assert [t.realized_pnl for t in portfolio.trades] == [None, -12.5]
    assert [e.type for e in portfolio.events] == ["dividend", "split", "order_cancelled"]


def _event(**changes: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "date": "2026-12-02", "type": "dividend", "symbol": "AAPL", "value": 2.6,
        "from_model_id": None, "to_model_id": None,
    }  # fmt: skip
    event.update(changes)
    return _portfolio_with(events=[event])


INVALID_PORTFOLIOS: dict[str, dict[str, Any]] = {
    "qty_negative": _portfolio_item("positions", 0, qty=-10),
    "qty_fractionnaire": _portfolio_item("positions", 0, qty=10.5),
    "qty_nulle": _portfolio_item("positions", 0, qty=0),
    "cash_negatif": _portfolio_with(cash=-1.0),
    "cash_nan": _portfolio_with(cash=float("nan")),
    "courbe_2_colonnes": _portfolio_with(equity_curve=[["2026-12-01", 10000.0]]),
    "courbe_dates_non_croissantes": _portfolio_with(
        equity_curve=[["2026-12-02", 10031.4, 7798.0], ["2026-12-02", 10031.4, 7798.0]]
    ),
    "as_of_different_derniere_ligne": _portfolio_with(as_of="2026-12-01"),
    "as_of_null_avec_courbe": _portfolio_with(as_of=None),
    "courbe_avant_inception": _portfolio_with(inception="2026-12-02"),
    "cash_different_derniere_ligne": _portfolio_with(cash=7797.0),
    "invariant_equity": _portfolio_item("positions", 0, last_close=230.0),
    "positions_dupliquees": _portfolio_with(
        positions=[
            {"symbol": "AAPL", "qty": 5, "avg_cost": 220.1, "last_close": 223.34},
            {"symbol": "AAPL", "qty": 5, "avg_cost": 220.1, "last_close": 223.34},
        ]
    ),
    "realized_pnl_sur_buy": _portfolio_item("trades", 0, realized_pnl=3.0),
    "realized_pnl_absent_sur_sell": _portfolio_item("trades", 0, side="SELL"),
    "trade_apres_as_of": _portfolio_item("trades", 0, date="2026-12-03"),
    "trade_qty_nulle": _portfolio_item("trades", 0, qty=0),
    "pending_pas_decide_a_as_of": _portfolio_item("pending_orders", 0, decided_on="2026-12-01"),
    "type_evenement_inconnu": _event(type="merger"),
    "from_model_id_hors_model_switch": _event(from_model_id="lgbm_dir5_20261115_9f8e7d"),
    "model_switch_sans_to_model_id": _portfolio_item("events", 0, to_model_id=None),
    "dividende_sans_montant": _event(value=None),
    "split_sans_symbole": _event(type="split", symbol=None, value=4.0),
    "order_cancelled_avec_valeur": _event(type="order_cancelled", value=1.0),
    "cle_inconnue": _portfolio_with(extra=1),
    "schema_version_2": _portfolio_with(schema_version=2),
}


@pytest.mark.parametrize("data", list(INVALID_PORTFOLIOS.values()), ids=list(INVALID_PORTFOLIOS))
def test_portfolio_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PortfolioFile.model_validate(data)


def test_portfolio_model_registered() -> None:
    assert SCHEMA_MODELS["portfolio"] is PortfolioFile


# --- Export dashboard : fiche ticker et accueil — contrat §7 (F08 T6) ----------------------------

# Blocs JSON du §7, dans l'ordre du contrat.
(
    EXPORT_MANIFEST,
    EXPORT_TICKER,
    EXPORT_OVERVIEW,
    EXPORT_HEALTH,
    EXPORT_PORTFOLIO,
    EXPORT_MODELS,
) = range(6)


def _ticker_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_TICKER)
    return data


def _overview_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_OVERVIEW)
    return data


def test_ticker_file_contract_example_valid() -> None:
    ticker = TickerFile.model_validate(_ticker_example())

    assert ticker.series.close == [230.95, 232.4]
    assert ticker.markers[0].action == "BUY"


def test_export_marker_confidence_nullable() -> None:
    """F07 R17 : marqueur d'une baseline, confiance `null` (§7)."""
    data = _ticker_example()
    data["markers"][0]["confidence"] = None

    assert TickerFile.model_validate(data).markers[0].confidence is None
    del data["markers"][0]["confidence"]
    with pytest.raises(ValidationError):
        TickerFile.model_validate(data)


def test_ticker_series_columns_match_contract() -> None:
    """R6 : colonnes exportées, sans `adj_close` ni milieu de Bollinger."""
    assert list(TickerSeries.model_fields) == [
        "date", "open", "high", "low", "close", "volume",
        "sma20", "sma50", "sma200", "bb_upper", "bb_lower", "rsi14",
    ]  # fmt: skip


def test_ticker_series_accepts_null_warmup() -> None:
    data = _ticker_example()
    data["series"]["sma200"] = [None, None]

    assert TickerFile.model_validate(data).series.sma200 == [None, None]


def test_ticker_series_lengths_must_match() -> None:
    data = _ticker_example()
    data["series"]["rsi14"] = [61.42]

    with pytest.raises(ValidationError, match="longueur"):
        TickerFile.model_validate(data)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("close", float("nan")),
        ("open", float("inf")),
        ("sma20", float("nan")),
        ("rsi14", float("-inf")),
    ],
)
def test_export_floats_reject_nan(column: str, value: float) -> None:
    """R8, R14 : jamais de NaN ni d'infini dans un fichier d'export."""
    data = _ticker_example()
    data["series"][column][0] = value

    with pytest.raises(ValidationError):
        TickerFile.model_validate(data)


def test_overview_change_1d_rejects_nan() -> None:
    data = _overview_example()
    data["tickers"][0]["change_1d"] = float("nan")

    with pytest.raises(ValidationError):
        OverviewFile.model_validate(data)


def test_marker_action_buy_or_sell_only() -> None:
    """R9 : HOLD n'est jamais un marqueur."""
    data = _ticker_example()
    data["markers"][0]["action"] = "HOLD"

    with pytest.raises(ValidationError):
        TickerFile.model_validate(data)


def test_ticker_volume_is_non_negative_int() -> None:
    data = _ticker_example()
    data["series"]["volume"][0] = -1

    with pytest.raises(ValidationError):
        TickerFile.model_validate(data)


def test_overview_contract_example_valid() -> None:
    overview = OverviewFile.model_validate(_overview_example())

    assert overview.tickers[0].spark[-1] == 232.4
    assert overview.leaderboard == []
    assert overview.latest_signals == []
    assert overview.kpis.best_strategy_30d is None


def test_overview_spark_max_60() -> None:
    data = _overview_example()
    data["tickers"][0]["spark"] = [100.0] * (SPARK_LENGTH + 1)

    with pytest.raises(ValidationError):
        OverviewFile.model_validate(data)


def test_overview_m3_rows_typed() -> None:
    """Sections M3 vides en M1 mais typées (R16) : une ligne de leaderboard et un signal enrichi."""
    data = _overview_example()
    data["leaderboard"] = [
        {"strategy_id": "buy_hold", "kind": "baseline", "equity": 10234.56, "return_30d": 0.0123,
         "sharpe_oos": 0.9, "random_percentile": 0.55}
    ]  # fmt: skip
    signal = dict(
        _valid_signals()["signals"][0], model_id="lgbm_dir5_20261122_ab12cd", sharpe_oos=1.1
    )
    data["latest_signals"] = [signal]

    overview = OverviewFile.model_validate(data)

    assert overview.leaderboard[0].kind == "baseline"
    assert overview.latest_signals[0].model_id == "lgbm_dir5_20261122_ab12cd"


def test_leaderboard_equity_nullable() -> None:
    """R16 : `equity` nul avant la première séance du portefeuille, mais toujours présent."""
    data = _overview_example()
    row = {"strategy_id": "lgbm_dir5", "kind": "model", "equity": None, "return_30d": None,
           "sharpe_oos": None, "random_percentile": None}  # fmt: skip
    data["leaderboard"] = [row]

    assert OverviewFile.model_validate(data).leaderboard[0].equity is None
    del row["equity"]
    with pytest.raises(ValidationError, match="equity"):
        OverviewFile.model_validate(data)


def test_export_signal_extends_signal() -> None:
    """P8 : un signal exporté est un signal du §4 plus le modèle et sa performance."""
    assert issubclass(ExportSignal, Signal)
    assert {"model_id", "sharpe_oos"} <= set(ExportSignal.model_fields)
    with pytest.raises(ValidationError):  # champs P8 obligatoires (nuls autorisés)
        ExportSignal.model_validate(_valid_signals()["signals"][0])


# --- Export dashboard : manifest et santé — contrat §7 (F08 T7) ----------------------------------


def _manifest_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_MANIFEST)
    return data


def _health_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_HEALTH)
    return data


def test_manifest_contract_example_valid() -> None:
    manifest = ManifestFile.model_validate(_manifest_example())

    benchmark = manifest.tickers[-1]
    assert (benchmark.symbol, benchmark.name, benchmark.sector) == ("SPY", "SPY", None)
    assert benchmark.benchmark is True
    assert manifest.strategies == []


def test_manifest_m3_strategy_typed() -> None:
    data = _manifest_example()
    data["strategies"] = [
        {"id": "lgbm_dir5_v3", "kind": "model", "model_id": "lgbm_dir5_20261122_ab12cd",
         "sharpe_oos": 1.1},
        {"id": "buy_hold", "kind": "baseline", "model_id": None, "sharpe_oos": None},
    ]  # fmt: skip

    assert [s.kind for s in ManifestFile.model_validate(data).strategies] == ["model", "baseline"]


def _manifest_files(*paths: str) -> dict[str, Any]:
    data = _manifest_example()
    data["files"] = [{"path": p, "sha256": "0123456789abcdef", "bytes": 1} for p in paths]
    return data


@pytest.mark.parametrize(
    "paths",
    [
        ("tickers/AAPL.json", "health.json"),  # non trié
        ("health.json", "health.json"),  # doublon
        ("health.json", "manifest.json"),  # le manifest ne se liste pas lui-même
        ("/health.json",),  # chemin absolu
        (r"tickers\AAPL.json",),  # séparateur Windows
    ],
    ids=["unsorted", "duplicate", "self", "absolute", "backslash"],
)
def test_manifest_files_sorted_and_unique(paths: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        ManifestFile.model_validate(_manifest_files(*paths))


def test_manifest_files_accepts_dotted_symbol() -> None:
    manifest = ManifestFile.model_validate(_manifest_files("health.json", "tickers/BRK.B.json"))

    assert [f.path for f in manifest.files] == ["health.json", "tickers/BRK.B.json"]


@pytest.mark.parametrize("sha", ["0123456789ABCDEF", "0123456789abcde", "0123456789abcdef0", "xyz"])
def test_manifest_sha256_16_hex(sha: str) -> None:
    data = _manifest_example()
    data["files"][0]["sha256"] = sha

    with pytest.raises(ValidationError):
        ManifestFile.model_validate(data)


@pytest.mark.parametrize(
    ("git_sha", "valid"),
    [
        (None, True),
        ("430115d", True),
        ("430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7", True),
        ("430115d…", False),
        ("430115", False),
        ("HEAD", False),
    ],
)
def test_manifest_git_sha_pattern_or_null(git_sha: str | None, valid: bool) -> None:
    data = _manifest_example()
    data["git_sha"] = git_sha

    if valid:
        assert ManifestFile.model_validate(data).git_sha == git_sha
    else:
        with pytest.raises(ValidationError):
            ManifestFile.model_validate(data)


def test_manifest_tickers_unique() -> None:
    data = _manifest_example()
    data["tickers"].append(copy.deepcopy(data["tickers"][0]))

    with pytest.raises(ValidationError, match="dupliqué"):
        ManifestFile.model_validate(data)


def test_health_contract_example_valid() -> None:
    health = HealthFile.model_validate(_health_example())

    assert health.runs[0].validate_ is not None
    assert health.runs[0].ingest is not None
    assert health.runs[0].ingest.history_rewritten == ["AAPL"]
    assert health.quality_warnings[0].rule == "large_move"
    paper = health.runs[0].paper
    assert paper is not None
    assert (paper.exit_code, paper.advanced, paper.failed) == (0, 5, [])


def test_health_run_paper_optional_null() -> None:
    """R12 `[M3]` : `paper` toujours présent, `null` quand le rapport n'a pas de section `paper`."""
    run = _health_example()["runs"][0]
    run["paper"] = None

    dumped = HealthRun.model_validate(run).model_dump(mode="json", by_alias=True)

    assert dumped["paper"] is None
    del run["paper"]
    with pytest.raises(ValidationError, match="paper"):
        HealthRun.model_validate(run)


@pytest.mark.parametrize(
    "failed",
    [["sma_cross", "buy_hold"], ["buy_hold", "buy_hold"]],
    ids=["unsorted", "duplicate"],
)
def test_health_paper_failed_sorted_unique(failed: list[str]) -> None:
    paper = dict(_health_example()["runs"][0]["paper"], exit_code=1, failed=failed)

    with pytest.raises(ValidationError, match="failed"):
        HealthPaper.model_validate(paper)


@pytest.mark.parametrize(
    "changes",
    [
        {"exit_code": 1},
        {"exit_code": 0, "failed": ["buy_hold"]},
        {"exit_code": 0, "signal_date": None, "signals_written": False},
        {"exit_code": 1, "signal_date": None, "signals_written": True},
    ],
    ids=[
        "code_1_without_failure",
        "failure_with_code_0",
        "no_date_with_code_0",
        "signals_without_date",
    ],
)
def test_health_paper_consistent_like_paper_run(changes: dict[str, Any]) -> None:
    """Même cohérence que `PaperRun` (§6) : code 1 ⇔ `signal_date` nul ou stratégie en échec."""
    paper = dict(_health_example()["runs"][0]["paper"], **changes)

    with pytest.raises(ValidationError):
        HealthPaper.model_validate(paper)


@pytest.mark.parametrize(
    "ticker",
    [
        {"symbol": "TSLA", "last_date": None, "sessions_behind": None, "stale": False},
        {"symbol": "TSLA", "last_date": None, "sessions_behind": 3, "stale": True},
        {"symbol": "TSLA", "last_date": "2026-11-23", "sessions_behind": None, "stale": False},
    ],
    ids=["missing_not_stale", "missing_with_lag", "file_without_lag"],
)
def test_health_ticker_without_file_must_be_stale(ticker: dict[str, Any]) -> None:
    """R12 : sans fichier, `last_date` et `sessions_behind` nuls et `stale: true`."""
    data = _health_example()
    data["tickers"] = [ticker]

    with pytest.raises(ValidationError):
        HealthFile.model_validate(data)


def test_health_run_validate_alias_roundtrip() -> None:
    """Clé JSON `validate` (champ Python `validate_`), jamais `validate_` dans la sortie."""
    run = _health_example()["runs"][0]

    dumped = HealthRun.model_validate(run).model_dump(mode="json", by_alias=True)

    assert dumped == run
    assert "validate_" not in json.dumps(dumped)


def test_health_run_defines_validate_without_shadow_warning() -> None:
    code = "import warnings; warnings.simplefilter('error'); import tradinghelper.schemas"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr


def _health_runs(count: int) -> list[dict[str, Any]]:
    base = _health_example()["runs"][0]
    return [dict(copy.deepcopy(base), session_date=f"2026-11-{30 - i:02d}") for i in range(count)]


def test_health_limits() -> None:
    """R12 : au plus 10 rapports et 100 avertissements."""
    data = _health_example()
    data["runs"] = _health_runs(HEALTH_RUNS)
    HealthFile.model_validate(data)

    data["runs"] = _health_runs(HEALTH_RUNS + 1)
    with pytest.raises(ValidationError):
        HealthFile.model_validate(data)

    data = _health_example()
    data["quality_warnings"] = data["quality_warnings"] * (MAX_QUALITY_WARNINGS + 1)
    with pytest.raises(ValidationError):
        HealthFile.model_validate(data)


def test_health_runs_sorted_by_session_desc() -> None:
    data = _health_example()
    data["runs"] = list(reversed(_health_runs(3)))

    with pytest.raises(ValidationError, match="décroissant"):
        HealthFile.model_validate(data)


# --- `portfolios/{strategy_id}.json` (F08 R17, T26) ---------------------------------------------


def _portfolio_export_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_PORTFOLIO)
    return data


def _trade(day: str) -> dict[str, Any]:
    return {
        "date": day, "symbol": "AAPL", "side": "BUY", "qty": 1, "price": 220.1, "fees": 1.0,
        "reason": "signal p=0.67", "realized_pnl": None,
    }  # fmt: skip


def _dividend(day: str) -> dict[str, Any]:
    return {
        "date": day, "type": "dividend", "symbol": "AAPL", "value": 2.5,
        "from_model_id": None, "to_model_id": None,
    }  # fmt: skip


def test_portfolio_export_example_valid() -> None:
    """Exemple du contrat §7 accepté, métriques complètes (F04 R18)."""
    file = PortfolioExportFile.model_validate(_portfolio_export_example())

    assert file.kind == "model"
    assert file.model_id == "lgbm_dir5_20261204_ab12cd"
    assert file.equity.drawdown[-1] == -0.0044
    assert file.positions[0].weight == 0.2236
    assert file.events[0].type == "model_switch"
    assert file.metrics.max_drawdown_duration == 1


@pytest.mark.parametrize("column", ["date", "equity", "drawdown"])
def test_portfolio_export_columns_same_length(column: str) -> None:
    data = _portfolio_export_example()
    data["equity"][column] = data["equity"][column][:-1]

    with pytest.raises(ValidationError, match="longueur"):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_as_of_is_last_date() -> None:
    data = _portfolio_export_example()
    data["as_of"] = "2026-12-07"

    with pytest.raises(ValidationError, match="as_of"):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_without_session() -> None:
    """Avant la première séance : `as_of` nul, colonnes vides, aucune position."""
    data = _portfolio_export_example()
    data.update(as_of=None, cash=10000.0, positions=[], trades=[], trades_total=0,
                pending_orders=[], events=[], events_total=0, metrics={})  # fmt: skip
    data["equity"] = {"date": [], "equity": [], "drawdown": []}

    file = PortfolioExportFile.model_validate(data)

    assert file.as_of is None
    data["as_of"] = "2026-12-04"
    with pytest.raises(ValidationError, match="as_of"):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_trades_max_250() -> None:
    data = _portfolio_export_example()
    data["trades"] = [_trade("2026-12-07")] * MAX_EXPORT_TRADES
    data["trades_total"] = 400
    PortfolioExportFile.model_validate(data)

    data["trades"] = [_trade("2026-12-07")] * (MAX_EXPORT_TRADES + 1)
    with pytest.raises(ValidationError):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_events_limit_excludes_model_switch() -> None:
    """Tous les `model_switch` plus `MAX_EXPORT_EVENTS` autres événements au plus."""
    data = _portfolio_export_example()
    data["events"] = [*data["events"], *[_dividend("2026-12-08")] * MAX_EXPORT_EVENTS]
    data["events_total"] = 500
    PortfolioExportFile.model_validate(data)

    data["events"].append(_dividend("2026-12-08"))
    with pytest.raises(ValidationError, match="événements"):
        PortfolioExportFile.model_validate(data)


@pytest.mark.parametrize("field", ["trades", "events"])
def test_portfolio_export_totals_not_below_lengths(field: str) -> None:
    data = _portfolio_export_example()
    data[f"{field}_total"] = len(data[field]) - 1

    with pytest.raises(ValidationError, match=f"{field}_total"):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_baseline_has_no_model() -> None:
    data = _portfolio_export_example()
    data["kind"] = "baseline"

    with pytest.raises(ValidationError, match="model_id"):
        PortfolioExportFile.model_validate(data)


@pytest.mark.parametrize(
    ("path", "value"),
    [(("equity", "equity", 0), "nan"), (("equity", "drawdown", 1), "inf"), (("cash",), "nan")],
    ids=["equity", "drawdown", "cash"],
)
def test_portfolio_export_rejects_nan(path: tuple[Any, ...], value: str) -> None:
    data = _portfolio_export_example()
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = float(value)

    with pytest.raises(ValidationError):
        PortfolioExportFile.model_validate(data)


def test_portfolio_export_drawdown_not_positive() -> None:
    data = _portfolio_export_example()
    data["equity"]["drawdown"][1] = 0.01

    with pytest.raises(ValidationError):
        PortfolioExportFile.model_validate(data)


# --- `models.json` (F08 R18, T27) ---------------------------------------------------------------


def _models_example() -> dict[str, Any]:
    data: dict[str, Any] = _contract_example("7", EXPORT_MODELS)
    return data


def _second_model(data: dict[str, Any], model_id: str, session: str) -> dict[str, Any]:
    model = copy.deepcopy(data["families"][0]["models"][0])
    card = model["card"]
    card["model_id"], card["session"] = model_id, session
    card["train_period"][1] = card["oos_period"][1] = card["segments"][-1]["test_end"] = session
    return model


def test_models_file_example_valid() -> None:
    """Exemple du contrat §7 : card complète du §5, promotion, distribution et calibration."""
    models = ModelsFile.model_validate(_models_example())

    assert models.reference is not None
    assert [b.strategy_id for b in models.reference.baselines] == ["buy_hold", "random_s42"]
    assert models.reference.random.percentiles["sharpe"].p50 == 0.66
    family = models.families[0]
    assert (family.family, family.champion) == ("lgbm_dir5", None)
    assert family.models[0].card.metrics_oos.calibration[0].n == 29920


def test_models_file_empty_valid() -> None:
    """Sans source (R13, Q13) : `reference` nul et aucune famille."""
    models = ModelsFile.model_validate(
        {"schema_version": 1, "ranking_metric": "sharpe", "reference": None, "families": []}
    )

    assert models.families == []


def test_models_file_rejects_unsorted_families() -> None:
    data = _models_example()
    other = copy.deepcopy(data["families"][0])
    other["family"] = "aaa_first"
    other["models"] = []
    data["families"].append(other)

    with pytest.raises(ValidationError, match="families"):
        ModelsFile.model_validate(data)


def test_models_file_models_sorted_by_session_desc() -> None:
    data = _models_example()
    newer = _second_model(data, "lgbm_dir5_20261211_0a1b2c", "2026-12-11")
    data["families"][0]["models"] = [newer, data["families"][0]["models"][0]]
    ModelsFile.model_validate(data)

    data["families"][0]["models"].reverse()
    with pytest.raises(ValidationError, match="décroissante"):
        ModelsFile.model_validate(data)


def test_models_file_rejects_champion_mismatch() -> None:
    """`champion` désigne le modèle de statut `champion` (modèle supprimé : jamais exporté)."""
    data = _models_example()
    data["families"][0]["champion"] = "lgbm_dir5_20261204_55c0e9"

    with pytest.raises(ValidationError, match="champion"):
        ModelsFile.model_validate(data)

    data["families"][0]["models"][0]["status"] = "champion"
    ModelsFile.model_validate(data)


def test_models_file_rejects_card_of_other_family() -> None:
    data = _models_example()
    data["families"][0]["family"] = "other"

    with pytest.raises(ValidationError, match="famille"):
        ModelsFile.model_validate(data)


@pytest.mark.parametrize("value", [-0.01, 1.01])
def test_export_baseline_percentile_in_unit_interval(value: float) -> None:
    data = _models_example()
    data["reference"]["baselines"][0]["random_percentile"] = value

    with pytest.raises(ValidationError):
        ModelsFile.model_validate(data)


def test_models_file_random_percentiles_complete() -> None:
    """Une boîte à moustaches par métrique de F04 R18 (F09 R21)."""
    data = _models_example()
    del data["reference"]["random"]["percentiles"]["beta"]

    with pytest.raises(ValidationError, match="beta"):
        ModelsFile.model_validate(data)


def test_models_file_reference_baselines_sorted() -> None:
    data = _models_example()
    data["reference"]["baselines"].reverse()

    with pytest.raises(ValidationError, match="baselines"):
        ModelsFile.model_validate(data)


# --- Sorties de l'export validées par les JSON Schemas (F08 T18) ---------------------------------


def _schema_for(path: str) -> str:
    if path.startswith("tickers/"):
        return "export_ticker.schema.json"
    if path.startswith("portfolios/"):
        return "export_portfolio.schema.json"
    return f"export_{path.removesuffix('.json')}.schema.json"


@pytest.mark.parametrize("scenario", ["m1", "m3"])
def test_export_outputs_match_json_schemas(scenario: str) -> None:
    """R1, R4 : chaque fichier produit est valide pour son JSON Schema (Draft 2020-12) de
    `schemas/`, en plus de son modèle pydantic (validé à la construction) ; M3 : portefeuilles
    et `models.json` du scénario `tests/fixtures/export/m3/`."""
    files = sample_export_files() if scenario == "m1" else sample_m3_export_files()

    expected = [
        "export_health.schema.json", "export_manifest.schema.json", "export_models.schema.json",
        "export_overview.schema.json", "export_ticker.schema.json",
    ]  # fmt: skip
    if scenario == "m3":
        expected.insert(4, "export_portfolio.schema.json")
    assert sorted({_schema_for(path) for path in files}) == expected
    for path, content in files.items():
        schema = json.loads((REPO_ROOT / "schemas" / _schema_for(path)).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema).iter_errors(json.loads(content)))
        assert errors == [], f"{path} : {errors[0].message}"


def test_json_schema_detects_contract_violation() -> None:
    """Garde-fou : le validateur détecte bien un fichier hors contrat (colonne manquante)."""
    ticker = json.loads(sample_export_files()["tickers/AAPL.json"])
    del ticker["series"]["rsi14"]
    schema = json.loads((REPO_ROOT / "schemas" / "export_ticker.schema.json").read_text("utf-8"))

    assert list(Draft202012Validator(schema).iter_errors(ticker))


# --- Backtests de référence — `data/backtests/baselines.json` (contrat §8, F05 T4) ---------------

METRIC_NAMES = list(Metrics.model_fields)


def _metrics(value: float) -> dict[str, Any]:
    """Toutes les métriques renseignées (`max_drawdown_duration` entier) sauf `hit_rate`."""
    data: dict[str, Any] = {name: value for name in METRIC_NAMES}
    data["max_drawdown_duration"] = 12
    data["hit_rate"] = None
    return data


def _percentiles(values: list[float | None]) -> dict[str, float | None]:
    return dict(zip(["p5", "p25", "p50", "p75", "p95"], values, strict=True))


def _baselines_example() -> dict[str, Any]:
    seeds = [0, 1, 2]
    metric_values: dict[str, list[float | None]] = {name: [0.1, 0.3, 0.2] for name in METRIC_NAMES}
    metric_values["hit_rate"] = [None, 0.5, None]
    percentiles = {name: _percentiles([0.11, 0.15, 0.2, 0.25, 0.29]) for name in METRIC_NAMES}
    percentiles["hit_rate"] = _percentiles([0.5] * 5)
    return {
        "schema_version": 1,
        "generated_at": "2026-12-05T03:20:41Z",
        "git_sha": "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7",
        "data_hash": "sha256:" + "ab" * 32,
        "period": ["2015-01-02", "2026-12-04"],
        "config": {
            "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
            "slippage_bps": 5.0, "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5,
        },
        "baselines": [
            {"strategy_id": "buy_hold", "type": "buy_hold", "seed": None, "metrics": _metrics(0.1)},
            {"strategy_id": "random_s42", "type": "random_trader", "seed": 42,
             "metrics": _metrics(0.05)},
        ],
        "random": {
            "p_trade": 0.1,
            "seeds": seeds,
            "metrics": metric_values,
            "percentiles": percentiles,
        },
    }  # fmt: skip


def _baselines_with(path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    data = _baselines_example()
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = copy.deepcopy(value)
    return data


def _baselines_without(path: tuple[str, ...]) -> dict[str, Any]:
    data = _baselines_example()
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    return data


def test_baselines_file_valid_instance() -> None:
    baselines = BaselinesFile.model_validate(_baselines_example())

    assert baselines.period == (date(2015, 1, 2), date(2026, 12, 4))
    assert [b.strategy_id for b in baselines.baselines] == ["buy_hold", "random_s42"]
    assert baselines.baselines[0].metrics.max_drawdown_duration == 12
    assert baselines.random.metrics["hit_rate"] == [None, 0.5, None]
    assert baselines.random.percentiles["sharpe"].p50 == 0.2
    dumped = baselines.model_dump(mode="json")
    assert BaselinesFile.model_validate(dumped) == baselines
    assert dumped["generated_at"] == "2026-12-05T03:20:41Z"


def test_baselines_git_sha_may_be_null() -> None:
    assert BaselinesFile.model_validate(_baselines_with(("git_sha",), None)).git_sha is None


def test_baselines_all_null_percentiles_accepted() -> None:
    data = _baselines_with(("random", "percentiles", "hit_rate"), _percentiles([None] * 5))
    data["random"]["metrics"]["hit_rate"] = [None, None, None]

    assert BaselinesFile.model_validate(data).random.percentiles["hit_rate"].p95 is None


def test_simulation_config_mirrors_backtest_config() -> None:
    """Le contrat §8 recopie toute la config de simulation : aucune clé oubliée ni inventée."""
    assert list(SimulationConfig.model_fields) == list(BacktestConfig.model_fields)


INVALID_BASELINES: dict[str, dict[str, Any]] = {
    "liste_metrique_longueur_seeds": _baselines_with(("random", "metrics", "sharpe"), [0.1, 0.2]),
    "metrique_manquante_random": _baselines_without(("random", "metrics", "sharpe")),
    "percentile_manquant": _baselines_without(("random", "percentiles", "sharpe")),
    "metrique_inconnue_random": _baselines_with(("random", "metrics", "omega"), [0.1, 0.2, 0.3]),
    "metrique_inconnue_baseline": _baselines_with(("baselines", 0, "metrics", "omega"), 1.0),
    "periode_inversee": _baselines_with(("period",), ["2026-12-04", "2015-01-02"]),
    "data_hash_sans_prefixe": _baselines_with(("data_hash",), "ab" * 32),
    "data_hash_trop_court": _baselines_with(("data_hash",), "sha256:abcd"),
    "data_hash_majuscules": _baselines_with(("data_hash",), "sha256:" + "AB" * 32),
    "nan_metrique_random": _baselines_with(("random", "metrics", "cagr"), [0.1, float("nan"), 0.2]),
    "nan_metrique_baseline": _baselines_with(("baselines", 0, "metrics", "cagr"), float("nan")),
    "nan_percentile": _baselines_with(("random", "percentiles", "cagr", "p50"), float("inf")),
    "percentiles_decroissants": _baselines_with(
        ("random", "percentiles", "cagr"), _percentiles([0.3, 0.2, 0.2, 0.25, 0.29])
    ),
    "percentiles_partiellement_nuls": _baselines_with(
        ("random", "percentiles", "cagr"), _percentiles([None, 0.2, 0.2, 0.25, 0.29])
    ),
    "seeds_vides": _baselines_with(("random", "seeds"), []),
    "seeds_dupliques": _baselines_with(("random", "seeds"), [0, 0, 2]),
    "seed_negatif": _baselines_with(("random", "seeds"), [-1, 0, 1]),
    "p_trade_nul": _baselines_with(("random", "p_trade"), 0.0),
    "p_trade_sup_1": _baselines_with(("random", "p_trade"), 1.5),
    "sans_buy_hold": _baselines_with(("baselines", 0, "strategy_id"), "buy_and_hold"),
    "baselines_non_triees": _baselines_with(
        ("baselines",), list(reversed(_baselines_example()["baselines"]))
    ),
    "baseline_dupliquee": _baselines_with(
        ("baselines",), [_baselines_example()["baselines"][0]] * 2
    ),
    "generated_at_non_utc": _baselines_with(("generated_at",), "2026-12-05T03:20:41+01:00"),
    "config_cle_manquante": _baselines_without(("config", "train_years")),
    "cle_inconnue": _baselines_with(("extra",), 1),
    "schema_version_2": _baselines_with(("schema_version",), 2),
}


@pytest.mark.parametrize("data", list(INVALID_BASELINES.values()), ids=list(INVALID_BASELINES))
def test_baselines_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        BaselinesFile.model_validate(data)


def test_baselines_model_registered() -> None:
    assert SCHEMA_MODELS["baselines"] is BaselinesFile


def test_baselines_file_validates_json_schema() -> None:
    schema = json.loads((REPO_ROOT / "schemas" / "baselines.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    valid = BaselinesFile.model_validate(_baselines_example()).model_dump(mode="json")

    assert list(Draft202012Validator(schema).iter_errors(valid)) == []
    assert list(Draft202012Validator(schema).iter_errors(INVALID_BASELINES["seeds_vides"]))


# --- Registre de modèles — `models/registry/` (contrat §5, F06 T3) ------------------------------

MODEL_ID = "lgbm_dir5_20261204_ab12cd"
PREVIOUS_ID = "lgbm_dir5_20261127_77aa01"


def _model_card_example() -> dict[str, Any]:
    """Model card valide (contrat §5) : deux segments contigus, 20 prédictions en 2 classes."""
    return {
        "schema_version": 1,
        "model_id": MODEL_ID,
        "family": "lgbm_dir5",
        "created_at": "2026-12-05T03:10:00Z",
        "session": "2026-12-04",
        "git_sha": "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7",
        "data_hash": "sha256:" + "ab" * 32,
        "recipe_hash": "sha256:" + "9c" * 32,
        "feature_set_version": 1,
        "features": ["ret_1", "ret_5", "rsi_14"],
        "seed": 42,
        "params": {
            "h": 5, "threshold": 0.0, "buy_threshold": 0.55, "sell_threshold": 0.45,
            "max_weight": 0.15, "test_months": 3, "val_months": 6,
            "hyperparams": {"num_leaves": 31, "learning_rate": 0.05, "num_boost_round": 1000,
                            "early_stopping_rounds": 50, "num_threads": 4},
        },
        "backtest_config": {
            "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
            "slippage_bps": 5.0, "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5,
        },
        "train_period": ["2021-12-06", "2026-12-04"],
        "n_iter": 212,
        "oos_period": ["2026-07-01", "2026-12-04"],
        "segments": [
            {"train_start": "2021-07-01", "train_end": "2026-06-30", "test_start": "2026-07-01",
             "test_end": "2026-09-30", "n_iter": 187},
            {"train_start": "2021-10-01", "train_end": "2026-09-30", "test_start": "2026-10-01",
             "test_end": "2026-12-04", "n_iter": 201},
        ],
        "metrics_oos": {
            "financial": _metrics(0.1),
            "ml": {"auc": 0.531, "log_loss": 0.6912, "accuracy": 0.521, "n_predictions": 20,
                   "positive_rate": 0.55},
            "calibration": [
                {"p_mean": 0.44, "observed": 0.4, "n": 10},
                {"p_mean": 0.58, "observed": 0.7, "n": 10},
            ],
        },
    }  # fmt: skip


def _promotion(promoted: bool, failed: list[str]) -> dict[str, Any]:
    return {
        "evaluated_on": "2026-12-04", "promoted": promoted, "random_percentile": 0.91,
        "common_period": ["2015-01-02", "2026-11-27"], "sharpe_common": 0.92,
        "champion_sharpe_common": 0.90, "refresh": True, "failed": failed,
    }  # fmt: skip


def _registry_example() -> dict[str, Any]:
    """Registre valide : un ancien champion retiré, le nouveau champion, un historique cohérent."""
    return {
        "schema_version": 1,
        "families": {
            "lgbm_dir5": {
                "champion": MODEL_ID,
                "models": [
                    {"model_id": PREVIOUS_ID, "session": "2026-11-27", "status": "retired",
                     "deleted": False, "promotion": None},
                    {"model_id": MODEL_ID, "session": "2026-12-04", "status": "champion",
                     "deleted": False, "promotion": _promotion(True, [])},
                ],
            }
        },
        "history": [
            {"session": "2026-11-27", "family": "lgbm_dir5", "from_model_id": None,
             "to_model_id": PREVIOUS_ID},
            {"session": "2026-12-04", "family": "lgbm_dir5", "from_model_id": PREVIOUS_ID,
             "to_model_id": MODEL_ID},
        ],
    }  # fmt: skip


def _set(data: dict[str, Any], path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    data = copy.deepcopy(data)
    target: Any = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = copy.deepcopy(value)
    return data


def _card_with(path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    return _set(_model_card_example(), path, value)


def _registry_with(path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    return _set(_registry_example(), path, value)


def test_model_card_valid_instance() -> None:
    card = ModelCard.model_validate(_model_card_example())

    assert card.session == date(2026, 12, 4)
    assert card.params.hyperparams["num_leaves"] == 31
    assert card.metrics_oos.ml.n_predictions == 20
    assert [s.n_iter for s in card.segments] == [187, 201]
    dumped = card.model_dump(mode="json")
    assert ModelCard.model_validate(dumped) == card
    assert dumped["created_at"] == "2026-12-05T03:10:00Z"
    assert list(dumped) == list(_model_card_example())  # ordre des clés du contrat


def test_model_card_git_sha_and_auc_may_be_null() -> None:
    data = _card_with(("git_sha",), None)
    data["metrics_oos"]["ml"]["auc"] = None

    card = ModelCard.model_validate(data)

    assert card.git_sha is None
    assert card.metrics_oos.ml.auc is None


INVALID_MODEL_CARDS: dict[str, dict[str, Any]] = {
    "statut_present": _card_with(("status",), "champion"),
    "schema_version_2": _card_with(("schema_version",), 2),
    "data_hash_sans_prefixe": _card_with(("data_hash",), "ab" * 32),
    "recipe_hash_sans_prefixe": _card_with(("recipe_hash",), "9c" * 32),
    "created_at_sans_fuseau": _card_with(("created_at",), "2026-12-05T03:10:00"),
    "model_id_famille_differente": _card_with(("model_id",), "logreg_dir5_20261204_ab12cd"),
    "model_id_seance_differente": _card_with(("model_id",), "lgbm_dir5_20261127_ab12cd"),
    "model_id_mal_forme": _card_with(("model_id",), "lgbm_dir5_ab12cd"),
    "train_period_inversee": _card_with(("train_period",), ["2026-12-04", "2021-12-06"]),
    "train_period_fin_differente": _card_with(("train_period",), ["2021-12-06", "2026-12-03"]),
    "oos_period_inversee": _card_with(("oos_period",), ["2026-12-04", "2026-07-01"]),
    "oos_period_debut_different": _card_with(("oos_period",), ["2026-06-30", "2026-12-04"]),
    "segments_vides": _card_with(("segments",), []),
    "segments_chevauchants": _set(
        _card_with(("segments", 1, "train_end"), "2026-09-14"),
        ("segments", 1, "test_start"),
        "2026-09-15",
    ),
    "segment_train_apres_test": _card_with(("segments", 0, "train_end"), "2026-07-01"),
    "nan_metrique_financiere": _card_with(("metrics_oos", "financial", "cagr"), float("nan")),
    "auc_hors_unite": _card_with(("metrics_oos", "ml", "auc"), 1.2),
    "calibration_n_nul": _card_with(("metrics_oos", "calibration", 0, "n"), 0),
    "calibration_somme_differente": _card_with(("metrics_oos", "calibration", 0, "n"), 9),
    "calibration_vide": _card_with(("metrics_oos", "calibration"), []),
    "calibration_trop_de_classes": _card_with(
        ("metrics_oos", "calibration"), [{"p_mean": 0.5, "observed": 0.5, "n": 2}] * 11
    ),
    "seuils_incoherents": _card_with(("params", "sell_threshold"), 0.6),
    "max_weight_nul": _card_with(("params", "max_weight"), 0.0),
    "features_dupliquees": _card_with(("features",), ["ret_1", "ret_1"]),
    "seed_negatif": _card_with(("seed",), -1),
    "n_iter_nul": _card_with(("n_iter",), 0),
}


@pytest.mark.parametrize("data", list(INVALID_MODEL_CARDS.values()), ids=list(INVALID_MODEL_CARDS))
def test_model_card_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ModelCard.model_validate(data)


def _oos_equity_example() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "model_id": MODEL_ID,
        "equity_curve": [["2026-07-01", 10000.0, 10000.0], ["2026-07-02", 9987.4, 412.33]],
    }


def test_oos_equity_valid_instance() -> None:
    curve = OosEquityFile.model_validate(_oos_equity_example())

    assert curve.equity_curve[1] == (date(2026, 7, 2), 9987.4, 412.33)
    assert OosEquityFile.model_validate(curve.model_dump(mode="json")) == curve


@pytest.mark.parametrize(
    "curve",
    [
        [],
        [["2026-07-02", 1.0, 1.0], ["2026-07-01", 1.0, 1.0]],
        [["2026-07-01", 1.0, 1.0], ["2026-07-01", 1.0, 1.0]],
        [["2026-07-01", -1.0, 1.0]],
    ],
    ids=["vide", "decroissante", "doublon", "equity_negative"],
)
def test_oos_equity_dates_increasing(curve: list[Any]) -> None:
    with pytest.raises(ValidationError):
        OosEquityFile.model_validate({**_oos_equity_example(), "equity_curve": curve})


def test_registry_valid_instance() -> None:
    registry = Registry.model_validate(_registry_example())
    family = registry.families["lgbm_dir5"]

    assert family.champion == MODEL_ID
    assert [m.status for m in family.models] == ["retired", "champion"]
    assert family.models[0].promotion is None
    assert Registry.model_validate(registry.model_dump(mode="json")) == registry


def test_registry_empty_is_valid() -> None:
    assert Registry.model_validate({"schema_version": 1, "families": {}, "history": []})


def test_registry_family_without_champion_is_valid() -> None:
    data = {
        "schema_version": 1,
        "families": {"lgbm_dir5": {"champion": None, "models": [
            {"model_id": MODEL_ID, "session": "2026-12-04", "status": "candidate",
             "deleted": False, "promotion": _promotion(False, ["random_percentile"])},
        ]}},
        "history": [],
    }  # fmt: skip

    assert Registry.model_validate(data).families["lgbm_dir5"].champion is None


_TWO_CHAMPIONS = _registry_with(("families", "lgbm_dir5", "models", 0, "status"), "champion")

INVALID_REGISTRIES: dict[str, dict[str, Any]] = {
    "deux_champions": _TWO_CHAMPIONS,
    "champion_incoherent": _registry_with(("families", "lgbm_dir5", "champion"), PREVIOUS_ID),
    "champion_absent_des_modeles": _registry_with(
        ("families", "lgbm_dir5", "champion"), "lgbm_dir5_20261211_ffffff"
    ),
    "champion_sans_statut": _registry_with(
        ("families", "lgbm_dir5", "models", 1, "status"), "candidate"
    ),
    "modele_d_une_autre_famille": _registry_with(
        ("families", "lgbm_dir5", "models", 0, "model_id"), "logreg_dir5_20261127_77aa01"
    ),
    "modeles_non_tries": _registry_with(
        ("families", "lgbm_dir5", "models", 0, "session"), "2026-12-11"
    ),
    "champion_supprime": _registry_with(("families", "lgbm_dir5", "models", 1, "deleted"), True),
    "supprime_non_retire": _set(
        _registry_with(("families", "lgbm_dir5", "models", 0, "status"), "candidate"),
        ("families", "lgbm_dir5", "models", 0, "deleted"),
        True,
    ),
    "condition_inconnue": _registry_with(
        ("families", "lgbm_dir5", "models", 1, "promotion", "failed"), ["omega"]
    ),
    "promu_avec_echec": _registry_with(
        ("families", "lgbm_dir5", "models", 1, "promotion", "failed"), ["excess_vs_buy_hold"]
    ),
    "historique_vers_inconnu": _registry_with(
        ("history", 1, "to_model_id"), "lgbm_dir5_20261211_ffffff"
    ),
    "historique_dernier_different_du_champion": _registry_with(
        ("history",), [_registry_example()["history"][0]]
    ),
    "historique_non_trie": _registry_with(("history", 0, "session"), "2026-12-11"),
    "historique_famille_inconnue": _registry_with(("history", 0, "family"), "logreg_dir5"),
    "schema_version_2": _registry_with(("schema_version",), 2),
}


@pytest.mark.parametrize("data", list(INVALID_REGISTRIES.values()), ids=list(INVALID_REGISTRIES))
def test_registry_rules(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Registry.model_validate(data)


def test_registry_single_champion_validator() -> None:
    with pytest.raises(ValidationError, match="champion"):
        Registry.model_validate(_TWO_CHAMPIONS)


@pytest.mark.parametrize("condition", ["beats_champion", "random_percentile", "excess_vs_buy_hold"])
def test_registry_failed_conditions_enum(condition: str) -> None:
    data = _registry_with(("families", "lgbm_dir5", "models", 1), {
        "model_id": MODEL_ID, "session": "2026-12-04", "status": "candidate", "deleted": False,
        "promotion": _promotion(False, [condition]),
    })  # fmt: skip
    data["families"]["lgbm_dir5"]["champion"] = PREVIOUS_ID
    data["families"]["lgbm_dir5"]["models"][0]["status"] = "champion"
    data["history"] = data["history"][:1]

    assert Registry.model_validate(data).families["lgbm_dir5"].models[1].promotion


def test_section5_models_registered() -> None:
    assert SCHEMA_MODELS["model_card"] is ModelCard
    assert SCHEMA_MODELS["oos_equity"] is OosEquityFile
    assert SCHEMA_MODELS["registry"] is Registry


@pytest.mark.parametrize(
    ("name", "valid", "invalid"),
    [
        ("model_card", _model_card_example(), INVALID_MODEL_CARDS["statut_present"]),
        ("oos_equity", _oos_equity_example(), {**_oos_equity_example(), "equity_curve": []}),
        ("registry", _registry_example(), INVALID_REGISTRIES["schema_version_2"]),
    ],
)
def test_section5_validates_json_schema(
    name: str, valid: dict[str, Any], invalid: dict[str, Any]
) -> None:
    schema = json.loads((REPO_ROOT / "schemas" / f"{name}.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    dumped = SCHEMA_MODELS[name].model_validate(valid).model_dump(mode="json")

    assert list(Draft202012Validator(schema).iter_errors(dumped)) == []
    assert list(Draft202012Validator(schema).iter_errors(invalid))
