"""Tests de la commande `th train` (F06 R1, R15, R16).

`CliRunner` dans un dépôt temporaire (`pyproject.toml`), config temporaire (`TH_CONFIG_DIR`),
données synthétiques dans `<repo>/data`, registre dans `TH_MODELS_DIR`, horloge et `git_sha`
remplacés. Aucun réseau. Hyperparamètres LightGBM réduits pour garder les tests rapides.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from typer.testing import CliRunner, Result

from fakes import FakeClock
from support.dummy_family import DummyFamily
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.backtest.reference import default_period
from tradinghelper.config import load_config
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.storage import load_market_data, prices_data_hash
from tradinghelper.models import family as model_families
from tradinghelper.models import registry as model_registry
from tradinghelper.models.registry import read_model, read_registry

from conftest import WriteConfig

CAL = NyseCalendar()
NOW = datetime(2026, 11, 24, 22, 50, 12, tzinfo=UTC)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
SESSIONS = CAL.sessions(date(2023, 1, 3), date(2026, 11, 23))
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
SYMBOLS = ["AAPL", "MSFT", "NVDA"]

UNIVERSE = {
    "currency": "USD",
    "benchmark": "SPY",
    "tickers": [
        {"symbol": s, "name": s, "sector": "Tech", "start": date(2023, 1, 3)} for s in SYMBOLS
    ],
}
BACKTEST = {
    "initial_capital": 10000.0,
    "commission_fixed": 1.0,
    "commission_pct": 0.0,
    "slippage_bps": 5,
    "train_years": 2,
}
FAST = {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 40, "num_threads": 1}
LGBM = {
    "id": "lgbm_dir5", "type": "ml_classifier", "active": True,
    "params": {"family": "lgbm_dir5", "seed": 42, "test_months": 6, "hyperparams": FAST},
}  # fmt: skip
DUMMY = {
    "id": "dummy_dir5", "type": "ml_classifier", "active": True,
    "params": {"family": "dummy_dir5", "seed": 0, "test_months": 6},
}  # fmt: skip
INACTIVE = {
    "id": "dummy_off", "type": "ml_classifier", "active": False,
    "params": {"family": "dummy_off", "seed": 0, "test_months": 6},
}  # fmt: skip
BASELINES = [{"id": "buy_hold", "type": "buy_hold", "active": True}]


@dataclass
class _Cli:
    repo: Path
    data: Path
    models: Path
    runner: CliRunner
    clock: FakeClock

    def __call__(self, *args: str) -> Result:
        return self.runner.invoke(cli.app, ["train", *args])


@pytest.fixture
def setup_repo(tmp_path: Path, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Dépôt temporaire : AAPL, MSFT, NVDA et SPY de janvier 2023 au 23/11/2026 ; familles
    `lgbm_dir5`, `dummy_dir5` et `dummy_off` connues ; `configure(strategies)` écrit la config."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    data = repo / "data"
    write_synthetic_prices(data / "raw" / "prices", [*SYMBOLS, "SPY"], SESSIONS,
                           np.random.default_rng(5))  # fmt: skip
    models = tmp_path / "registry"
    monkeypatch.chdir(repo)
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(models))
    families = {**model_families.FAMILIES, "dummy_dir5": DummyFamily(),
                "dummy_off": DummyFamily(name="dummy_off")}  # fmt: skip
    monkeypatch.setattr(model_families, "FAMILIES", families)
    clock = FakeClock(NOW)
    monkeypatch.setattr(cli, "_now", clock)
    monkeypatch.setattr(cli, "_git_sha", lambda: SHA)

    def configure(strategies: list[dict[str, Any]]) -> _Cli:
        config_dir = write_config(
            universe=UNIVERSE, backtest=BACKTEST, strategies={"strategies": strategies}
        )
        monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))
        return _Cli(repo, data, models, CliRunner(), clock)

    return configure


@pytest.fixture
def th(setup_repo: Any) -> _Cli:
    cli_: _Cli = setup_repo([*BASELINES, LGBM, DUMMY, INACTIVE])
    return cli_


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _clean(output: str) -> str:
    return ANSI_ESCAPE.sub("", output)


def test_help_documents_family(th: _Cli) -> None:
    result = th.runner.invoke(cli.app, ["train", "--help"])

    assert result.exit_code == 0
    text = _clean(result.stdout)
    assert "--family" in text
    assert "registry" in text


def test_train_all_active_families(th: _Cli) -> None:
    """Sans option : chaque entrée active de type `ml_classifier` (familles triées), modèles
    `candidate` au registre ; l'entrée inactive est ignorée."""
    result = th()

    assert result.exit_code == 0, result.output
    registry = read_registry(th.models)
    assert sorted(registry.families) == ["dummy_dir5", "lgbm_dir5"]
    for family in ("dummy_dir5", "lgbm_dir5"):
        (entry,) = registry.families[family].models
        assert entry.status == "candidate"
        assert entry.session == SESSIONS[-1]
        card, _equity, _text = read_model(th.models, entry.model_id)
        assert card.family == family
        assert card.git_sha == SHA
        assert card.created_at == NOW.replace(microsecond=0)
        assert card.data_hash == prices_data_hash(th.data, [*SYMBOLS, "SPY"])
        assert card.backtest_config.train_years == 2


