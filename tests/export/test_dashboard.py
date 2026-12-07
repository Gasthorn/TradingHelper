"""Tests de l'orchestration de l'export (F08 — R1 à R3, R13, R15, R19)."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import export_m3_fixture as m3
from model_fixtures import StoredModel, baselines_data, card_data, write_registry
from paper_fixtures import entry as strategy_entry
from synthetic import (
    simulate_portfolio,
    synthetic_model_card,
    synthetic_portfolio,
    write_synthetic_prices,
)
from tradinghelper.config import BacktestConfig, StrategiesConfig, UniverseConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.storage import (
    baselines_path,
    dumps_portfolio,
    dumps_prices,
    portfolio_path,
    read_prices,
)
from tradinghelper.export import dashboard
from tradinghelper.export.dashboard import (
    ExportOutcome,
    ExportSourceError,
    ExportTargetError,
    Sources,
    check_target,
    export,
    read_sources,
    replace_dir,
    resolve_git_sha,
)
from tradinghelper.models.registry import CARD_FILE
from tradinghelper.schemas import (
    HealthFile,
    ManifestFile,
    ModelsFile,
    OverviewFile,
    PortfolioExportFile,
    TickerFile,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "export"
CAL = NyseCalendar()
SESSIONS = CAL.sessions(date(2026, 10, 1), date(2026, 11, 23))


def _universe() -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": "SPY",
            "tickers": [
                {"symbol": "AAPL", "name": "Apple Inc.", "sector": "Tech", "start": "2010-01-01"},
                {"symbol": "MSFT", "name": "Microsoft", "sector": "Tech", "start": "2010-01-01"},
            ],
        }
    )


def _prices_dir(root: Path) -> Path:
    return root / "raw" / "prices"


def _write_prices(root: Path, *symbols: str, seed: int = 1) -> None:
    write_synthetic_prices(_prices_dir(root), list(symbols), SESSIONS, np.random.default_rng(seed))


def _copy_fixture_dir(name: str, root: Path) -> Path:
    target = root / name
    shutil.copytree(FIXTURES / name, target)
    return target


def _report_json(day: date) -> str:
    return json.dumps({"schema_version": 1, "session_date": day.isoformat()})


#: Stratégies configurées des tests M3 (ordre de la config, différent de l'ordre alphabétique).
STRATEGIES = StrategiesConfig(
    strategies=[
        strategy_entry("sma_cross"),
        strategy_entry("buy_hold", active=False),
        strategy_entry("ml_classifier", id="lgbm_dir5", params={"family": "lgbm_dir5"}),
    ]
)


BACKTEST = BacktestConfig(
    initial_capital=10000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)


def _models_root(root: Path) -> Path:
    return root / "models" / "registry"


def _read(root: Path, strategies: StrategiesConfig = STRATEGIES) -> Sources:
    """`read_sources` sur `root` (données) et `root/models/registry` (registre)."""
    return read_sources(_universe(), strategies, root, _models_root(root))


# --- Lecture des sources (T15) -----------------------------------------------------------------


def test_read_sources_prices_only(tmp_path: Path) -> None:
    """Dépôt M1 sans `runs/` ni `signals/` : listes vides (R13)."""
    _write_prices(tmp_path, "SPY", "MSFT", "AAPL")

    sources = _read(tmp_path)

    assert list(sources.prices) == ["AAPL", "MSFT", "SPY"]  # ordre des cibles
    assert sources.prices["AAPL"].symbol == "AAPL"
    assert sources.reports == []
    assert sources.signals == []


def test_read_sources_empty_data_root(tmp_path: Path) -> None:
    sources = _read(tmp_path / "absent")

    assert (sources.prices, sources.reports, sources.signals) == ({}, [], [])


def test_missing_universe_file_skipped(tmp_path: Path) -> None:
    _write_prices(tmp_path, "AAPL", "SPY")

    assert list(_read(tmp_path).prices) == ["AAPL", "SPY"]


def test_orphan_price_file_not_read(tmp_path: Path) -> None:
    """Un fichier hors univers n'est pas exporté, même corrompu (Définitions)."""
    _write_prices(tmp_path, "AAPL", "TSLA")
    (_prices_dir(tmp_path) / "OLD.json").write_text("{corrompu", encoding="utf-8")

    assert list(_read(tmp_path).prices) == ["AAPL"]


def test_latest_json_not_read_as_dated_signals(tmp_path: Path) -> None:
    _copy_fixture_dir("signals", tmp_path)

    signals = _read(tmp_path).signals

    assert [s.date for s in signals] == [date(2026, 11, 19), date(2026, 11, 20), date(2026, 11, 23)]


def test_reports_read_most_recent_first(tmp_path: Path) -> None:
    _copy_fixture_dir("runs", tmp_path)

    reports = _read(tmp_path).reports

    assert [r.session_date for r in reports] == [date(2026, 11, 23), date(2026, 11, 20)]


@pytest.mark.parametrize(
    "name", ["notes.json", "2026-11-23.json.bak", ".2026-11-23.json.abc.tmp", "2026-13-45.json"]
)
def test_non_matching_filenames_ignored(tmp_path: Path, name: str) -> None:
    for folder in ("runs", "signals"):
        directory = _copy_fixture_dir(folder, tmp_path)
        (directory / name).write_text("{pas du json", encoding="utf-8")

    sources = _read(tmp_path)

    assert len(sources.reports) == 2
    assert len(sources.signals) == 3


