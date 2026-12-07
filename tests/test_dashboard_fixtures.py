"""Fixtures d'export du dashboard (spec F09 — R24) : à jour et conformes aux JSON Schemas."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from dashboard_fixtures import (
    FIXTURE_NAMES,
    FIXTURES_DIR,
    M1_FIXTURE_NAMES,
    REGENERATE,
    build_fixture,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _schema_for(path: str) -> str:
    if path.startswith("tickers/"):
        return "export_ticker.schema.json"
    if path.startswith("portfolios/"):
        return "export_portfolio.schema.json"
    return f"export_{path.removesuffix('.json')}.schema.json"


def _load(name: str, path: str) -> Any:
    return json.loads((FIXTURES_DIR / name / path).read_bytes())


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_fixtures_up_to_date(name: str, tmp_path: Path) -> None:
    """La régénération produit exactement les fichiers commités, octet pour octet."""
    build_fixture(name, tmp_path / name)

    committed = _files(FIXTURES_DIR / name)
    assert committed, f"fixture {name} absente : {REGENERATE}"
    assert _files(tmp_path / name) == committed, f"fixture {name} périmée : {REGENERATE}"


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_fixtures_match_json_schemas(name: str) -> None:
    for path, content in _files(FIXTURES_DIR / name).items():
        schema = json.loads((REPO_ROOT / "schemas" / _schema_for(path)).read_text("utf-8"))
        errors = list(Draft202012Validator(schema).iter_errors(json.loads(content)))
        assert errors == [], f"{name}/{path} : {errors[0].message}"


def test_m1_fixture_content() -> None:
    manifest = _load("m1", "manifest.json")
    assert [(t["symbol"], t["benchmark"]) for t in manifest["tickers"]] == [
        ("AAPL", False), ("BRK.B", False), ("NVDA", False), ("SPY", True),
    ]  # fmt: skip
    assert manifest["data_as_of"] == "2026-11-23"
    assert manifest["strategies"] == []

    aapl = _load("m1", "tickers/AAPL.json")
    assert {"2026-11-19", "2026-11-20", "2026-11-23"} <= set(aapl["series"]["date"])
    assert aapl["markers"] == []

    brk = _load("m1", "tickers/BRK.B.json")
    assert len(brk["series"]["date"]) < 200
    assert all(v is None for v in brk["series"]["sma200"])

    nvda = _load("m1", "tickers/NVDA.json")
    assert min(nvda["series"]["close"]) < 1

    overview = _load("m1", "overview.json")
    assert overview["leaderboard"] == overview["latest_signals"] == []
    assert overview["kpis"] == {"best_strategy_30d": None}


def test_empty_fixture_has_no_data() -> None:
    files = _files(FIXTURES_DIR / "empty")
    manifest = _load("empty", "manifest.json")

    assert manifest["data_as_of"] is None
    assert manifest["tickers"] == []
    assert not any(path.startswith("tickers/") for path in files)
    assert _load("empty", "overview.json")["tickers"] == []


def test_m1_signals_markers() -> None:
    markers = _load("m1-signals", "tickers/AAPL.json")["markers"]

    assert [(m["date"], m["action"], m["strategy_id"]) for m in markers] == [
        ("2026-11-20", "BUY", "lgbm_dir5_v3"),
        ("2026-11-23", "SELL", "lgbm_dir5_v3"),
    ]
    # F07 R17 : signal de baseline, confiance `null` recopiée sans valeur inventée.
    assert _load("m1-signals", "tickers/NVDA.json")["markers"] == [
        {"date": "2026-11-23", "strategy_id": "sma_cross", "action": "BUY", "confidence": None}
    ]
    for symbol in ("BRK.B", "SPY"):
        assert _load("m1-signals", f"tickers/{symbol}.json")["markers"] == []


@pytest.mark.parametrize("name", M1_FIXTURE_NAMES)
def test_m3_sections_empty(name: str) -> None:
    """F08 M3 : `models.json` toujours présent et vide, résumé `paper` nul, aucun portefeuille."""
    assert _load(name, "models.json") == {
        "schema_version": 1, "ranking_metric": "sharpe", "reference": None, "families": [],
    }  # fmt: skip
    assert all(run["paper"] is None for run in _load(name, "health.json")["runs"])
    assert not (FIXTURES_DIR / name / "portfolios").exists()
    assert _load(name, "overview.json")["leaderboard"] == []


def test_m3_fixture_content() -> None:
    """Jeu `m3` (F09 T27) : chaque cas des pages M3 est présent dans les données."""
    files = _files(FIXTURES_DIR / "m3")
    manifest = _load("m3", "manifest.json")
    strategies = {s["id"]: s for s in manifest["strategies"]}
    assert sorted(strategies) == [
        "buy_hold", "buy_hold_spy", "lgbm_dir5", "random_s42", "sma_cross",
    ]  # fmt: skip
    assert [s["kind"] for s in strategies.values()].count("baseline") == 4
    champion = strategies["lgbm_dir5"]["model_id"]
    assert champion is not None
    assert {f"portfolios/{sid}.json" for sid in strategies} <= set(files)

    # R19 : une stratégie sans séance ; les autres ont une courbe.
    assert _load("m3", "portfolios/buy_hold_spy.json")["as_of"] is None
    for sid in ("buy_hold", "random_s42", "sma_cross", "lgbm_dir5"):
        assert len(_load("m3", f"portfolios/{sid}.json")["equity"]["date"]) > 100

    # R20 : un changement de modèle vers le champion.
    switches = [
        e for e in _load("m3", "portfolios/lgbm_dir5.json")["events"] if e["type"] == "model_switch"
    ]
    assert [e["to_model_id"] for e in switches] == [champion]
    ml = _load("m3", "portfolios/lgbm_dir5.json")
    assert ml["trades_total"] > len(ml["trades"]) == 250  # journal tronqué

    # R21 : référence des baselines, champion, candidat ; modèle supprimé absent.
    models = _load("m3", "models.json")
    assert models["reference"] is not None
    assert {b["strategy_id"] for b in models["reference"]["baselines"]} == {
        "buy_hold", "buy_hold_spy", "random_s42", "sma_cross",
    }  # fmt: skip
    (family,) = models["families"]
    assert family["champion"] == champion
    assert sorted(m["status"] for m in family["models"]) == ["candidate", "champion"]
    assert all(len(m["card"]["metrics_oos"]["calibration"]) == 10 for m in family["models"])

    # R13, R18 : leaderboard complet ; signal ML expliqué, signaux sans explication.
    overview = _load("m3", "overview.json")
    assert {row["strategy_id"] for row in overview["leaderboard"]} == set(strategies)
    assert overview["kpis"]["best_strategy_30d"] is not None
    signals = overview["latest_signals"]
    explained = [s for s in signals if s.get("explanation")]
    assert [(s["strategy_id"], s["symbol"], len(s["explanation"])) for s in explained] == [
        ("lgbm_dir5", "AAPL", 5)
    ]
    assert any(s["symbol"] == "NVDA" and s["model_id"] == champion and not s.get("explanation")
               for s in signals)  # fmt: skip
    assert any(s["model_id"] is None and s["confidence"] is None for s in signals)

    # R17 : marqueurs de stratégies du manifest.
    markers = _load("m3", "tickers/AAPL.json")["markers"]
    assert {m["strategy_id"] for m in markers} <= set(strategies)
    assert any(m["strategy_id"] == "lgbm_dir5" for m in markers)

    # R22 : un run avec section `paper`, un sans ; avertissements tronqués.
    health = _load("m3", "health.json")
    assert [run["paper"] is None for run in health["runs"]] == [False, True]
    assert len(health["quality_warnings"]) == 100
    assert health["quality_warnings_truncated"] == 30