def test_oos_period_is_reference_period(th: _Cli) -> None:
    """R1 : `oos_period` = période de référence F05 (même `train_years`, mêmes données)."""
    assert th("--family", "lgbm_dir5").exit_code == 0
    config = load_config()
    market = load_market_data(th.data, config.universe, calendar=CAL,
                              last_session=CAL.last_closed_session(NOW))  # fmt: skip
    (entry,) = read_registry(th.models).families["lgbm_dir5"].models

    card, _equity, _text = read_model(th.models, entry.model_id)

    assert card.oos_period == default_period(market, config.backtest, CAL)


def test_train_single_family(th: _Cli) -> None:
    result = th("--family", "dummy_dir5")

    assert result.exit_code == 0, result.output
    assert list(read_registry(th.models).families) == ["dummy_dir5"]


@pytest.mark.parametrize("family", ["inconnue", "dummy_off", "buy_hold"])
def test_unknown_or_inactive_family_exits_2(th: _Cli, family: str) -> None:
    result = th("--family", family)

    assert result.exit_code == 2
    assert family in result.output
    assert not th.models.exists()


def test_no_active_family_exits_2(setup_repo: Any) -> None:
    th: _Cli = setup_repo([*BASELINES, INACTIVE])

    result = th()

    assert result.exit_code == 2
    assert "ml_classifier" in result.output
    assert not th.models.exists()


def test_invalid_params_exit_2(setup_repo: Any) -> None:
    """Paramètres invalides (même d'une autre famille) → code 2 avant tout entraînement."""
    broken = {**DUMMY, "params": {"family": "dummy_dir5", "seed": -1}}
    th: _Cli = setup_repo([*BASELINES, LGBM, broken])

    result = th()

    assert result.exit_code == 2
    assert "dummy_dir5 : params.seed" in result.output
    assert not th.models.exists()


def test_market_data_error_exits_1(th: _Cli) -> None:
    (th.data / "raw" / "prices" / "MSFT.json").write_text("{ pas du json", encoding="utf-8")

    result = th()

    assert result.exit_code == 1
    assert "MSFT" in result.output
    assert not th.models.exists()


def test_training_error_exits_1(setup_repo: Any) -> None:
    """Validation de 18 mois sur 2 ans d'entraînement : ensemble d'apprentissage vide."""
    params = {**LGBM["params"], "val_months": 18}  # type: ignore[dict-item]
    th: _Cli = setup_repo([*BASELINES, {**LGBM, "params": params}])

    result = th()

    assert result.exit_code == 1
    assert "lgbm_dir5" in result.output
    assert "segment" in result.output
    assert _tree(th.models) == {}


def test_model_too_large_exits_1(th: _Cli, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_registry, "MAX_MODEL_BYTES", 10)

    result = th("--family", "lgbm_dir5")

    assert result.exit_code == 1
    assert "2 Mo" in result.output
    assert _tree(th.models) == {}


def test_collision_exits_1(th: _Cli) -> None:
    """Même `model_id` (mêmes données, recette, code) mais `model.txt` différent → code 1."""
    assert th("--family", "dummy_dir5").exit_code == 0
    (entry,) = read_registry(th.models).families["dummy_dir5"].models
    model_txt = th.models / entry.model_id / "model.txt"
    model_txt.write_text("modifié\n", encoding="utf-8")
    before = _tree(th.models)

    result = th("--family", "dummy_dir5")

    assert result.exit_code == 1
    assert entry.model_id in result.output
    assert _tree(th.models) == before


def test_rerun_identical_is_unchanged(th: _Cli) -> None:
    assert th("--family", "dummy_dir5").exit_code == 0
    before = _tree(th.models)

    result = th("--family", "dummy_dir5")

    assert result.exit_code == 0, result.output
    assert "inchangé" in result.output
    assert _tree(th.models) == before


def test_writes_nothing_outside_models(th: _Cli) -> None:
    """R15 : rien n'est écrit dans `data/` (ni portfolios, ni signals, ni runs)."""
    before = _tree(th.data)

    assert th().exit_code == 0

    assert _tree(th.data) == before
    for name in ("portfolios", "signals", "runs"):
        assert not (th.data / name).exists()


def test_two_runs_identical_bytes(
    th: _Cli, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R16 : deux `th train` dans deux registres → mêmes octets (SHA-256) pour les trois
    fichiers de chaque modèle."""
    assert th().exit_code == 0
    first = th.models
    second = tmp_path / "registry_bis"
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(second))

    assert th().exit_code == 0

    def digests(root: Path) -> dict[str, str]:
        return {
            name: hashlib.sha256(content).hexdigest()
            for name, content in _tree(root).items()
            if name != "registry.json"
        }

    assert len(digests(first)) == 6
    assert digests(first) == digests(second)


def test_summary_stdout(th: _Cli) -> None:
    result = th("--family", "lgbm_dir5")

    assert result.exit_code == 0, result.output
    (entry,) = read_registry(th.models).families["lgbm_dir5"].models
    card, _equity, _text = read_model(th.models, entry.model_id)
    text = _clean(result.stdout)
    start, end = card.oos_period
    assert f"lgbm_dir5 : {entry.model_id} écrit (candidate)" in text
    assert f"OOS {start.isoformat()} -> {end.isoformat()}" in text
    assert f"{len(card.segments)} segments" in text
    assert "Sharpe" in text
    assert "AUC" in text
    assert f"Registre : {th.models.as_posix()}" in text