def test_only_10_most_recent_reports_read(tmp_path: Path) -> None:
    """Un 11e rapport, plus ancien et corrompu, est ignoré (décision 4 du plan)."""
    runs = tmp_path / "runs"
    runs.mkdir()
    days = [CAL.shift(date(2026, 11, 23), -i) for i in range(11)]
    for day in days[:10]:
        (runs / f"{day.isoformat()}.json").write_text(_report_json(day), encoding="utf-8")
    (runs / f"{days[10].isoformat()}.json").write_text("{corrompu", encoding="utf-8")

    reports = _read(tmp_path).reports

    assert [r.session_date for r in reports] == days[:10]


def test_empty_bars_price_file_is_a_problem(tmp_path: Path) -> None:
    """Un fichier sans barre ne peut pas être exporté : source invalide (règle F02 `empty_bars`)."""
    write_synthetic_prices(_prices_dir(tmp_path), ["AAPL"], [], np.random.default_rng(0))

    with pytest.raises(ExportSourceError) as excinfo:
        _read(tmp_path)

    (problem,) = excinfo.value.problems
    assert problem.path == _prices_dir(tmp_path) / "AAPL.json"
    assert "aucune barre" in problem.reason


def test_report_session_must_match_filename(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "2026-11-23.json").write_text(_report_json(date(2026, 11, 20)), encoding="utf-8")

    with pytest.raises(ExportSourceError, match="2026-11-20"):
        _read(tmp_path)


def test_signals_date_must_match_filename(tmp_path: Path) -> None:
    signals = _copy_fixture_dir("signals", tmp_path)
    shutil.copy(signals / "2026-11-20.json", signals / "2026-11-24.json")

    with pytest.raises(ExportSourceError, match="2026-11-24"):
        _read(tmp_path)


def test_invalid_sources_all_listed(tmp_path: Path) -> None:
    """Prix corrompu + signal invalide + rapport récent invalide → une seule erreur, 3 problèmes."""
    _write_prices(tmp_path, "AAPL", "SPY")
    (_prices_dir(tmp_path) / "MSFT.json").write_text("{corrompu", encoding="utf-8")
    signals = _copy_fixture_dir("signals", tmp_path)
    (signals / "2026-11-20.json").write_text('{"schema_version": 1}', encoding="utf-8")
    runs = _copy_fixture_dir("runs", tmp_path)
    (runs / "2026-11-23.json").write_text('{"schema_version": 2}', encoding="utf-8")

    with pytest.raises(ExportSourceError) as excinfo:
        _read(tmp_path)

    paths = [problem.path for problem in excinfo.value.problems]
    assert paths == [
        _prices_dir(tmp_path) / "MSFT.json",
        runs / "2026-11-23.json",
        signals / "2026-11-20.json",
    ]
    assert all(problem.reason for problem in excinfo.value.problems)
    assert "MSFT.json" in str(excinfo.value)


# --- Lecture des sources M3 (T35) --------------------------------------------------------------

CHAMPION_CARD = card_data(session=date(2026, 12, 4), h6="ab12cd", sharpe=0.7)
CANDIDATE_CARD = card_data(session=date(2026, 12, 11), h6="0f0f0f", sharpe=0.4)
DELETED_ID = "lgbm_dir5_20261120_000001"


def _portfolio_json(strategy_id: str) -> str:
    """Portefeuille valide (contrat §3), une séance tout en cash."""
    return json.dumps(
        {
            "schema_version": 1, "strategy_id": strategy_id, "inception": "2026-12-04",
            "initial_capital": 10000.0, "seed": None, "as_of": "2026-12-04", "cash": 10000.0,
            "positions": [], "equity_curve": [["2026-12-04", 10000.0, 10000.0]], "trades": [],
            "pending_orders": [], "events": [],
        }
    )  # fmt: skip


def _write_portfolio(root: Path, strategy_id: str, content: str | None = None) -> Path:
    path = portfolio_path(root, strategy_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_portfolio_json(strategy_id) if content is None else content, "utf-8")
    return path


def _write_baselines(root: Path, content: str | None = None) -> Path:
    path = baselines_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(baselines_data([0.1, 0.2, 0.3])) if content is None else content,
                    "utf-8")  # fmt: skip
    return path


def _write_models(root: Path, *, deleted: bool = False) -> Path:
    """Registre : champion du 4 déc., candidat du 11 déc. (+ modèle supprimé du 20 nov.)."""
    models_root = _models_root(root)
    registry = write_registry(
        models_root,
        [StoredModel(CHAMPION_CARD), StoredModel(CANDIDATE_CARD)],
        champion=CHAMPION_CARD["model_id"],
    )
    if deleted:  # dossier supprimé par la rétention (F06 R10) : seule l'entrée subsiste
        registry["families"]["lgbm_dir5"]["models"].insert(
            0, {"model_id": DELETED_ID, "session": "2026-11-20", "status": "retired",
                "deleted": True, "promotion": None},
        )  # fmt: skip
        (models_root / "registry.json").write_text(json.dumps(registry), encoding="utf-8")
    return models_root


def _problem_paths(root: Path) -> list[Path]:
    with pytest.raises(ExportSourceError) as excinfo:
        _read(root)
    return [problem.path for problem in excinfo.value.problems]


def test_m3_sources_absent_give_empty_sections(tmp_path: Path) -> None:
    """Dépôt M1 : ni portefeuille, ni `latest.json`, ni baselines, ni registre → sections vides."""
    _write_prices(tmp_path, "AAPL", "SPY")

    sources = _read(tmp_path)

    assert sources.portfolios == {}
    assert sources.latest_signals is None
    assert sources.baselines is None
    assert sources.registry is None
    assert sources.cards == {}


def test_m3_sources_read(tmp_path: Path) -> None:
    """Portefeuilles dans l'ordre de la config (inactif compris), `latest.json`, baselines,
    registre et cards des modèles non supprimés."""
    for strategy_id in ("lgbm_dir5", "buy_hold", "sma_cross"):
        _write_portfolio(tmp_path, strategy_id)
    _copy_fixture_dir("signals", tmp_path)
    _write_baselines(tmp_path)
    _write_models(tmp_path)

    sources = _read(tmp_path)

    assert list(sources.portfolios) == ["sma_cross", "buy_hold", "lgbm_dir5"]
    assert sources.portfolios["buy_hold"].strategy_id == "buy_hold"
    assert sources.latest_signals is not None
    assert sources.latest_signals.date == date(2026, 11, 23)
    assert sources.baselines is not None
    assert sources.registry is not None
    assert sources.registry.families["lgbm_dir5"].champion == CHAMPION_CARD["model_id"]
    assert list(sources.cards) == [CHAMPION_CARD["model_id"], CANDIDATE_CARD["model_id"]]
    assert sources.cards[CANDIDATE_CARD["model_id"]].metrics_oos.financial.sharpe == 0.4


def test_configured_strategy_without_portfolio_skipped(tmp_path: Path) -> None:
    _write_portfolio(tmp_path, "buy_hold")

    assert list(_read(tmp_path).portfolios) == ["buy_hold"]


def test_invalid_portfolio_fails(tmp_path: Path) -> None:
    path = _write_portfolio(tmp_path, "sma_cross", '{"schema_version": 1}')

    assert _problem_paths(tmp_path) == [path]


def test_portfolio_strategy_id_must_match_filename(tmp_path: Path) -> None:
    path = _write_portfolio(tmp_path, "sma_cross", _portfolio_json("buy_hold"))

    with pytest.raises(ExportSourceError, match="buy_hold") as excinfo:
        _read(tmp_path)

    assert [problem.path for problem in excinfo.value.problems] == [path]


def test_orphan_portfolio_not_read(tmp_path: Path) -> None:
    """Un portefeuille d'une stratégie retirée de la config n'est pas lu, même corrompu (Q15)."""
    _write_portfolio(tmp_path, "sma_cross")
    _write_portfolio(tmp_path, "old_strategy", "{corrompu")

    assert list(_read(tmp_path).portfolios) == ["sma_cross"]


def test_invalid_baselines_fails(tmp_path: Path) -> None:
    path = _write_baselines(tmp_path, '{"schema_version": 1, "baselines": []}')

    assert _problem_paths(tmp_path) == [path]


def test_invalid_registry_fails(tmp_path: Path) -> None:
    models_root = _write_models(tmp_path)
    (models_root / "registry.json").write_text("{corrompu", encoding="utf-8")

    assert _problem_paths(tmp_path) == [models_root / "registry.json"]


def test_missing_card_of_live_model_fails(tmp_path: Path) -> None:
    models_root = _write_models(tmp_path)
    card = models_root / CANDIDATE_CARD["model_id"] / "model_card.json"
    card.unlink()

    with pytest.raises(ExportSourceError) as excinfo:
        _read(tmp_path)

    (problem,) = excinfo.value.problems
    assert problem.path == card
    assert problem.reason


def test_card_model_id_must_match_folder(tmp_path: Path) -> None:
    models_root = _write_models(tmp_path)
    card = models_root / CANDIDATE_CARD["model_id"] / "model_card.json"
    card.write_text(json.dumps(CHAMPION_CARD), encoding="utf-8")

    with pytest.raises(ExportSourceError, match=CHAMPION_CARD["model_id"]) as excinfo:
        _read(tmp_path)

    assert [problem.path for problem in excinfo.value.problems] == [card]


def test_deleted_model_card_not_read(tmp_path: Path) -> None:
    """Un modèle supprimé (dossier absent) n'a pas de card à lire : aucune erreur (Q16)."""
    _write_models(tmp_path, deleted=True)

    sources = _read(tmp_path)

    assert sources.registry is not None
    assert DELETED_ID in {m.model_id for m in sources.registry.families["lgbm_dir5"].models}
    assert DELETED_ID not in sources.cards
    assert len(sources.cards) == 2


def test_invalid_latest_signals_fails(tmp_path: Path) -> None:
    signals = _copy_fixture_dir("signals", tmp_path)
    (signals / "latest.json").write_text('{"schema_version": 1}', encoding="utf-8")

    assert _problem_paths(tmp_path) == [signals / "latest.json"]


def test_all_m3_problems_listed_once(tmp_path: Path) -> None:
    """Toutes les sources M3 invalides dans une seule erreur, chacune une fois, dans l'ordre :
    prix, rapports, signaux datés, `latest.json`, portefeuilles (ordre de la config),
    baselines, registre puis cards."""
    _write_prices(tmp_path, "AAPL", "SPY")
    (_prices_dir(tmp_path) / "MSFT.json").write_text("{corrompu", encoding="utf-8")
    signals = _copy_fixture_dir("signals", tmp_path)
    (signals / "latest.json").write_text("{corrompu", encoding="utf-8")
    bad_portfolios = [
        _write_portfolio(tmp_path, "sma_cross", "{corrompu"),
        _write_portfolio(tmp_path, "lgbm_dir5", "[]"),
    ]
    baselines = _write_baselines(tmp_path, "{}")
    models_root = _write_models(tmp_path)
    cards = [models_root / c["model_id"] / CARD_FILE for c in (CHAMPION_CARD, CANDIDATE_CARD)]
    for card in cards:
        card.unlink()

    assert _problem_paths(tmp_path) == [
        _prices_dir(tmp_path) / "MSFT.json",
        signals / "latest.json",
        *bad_portfolios,
        baselines,
        *cards,
    ]


def test_invalid_registry_skips_cards(tmp_path: Path) -> None:
    """Registre invalide : les cards ne sont pas lues (leur liste dépend du registre)."""
    models_root = _write_models(tmp_path)
    (models_root / "registry.json").write_text("{}", encoding="utf-8")
    (models_root / CHAMPION_CARD["model_id"] / "model_card.json").unlink()

    assert _problem_paths(tmp_path) == [models_root / "registry.json"]


# --- Garde-fou sur `--out` et remplacement du dossier (T16) -------------------------------------


@pytest.fixture
def layout(tmp_path: Path) -> dict[str, Path]:
    """Arborescence type : dépôt contenant `data/` et `dashboard/public/data/`."""
    repo = tmp_path / "repo"
    data = repo / "data"
    (data / "raw" / "prices").mkdir(parents=True)
    (repo / "dashboard" / "public").mkdir(parents=True)
    return {"repo": repo, "data": data, "out": repo / "dashboard" / "public" / "data"}


def _check(out: Path, layout: dict[str, Path]) -> None:
    check_target(out, data_root=layout["data"], repo_root=layout["repo"])


@pytest.mark.parametrize(
    "target",
    ["repo_root", "parent_of_repo", "data_root", "inside_data_root", "parent_of_data_root",
     "non_empty_without_manifest", "existing_file"],
)  # fmt: skip
def test_check_target_refuses(layout: dict[str, Path], target: str) -> None:
    """Décision 2 du plan : jamais de suppression d'un dossier qui n'est pas un export."""
    repo, data = layout["repo"], layout["data"]
    other = repo / "other"
    other.mkdir()
    (other / "notes.txt").write_text("à garder", encoding="utf-8")
    (repo / "file.json").write_text("{}", encoding="utf-8")
    out = {
        "repo_root": repo,
        "parent_of_repo": repo.parent,
        "data_root": data,
        "inside_data_root": data / "raw",
        "parent_of_data_root": data.parent,
        "non_empty_without_manifest": other,
        "existing_file": repo / "file.json",
    }[target]

    with pytest.raises(ExportTargetError):
        _check(out, layout)


def test_check_target_refuses_relative_alias_of_repo(
    layout: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(layout["repo"] / "dashboard")

    with pytest.raises(ExportTargetError):
        _check(Path(".."), layout)


@pytest.mark.parametrize("state", ["missing_dir", "empty_dir", "previous_export"])
def test_check_target_accepts(layout: dict[str, Path], state: str) -> None:
    out = layout["out"]
    if state != "missing_dir":
        out.mkdir()
    if state == "previous_export":
        (out / "manifest.json").write_text("{}", encoding="utf-8")
        (out / "tickers").mkdir()

    _check(out, layout)


FILES = {
    "manifest.json": b'{"m":1}',
    "overview.json": b'{"o":1}',
    "tickers/AAPL.json": b'{"t":"AAPL"}',
    "tickers/BRK.B.json": b'{"t":"BRK.B"}',
}


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _siblings(out: Path) -> list[str]:
    return sorted(path.name for path in out.parent.iterdir())


def test_replace_dir_creates_parent_and_subdirs(tmp_path: Path) -> None:
    out = tmp_path / "a" / "b" / "data"

    replace_dir(out, FILES)

    assert _tree(out) == FILES
    assert _siblings(out) == ["data"]  # aucun dossier temporaire restant


def test_replace_dir_removes_stale_files(tmp_path: Path) -> None:
    """R2 : aucun fichier d'un export précédent ne subsiste."""
    out = tmp_path / "data"
    replace_dir(out, {**FILES, "tickers/OLD.json": b"{}", "obsolete.json": b"{}"})

    replace_dir(out, FILES)

    assert _tree(out) == FILES
    assert _siblings(out) == ["data"]


def test_failure_during_write_keeps_previous_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "data"
    replace_dir(out, {"manifest.json": b"ancien"})
    calls = {"n": 0}
    original = dashboard._write_file

    def failing(path: Path, content: bytes) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("disque plein")
        original(path, content)

    monkeypatch.setattr(dashboard, "_write_file", failing)

    with pytest.raises(OSError, match="disque plein"):
        replace_dir(out, FILES)

    assert _tree(out) == {"manifest.json": b"ancien"}
    assert _siblings(out) == ["data"]


def test_no_temp_dir_left_after_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "data"

    def failing(path: Path, content: bytes) -> None:
        raise OSError("refusé")

    monkeypatch.setattr(dashboard, "_write_file", failing)

    with pytest.raises(OSError, match="refusé"):
        replace_dir(out, FILES)

    assert not out.exists()
    assert list(tmp_path.iterdir()) == []


def test_failure_after_move_restores_previous_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le renommage final échoue alors que l'ancien export a déjà été déplacé : il est restauré."""
    out = tmp_path / "data"
    replace_dir(out, {"manifest.json": b"ancien"})
    original = dashboard._move
    calls = {"n": 0}

    def failing(src: Path, dst: Path) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # 1 : ancien → sauvegarde ; 2 : temporaire → out
            raise PermissionError("dossier ouvert ailleurs")
        original(src, dst)

    monkeypatch.setattr(dashboard, "_move", failing)

    with pytest.raises(PermissionError):
        replace_dir(out, FILES)

    assert _tree(out) == {"manifest.json": b"ancien"}
    assert _siblings(out) == ["data"]


# --- export() de bout en bout et git_sha (T17) --------------------------------------------------

NOW = datetime(2026, 11, 24, 22, 50, 12, 345678, tzinfo=UTC)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"


def _repo(tmp_path: Path, *, signals: bool = False, runs: bool = True) -> dict[str, Path]:
    """Dépôt temporaire : prix synthétiques AAPL, MSFT, SPY (+ rapports, + signaux)."""
    repo = tmp_path / "repo"
    data = repo / "data"
    _write_prices(data, "AAPL", "MSFT", "SPY")
    if runs:
        _copy_fixture_dir("runs", data)
    if signals:
        _copy_fixture_dir("signals", data)
    return {"repo": repo, "data": data, "out": repo / "dashboard" / "public" / "data"}


def _export(
    paths: dict[str, Path],
    git_sha: str | None = SHA,
    strategies: StrategiesConfig = STRATEGIES,
) -> ExportOutcome:
    return export(
        _universe(),
        strategies,
        BACKTEST,
        data_root=paths["data"],
        models_root=_models_root(paths["data"]),
        out=paths["out"],
        repo_root=paths["repo"],
        calendar=CAL,
        now=lambda: NOW,
        git_sha=git_sha,
    )


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_prices_only_repo_exports_m1_files(tmp_path: Path) -> None:
    """Critère M1 : prix et rapports seulement → fichiers M1, sections M3 vides (R1, R6, R13)."""
    paths = _repo(tmp_path)

    outcome = _export(paths)

    out = paths["out"]
    assert sorted(_tree(out)) == [
        "health.json", "manifest.json", "models.json", "overview.json",
        "tickers/AAPL.json", "tickers/MSFT.json", "tickers/SPY.json",
    ]  # fmt: skip
    assert not (out / "portfolios").exists()
    models = ModelsFile.model_validate(_json(out / "models.json"))
    assert (models.reference, models.families) == (None, [])  # toujours produit (Q13)
    assert outcome.out == out
    assert outcome.sizes == {name: len(content) for name, content in _tree(out).items()}
    assert outcome.data_as_of == SESSIONS[-1]

    manifest = ManifestFile.model_validate(_json(out / "manifest.json"))
    assert manifest.strategies == []
    assert [t.symbol for t in manifest.tickers] == ["AAPL", "MSFT", "SPY"]
    assert manifest.generated_at == NOW.replace(microsecond=0)
    overview = OverviewFile.model_validate(_json(out / "overview.json"))
    assert (overview.leaderboard, overview.latest_signals) == ([], [])
    for symbol in ("AAPL", "MSFT", "SPY"):
        assert TickerFile.model_validate(_json(out / "tickers" / f"{symbol}.json")).markers == []
    health = HealthFile.model_validate(_json(out / "health.json"))
    assert health.last_session == date(2026, 11, 24)
    assert [run.session_date for run in health.runs] == [date(2026, 11, 23), date(2026, 11, 20)]


def test_m3_files_rendered(tmp_path: Path) -> None:
    """Un `portfolios/{id}.json` par stratégie exportée (inactive comprise, orphelin exclu),
    `models.json` avec le registre, tous dans le manifest (R16 à R18)."""
    paths = _repo(tmp_path, signals=True)
    data = paths["data"]
    for strategy_id in ("sma_cross", "buy_hold", "lgbm_dir5", "old_strategy"):
        _write_portfolio(data, strategy_id)
    _write_baselines(data)
    _write_models(data)

    outcome = _export(paths)

    out = paths["out"]
    tree = _tree(out)
    assert [name for name in tree if name.startswith("portfolios/")] == [
        "portfolios/buy_hold.json", "portfolios/lgbm_dir5.json", "portfolios/sma_cross.json",
    ]  # fmt: skip
    assert outcome.sizes == {name: len(content) for name, content in tree.items()}
    manifest = ManifestFile.model_validate(_json(out / "manifest.json"))
    assert [entry.path for entry in manifest.files] == sorted(set(tree) - {"manifest.json"})
    assert [(s.id, s.kind, s.model_id) for s in manifest.strategies] == [
        ("buy_hold", "baseline", None),
        ("lgbm_dir5", "model", CHAMPION_CARD["model_id"]),
        ("sma_cross", "baseline", None),
    ]
    model = PortfolioExportFile.model_validate(_json(out / "portfolios" / "lgbm_dir5.json"))
    assert (model.kind, model.model_id) == ("model", CHAMPION_CARD["model_id"])
    models = ModelsFile.model_validate(_json(out / "models.json"))
    assert models.reference is not None
    assert [family.family for family in models.families] == ["lgbm_dir5"]
    assert [m.card.model_id for m in models.families[0].models] == [
        CANDIDATE_CARD["model_id"], CHAMPION_CARD["model_id"],
    ]  # fmt: skip
    overview = OverviewFile.model_validate(_json(out / "overview.json"))
    assert {row.strategy_id for row in overview.leaderboard} == {
        "buy_hold", "lgbm_dir5", "sma_cross",
    }  # fmt: skip
    assert overview.latest_signals  # `latest.json` des fixtures, enrichi


def _m3_repo(tmp_path: Path) -> dict[str, Path]:
    """Dépôt du scénario M3 : prix synthétiques (seed 1) et rapports de `_repo`, sources de
    `tests/fixtures/export/m3/` (portefeuilles, baselines, signaux, registre et cards)."""
    paths = _repo(tmp_path)
    shutil.copytree(m3.FIXTURE_DIR / "data", paths["data"], dirs_exist_ok=True)
    shutil.copytree(m3.FIXTURE_DIR / "models", paths["data"] / "models")
    return paths


def test_m3_fixture_up_to_date() -> None:
    """La fixture commitée correspond à son générateur (`tests/export_m3_fixture.py`)."""
    assert m3.main(["--check"]) == 0


def test_m3_fixture_prices_match_repo_prices(tmp_path: Path) -> None:
    """Les portefeuilles de la fixture sont simulés sur les prix écrits par `_repo`."""
    paths = _repo(tmp_path)

    for symbol, file in m3.fixture_prices().items():
        assert (_prices_dir(paths["data"]) / f"{symbol}.json").read_text("utf-8") == dumps_prices(
            file
        )


def test_m3_fixture_export(tmp_path: Path) -> None:
    """Critères M3 sur le scénario figé : R16 (leaderboard, signaux, manifest), R17
    (portefeuilles, `model_switch`), R18 (cards, distribution, calibration)."""
    paths = _m3_repo(tmp_path)

    outcome = _export(paths, strategies=m3.STRATEGIES)

    out = paths["out"]
    tree = _tree(out)
    exported = ["buy_hold", "buy_hold_spy", "lgbm_dir5", "random_s42", "sma_cross"]
    assert [p for p in tree if p.startswith("portfolios/")] == [
        f"portfolios/{strategy_id}.json" for strategy_id in exported
    ]  # orphelin `old_strategy` exclu, `buy_hold_spy` inactif et sans séance inclus
    assert outcome.sizes == {name: len(content) for name, content in tree.items()}

    # R16 : leaderboard (baselines toujours présentes, P3), KPI, signaux enrichis, manifest.
    overview = OverviewFile.model_validate(_json(out / "overview.json"))
    rows = {row.strategy_id: row for row in overview.leaderboard}
    assert sorted(rows) == exported
    assert {sid for sid, row in rows.items() if row.kind == "baseline"} == {
        "buy_hold", "buy_hold_spy", "random_s42", "sma_cross",
    }  # fmt: skip
    assert rows["lgbm_dir5"].kind == "model"
    assert (rows["lgbm_dir5"].sharpe_oos, rows["lgbm_dir5"].random_percentile) == (0.8123, 0.93)
    assert rows["sma_cross"].sharpe_oos == 1.17
    assert rows["buy_hold_spy"].equity is None
    assert rows["buy_hold_spy"].return_30d is None
    assert rows["buy_hold"].return_30d is not None
    best = max(
        (row for row in overview.leaderboard if row.return_30d is not None),
        key=lambda row: (row.return_30d, [-ord(c) for c in row.strategy_id]),
    )
    assert overview.kpis.best_strategy_30d == best.strategy_id
    signals = {(s.strategy_id, s.symbol): s for s in overview.latest_signals}
    assert len(signals) == 6
    ml_signal = signals[("lgbm_dir5", "AAPL")]
    assert (ml_signal.model_id, ml_signal.sharpe_oos) == (m3.CHAMPION_ID, 0.8123)
    baseline_signal = signals[("buy_hold", "AAPL")]
    assert (baseline_signal.model_id, baseline_signal.sharpe_oos) == (None, 0.91)
    manifest = ManifestFile.model_validate(_json(out / "manifest.json"))
    assert [(s.id, s.kind, s.model_id, s.sharpe_oos) for s in manifest.strategies] == [
        (sid, rows[sid].kind, m3.CHAMPION_ID if sid == "lgbm_dir5" else None, rows[sid].sharpe_oos)
        for sid in exported
    ]
    aapl = TickerFile.model_validate(_json(out / "tickers" / "AAPL.json"))
    assert [(m.strategy_id, m.action) for m in aapl.markers] == [("lgbm_dir5", "BUY")]

    # R17 : portefeuille ML avec son `model_switch`, colonnes alignées, métriques live.
    ml = PortfolioExportFile.model_validate(_json(out / "portfolios" / "lgbm_dir5.json"))
    assert (ml.kind, ml.model_id) == ("model", m3.CHAMPION_ID)
    switches = [e for e in ml.events if e.type == "model_switch"]
    assert [(e.date, e.from_model_id, e.to_model_id) for e in switches] == [
        (m3.SWITCH_DATE, m3.DELETED_ID, m3.CHAMPION_ID)
    ]
    assert len(ml.equity.date) == len(ml.equity.drawdown) == 38
    assert ml.equity.drawdown[0] == 0.0
    assert min(ml.equity.drawdown) == ml.metrics.max_drawdown
    assert ml.trades_total == len(ml.trades)
    assert ml.metrics.excess_vs_buy_hold is not None  # référence `buy_hold` exportée
    empty = PortfolioExportFile.model_validate(_json(out / "portfolios" / "buy_hold_spy.json"))
    assert (empty.as_of, empty.equity.date, empty.trades) == (None, [], [])

    # R18 : cards des modèles non supprimés, distribution random, calibration.
    models = ModelsFile.model_validate(_json(out / "models.json"))
    (family,) = models.families
    assert (family.family, family.champion) == ("lgbm_dir5", m3.CHAMPION_ID)
    assert [(m.card.model_id, m.status) for m in family.models] == [
        (m3.CANDIDATE_ID, "candidate"),
        (m3.CHAMPION_ID, "champion"),
    ]  # fmt: skip  (modèle supprimé absent)
    champion = family.models[1]
    assert champion.promotion is not None
    assert champion.promotion.random_percentile == 0.93
    assert champion.card.metrics_oos.financial.sharpe == 0.8123
    assert champion.card.metrics_oos.calibration
    assert models.reference is not None
    assert [b.strategy_id for b in models.reference.baselines] == [
        "buy_hold", "buy_hold_spy", "random_s42", "sma_cross",
    ]  # fmt: skip
    assert models.reference.random.n_seeds == 20
    assert set(models.reference.random.percentiles["sharpe"].model_dump()) >= {"p5", "p50", "p95"}


def test_generated_at_is_utc_without_microseconds(tmp_path: Path) -> None:
    paths = _repo(tmp_path)

    _export(paths)

    assert _json(paths["out"] / "manifest.json")["generated_at"] == "2026-11-24T22:50:12Z"


def test_signals_fixture_markers_on_aapl(tmp_path: Path) -> None:
    """Critère M1 : marqueurs BUY et SELL d'AAPL aux bonnes dates, HOLD exclu (R9)."""
    paths = _repo(tmp_path, signals=True)

    _export(paths)

    aapl = _json(paths["out"] / "tickers" / "AAPL.json")
    assert aapl["markers"] == [
        {"date": "2026-11-20", "strategy_id": "lgbm_dir5_v3", "action": "BUY", "confidence": 0.67},
        {"date": "2026-11-23", "strategy_id": "lgbm_dir5_v3", "action": "SELL", "confidence": 0.38},
    ]
    msft = _json(paths["out"] / "tickers" / "MSFT.json")
    assert [(m["strategy_id"], m["confidence"]) for m in msft["markers"]] == [("sma_cross", None)]


def _digests(root: Path) -> dict[str, str]:
    return {name: hashlib.sha256(content).hexdigest() for name, content in _tree(root).items()}


def test_sources_untouched(tmp_path: Path) -> None:
    """R1 : l'export ne modifie aucun fichier source."""
    paths = _repo(tmp_path, signals=True)
    before = _digests(paths["data"])

    _export(paths)

    assert _digests(paths["data"]) == before


def test_out_unchanged_when_source_invalid(tmp_path: Path) -> None:
    paths = _repo(tmp_path)
    _export(paths)
    previous = _tree(paths["out"])
    (_prices_dir(paths["data"]) / "MSFT.json").write_text("{corrompu", encoding="utf-8")

    with pytest.raises(ExportSourceError):
        _export(paths)

    assert _tree(paths["out"]) == previous


def test_dangerous_out_refused_before_reading(tmp_path: Path) -> None:
    paths = _repo(tmp_path)
    paths["out"] = paths["data"]

    with pytest.raises(ExportTargetError):
        _export(paths)


@pytest.mark.parametrize("scenario", ["m1", "m3"])
def test_two_exports_identical_bytes(tmp_path: Path, scenario: str) -> None:
    """R15 : mêmes sources, horloge et git_sha → mêmes octets (M3 : portefeuilles, registre)."""
    paths = _repo(tmp_path, signals=True) if scenario == "m1" else _m3_repo(tmp_path)
    strategies = STRATEGIES if scenario == "m1" else m3.STRATEGIES
    _export(paths, strategies=strategies)
    first = _tree(paths["out"])

    _export(paths, strategies=strategies)

    assert _tree(paths["out"]) == first
    assert scenario == "m1" or "portfolios/lgbm_dir5.json" in first


def test_manifest_hashes_match_written_files(tmp_path: Path) -> None:
    paths = _repo(tmp_path)

    _export(paths)

    manifest = _json(paths["out"] / "manifest.json")
    written = _tree(paths["out"])
    assert {entry["path"] for entry in manifest["files"]} == set(written) - {"manifest.json"}
    for entry in manifest["files"]:
        content = written[entry["path"]]
        assert entry["sha256"] == hashlib.sha256(content).hexdigest()[:16]
        assert entry["bytes"] == len(content)


OTHER_SHA = "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c"


def _git_repo(path: Path) -> str:
    """Dépôt git avec un commit vide dans `path` ; renvoie le SHA de HEAD."""
    git = [
        "git",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run([*git, "init", "-q", str(path)], check=True)
    subprocess.run([*git, "-C", str(path), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_git_sha_th_git_sha_first(tmp_path: Path) -> None:
    """F10 R8 : `TH_GIT_SHA` l'emporte sur HEAD et sur `GITHUB_SHA` (F08 R11 modifié)."""
    _git_repo(tmp_path)

    environ = {"TH_GIT_SHA": SHA.upper(), "GITHUB_SHA": OTHER_SHA}

    assert resolve_git_sha(environ, tmp_path) == SHA


def test_git_sha_repo_head_before_github_sha(tmp_path: Path) -> None:
    """En CI, `GITHUB_SHA` désigne le commit déclencheur : HEAD (commit déployé) l'emporte."""
    head = _git_repo(tmp_path)

    assert resolve_git_sha({"GITHUB_SHA": OTHER_SHA}, tmp_path) == head


def test_git_sha_github_sha_fallback_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

    assert resolve_git_sha({"GITHUB_SHA": SHA.upper()}, tmp_path) == SHA


def test_git_sha_invalid_env_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

    environ = {"TH_GIT_SHA": "pas-un-sha", "GITHUB_SHA": "pas-un-sha"}

    assert resolve_git_sha(environ, tmp_path) is None


def test_git_sha_invalid_th_git_sha_falls_back_to_head(tmp_path: Path) -> None:
    head = _git_repo(tmp_path)

    assert resolve_git_sha({"TH_GIT_SHA": "  "}, tmp_path) == head


def test_git_sha_from_git_repo(tmp_path: Path) -> None:
    head = _git_repo(tmp_path)

    assert resolve_git_sha({}, tmp_path) == head


def test_git_sha_null_outside_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

    assert resolve_git_sha({}, tmp_path) is None


def test_git_sha_null_when_git_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(dashboard.subprocess, "run", missing)

    assert resolve_git_sha({}, tmp_path) is None


# --- Taille et durée pour 20 tickers sur 15 ans (T20) -------------------------------------------

#: Tailles cibles du contrat §7 (octets) ; `tickers/` s'applique à chaque fichier.
SIZE_TARGETS = {
    "manifest.json": 10 * 1024,
    "overview.json": 100 * 1024,
    "health.json": 20 * 1024,
    "models.json": 200 * 1024,  # R19 (M3)
    "tickers/": 500 * 1024,
    "portfolios/": 200 * 1024,  # R19 (M3), chaque fichier
}
MAX_EXPORT_SECONDS = 30.0


def _target_for(path: str) -> int:
    folder = path.split("/")[0] + "/"
    return SIZE_TARGETS[folder] if "/" in path else SIZE_TARGETS[path]


def _write_15_years_m3_sources(data: Path, symbols: list[str]) -> None:
    """Sources M3 de 15 ans (hors chronométrage) : les 5 portefeuilles de `m3.STRATEGIES`
    simulés par le moteur sur les prix écrits (dont 2 random traders, ≈ 7 250 trades chacun),
    `baselines.json` de 100 random traders et registre de 6 modèles (48 segments chacun)."""
    prices = {s: read_prices(_prices_dir(data) / f"{s}.json") for s in [*symbols, "SPY"]}
    loaded = {symbol: file for symbol, file in prices.items() if file is not None}
    portfolios = [
        simulate_portfolio(strategy_entry("buy_hold"), loaded),
        simulate_portfolio(strategy_entry("buy_hold_spy"), loaded),
        simulate_portfolio(strategy_entry("sma_cross"), loaded),
        synthetic_portfolio(loaded, seed=42, p_trade=0.1),
        synthetic_portfolio(loaded, seed=7, p_trade=0.1, strategy_id="lgbm_dir5"),
    ]
    for file in portfolios:
        path = portfolio_path(data, file.strategy_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dumps_portfolio(file), encoding="utf-8", newline="\n")
    _write_baselines(data, json.dumps(baselines_data([0.01 * i - 0.3 for i in range(100)])))
    sessions = [date(2026, 10, 30) + timedelta(days=7 * i) for i in range(6)]
    cards = [
        synthetic_model_card("lgbm_dir5", day, h6=f"{i:06x}").model_dump(mode="json")
        for i, day in enumerate(sessions)
    ]
    write_registry(_models_root(data), [StoredModel(card) for card in cards],
                   champion=cards[-2]["model_id"])  # fmt: skip


def test_20_tickers_15_years_sizes_and_duration(tmp_path: Path) -> None:
    """R19 : 20 tickers + SPY sur ≈ 3 780 séances, prix à 4 décimales (pire cas), 5
    portefeuilles de 15 ans et registre de 6 modèles : chaque fichier sous sa taille cible et
    export en moins de 30 s."""
    symbols = [f"T{i:02d}" for i in range(20)]
    universe = UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": "SPY",
            "tickers": [
                {
                    "symbol": s,
                    "name": f"Société {s}",
                    "sector": "Industrials",
                    "start": "2011-01-01",
                }
                for s in symbols
            ],
        }
    )
    data = tmp_path / "repo" / "data"
    sessions = CAL.sessions(date(2011, 11, 25), date(2026, 11, 23))
    write_synthetic_prices(
        _prices_dir(data), [*symbols, "SPY"], sessions, np.random.default_rng(15)
    )
    _copy_fixture_dir("runs", data)
    _copy_fixture_dir("signals", data)
    _write_15_years_m3_sources(data, symbols)
    out = tmp_path / "repo" / "dashboard" / "public" / "data"

    started = time.perf_counter()
    outcome = export(
        universe,
        m3.STRATEGIES,
        BACKTEST,
        data_root=data,
        models_root=_models_root(data),
        out=out,
        repo_root=tmp_path / "repo",
        calendar=CAL,
        now=lambda: NOW,
        git_sha=SHA,
    )
    elapsed = time.perf_counter() - started

    assert len(sessions) > 3_700
    # tickers + portefeuilles + overview, health, models, manifest
    assert len(outcome.sizes) == 21 + 5 + 4
    trades = {
        path: _json(out / path)["trades_total"] for path in outcome.sizes if "portfolios/" in path
    }
    assert trades["portfolios/random_s42.json"] > 7_000
    models = _json(out / "models.json")
    assert [len(m["card"]["segments"]) for m in models["families"][0]["models"]] == [48] * 6
    over = {path: size for path, size in outcome.sizes.items() if size >= _target_for(path)}
    assert over == {}, f"tailles cibles dépassées : {over}"
    assert elapsed < MAX_EXPORT_SECONDS, f"{elapsed:.1f} s"
    print(  # relevé R19 (pytest -s)
        f"\nexport 15 ans : {elapsed:.1f} s ; "
        + ", ".join(
            f"{path} {size / 1024:.0f} Ko"
            for path, size in outcome.sizes.items()
            if not path.startswith("tickers/")
        )
    )
