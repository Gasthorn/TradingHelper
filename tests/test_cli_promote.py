"""Tests de la commande `th promote` (F06 R5, R7, R8, R10, R15).

`CliRunner` dans un dépôt temporaire (`pyproject.toml`), config temporaire (`TH_CONFIG_DIR`),
registre de modèles construit à la main dans `TH_MODELS_DIR`, `baselines.json` dans
`<repo>/data/backtests/`. Aucun réseau, aucune donnée de prix (seul le Sharpe des courbes OOS
sert à la comparaison).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from market_fixtures import CALENDAR
from model_fixtures import StoredModel, baselines_data, card_data, model_id, write_registry
from tradinghelper import cli
from tradinghelper.models import registry as model_registry
from tradinghelper.models.registry import read_registry
from tradinghelper.schemas import Registry

from conftest import WriteConfig

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
OOS_START = date(2026, 7, 1)
OLD = date(2026, 11, 27)
NEW = date(2026, 12, 4)
FAMILY = "lgbm_dir5"
OLD_ID = model_id(FAMILY, OLD, "77aa01")
NEW_ID = model_id(FAMILY, NEW, "ab12cd")

UNIVERSE = {
    "currency": "USD",
    "benchmark": "SPY",
    "tickers": [{"symbol": "AAPL", "name": "AAPL", "sector": "Tech", "start": date(2010, 1, 4)}],
}
BACKTEST = card_data()["backtest_config"]
STRATEGIES = {
    "strategies": [
        {"id": "buy_hold", "type": "buy_hold", "active": True},
        {"id": FAMILY, "type": "ml_classifier", "active": True,
         "params": {"family": FAMILY, "seed": 42}},
        {"id": "dummy_dir5", "type": "ml_classifier", "active": False,
         "params": {"family": "dummy_dir5", "seed": 0}},
    ]
}  # fmt: skip


def _curve(end: date, mu: float) -> list[list[Any]]:
    """Courbe OOS `[date, equity, cash]` de `OOS_START` à `end`, rendements `mu ± 1 %`."""
    rows: list[list[Any]] = []
    equity = 10_000.0
    for i, day in enumerate(CALENDAR.sessions(OOS_START, end)):
        if i:
            equity *= 1 + mu + (0.01 if i % 2 else -0.01)
        rows.append([day.isoformat(), equity, 100.0])
    return rows


def _stored(session: date, h6: str, *, mu: float = 0.001, sharpe: float = 0.9,
            status: str = "candidate", **card: Any) -> StoredModel:  # fmt: skip
    data = card_data(session=session, h6=h6, sharpe=sharpe)
    data.update(card)
    return StoredModel(data, status=status, equity=_curve(session, mu))


@dataclass
class _Cli:
    repo: Path
    data: Path
    models: Path
    runner: CliRunner

    @property
    def baselines(self) -> Path:
        return self.data / "backtests" / "baselines.json"

    @property
    def registry_file(self) -> Path:
        return self.models / "registry.json"

    def __call__(self, *args: str) -> Result:
        return self.runner.invoke(cli.app, ["promote", *args])

    def registry(self) -> Registry:
        return read_registry(self.models)

    def write(self, models: list[StoredModel], champion: str | None = OLD_ID) -> None:
        write_registry(self.models, models, champion=champion)

    def write_baselines(self, **overrides: Any) -> None:
        self.baselines.parent.mkdir(parents=True, exist_ok=True)
        data = baselines_data([i / 100 for i in range(100)], **overrides)
        self.baselines.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def th(tmp_path: Path, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch) -> _Cli:
    """Champion `OLD` (Sharpe OOS plus faible) et candidat `NEW` qui le bat ; `baselines.json`
    cohérent avec la card du candidat (période, `data_hash`, config)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    models = tmp_path / "registry"
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(models))
    config_dir = write_config(universe=UNIVERSE, backtest=BACKTEST, strategies=STRATEGIES)
    monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))
    th = _Cli(repo, repo / "data", models, CliRunner())
    th.write([_stored(OLD, "77aa01", mu=0.001), _stored(NEW, "ab12cd", mu=0.002)])
    th.write_baselines()
    return th


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _text(result: Result) -> str:
    return ANSI_ESCAPE.sub("", result.output)


def test_help_documents_family(th: _Cli) -> None:
    result = th.runner.invoke(cli.app, ["promote", "--help"])

    assert result.exit_code == 0
    text = ANSI_ESCAPE.sub("", result.stdout)
    assert "--family" in text
    assert "baselines.json" in text


def test_promotes_and_writes_registry(th: _Cli) -> None:
    result = th()

    assert result.exit_code == 0, result.output
    registry = th.registry()
    family = registry.families[FAMILY]
    entries = {m.model_id: m for m in family.models}
    assert family.champion == NEW_ID
    assert (entries[OLD_ID].status, entries[NEW_ID].status) == ("retired", "champion")
    promotion = entries[NEW_ID].promotion
    assert promotion is not None
    assert promotion.promoted
    assert promotion.evaluated_on == NEW
    assert promotion.random_percentile == pytest.approx(0.905)
    assert promotion.common_period == (OOS_START, OLD)
    assert promotion.refresh is True
    assert [(c.from_model_id, c.to_model_id) for c in registry.history][-1] == (OLD_ID, NEW_ID)
    text = _text(result)
    assert f"{FAMILY} : {NEW_ID} promu champion (remplace {OLD_ID})" in text
    assert "percentile 0.905" in text


def test_not_promoted_exits_0(th: _Cli) -> None:
    th.write([_stored(OLD, "77aa01", mu=0.001), _stored(NEW, "ab12cd", mu=0.002, sharpe=0.5)])

    result = th()

    assert result.exit_code == 0, result.output
    family = th.registry().families[FAMILY]
    entries = {m.model_id: m for m in family.models}
    assert family.champion == OLD_ID
    assert entries[NEW_ID].status == "candidate"
    assert entries[NEW_ID].promotion is not None
    assert entries[NEW_ID].promotion.failed == ["random_percentile"]
    assert f"{NEW_ID} non promu (conditions non remplies : random_percentile)" in _text(result)


def test_first_champion_without_previous(th: _Cli) -> None:
    th.write([_stored(NEW, "ab12cd")], champion=None)

    result = th("--family", FAMILY)

    assert result.exit_code == 0, result.output
    registry = th.registry()
    assert registry.families[FAMILY].champion == NEW_ID
    assert [(c.from_model_id, c.to_model_id) for c in registry.history] == [(None, NEW_ID)]
    assert f"{NEW_ID} promu champion (premier champion)" in _text(result)


def test_baselines_missing_exits_1(th: _Cli) -> None:
    th.baselines.unlink()
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 1
    assert "baselines.json" in result.output
    assert _tree(th.models) == before


@pytest.mark.parametrize(
    ("field", "overrides"),
    [
        ("period", {"period": ("2026-07-02", "2026-12-04")}),
        ("data_hash", {"data_hash": "sha256:" + "cd" * 32}),
        ("config", {"config": {**BACKTEST, "slippage_bps": 10.0}}),
    ],
    ids=["period", "data_hash", "config"],
)
def test_baselines_mismatch_exits_1(th: _Cli, field: str, overrides: dict[str, Any]) -> None:
    """R7 : `baselines.json` d'une autre période, d'autres données ou d'une autre config →
    code 1, registre inchangé."""
    th.write_baselines(**overrides)
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 1
    assert field in result.output
    assert _tree(th.models) == before


def test_baselines_corrupted_exits_1(th: _Cli) -> None:
    th.baselines.write_text("{ pas du json", encoding="utf-8")
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 1
    assert "baselines.json" in result.output
    assert _tree(th.models) == before


@pytest.mark.parametrize("defect", ["absent", "corrompu"])
def test_registry_missing_or_corrupted_exits_1(th: _Cli, defect: str) -> None:
    if defect == "absent":
        th.registry_file.unlink()
    else:
        th.registry_file.write_text("{ pas du json", encoding="utf-8")
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 1
    assert "registry.json" in result.output
    assert _tree(th.models) == before


def test_no_model_exits_1(th: _Cli) -> None:
    th.registry_file.write_text(
        json.dumps({"schema_version": 1, "families": {}, "history": []}), encoding="utf-8"
    )

    result = th()

    assert result.exit_code == 1
    assert f"{FAMILY} : aucun modèle" in result.output


def test_broken_candidate_dir_exits_1(th: _Cli) -> None:
    (th.models / NEW_ID / "oos_equity.json").unlink()
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 1
    assert NEW_ID in result.output
    assert _tree(th.models) == before


def test_already_evaluated_exits_0(th: _Cli) -> None:
    """Décision 2 : dernier candidat déjà évalué (relance du weekly) → code 0, rien à évaluer."""
    evaluated = {
        "evaluated_on": "2026-12-04", "promoted": False, "random_percentile": 0.5,
        "common_period": ["2026-07-01", "2026-11-27"], "sharpe_common": 0.1,
        "champion_sharpe_common": 0.2, "refresh": True, "failed": ["beats_champion"],
    }  # fmt: skip
    old = _stored(OLD, "77aa01")
    new = _stored(NEW, "ab12cd")
    th.write([old, StoredModel(new.card, equity=new.equity, promotion=evaluated)])
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 0, result.output
    assert f"{FAMILY} : rien à évaluer" in _text(result)
    assert _tree(th.models) == before


def test_rerun_changes_nothing(th: _Cli) -> None:
    assert th().exit_code == 0
    before = _tree(th.models)

    result = th()

    assert result.exit_code == 0, result.output
    assert "rien à évaluer" in _text(result)
    assert _tree(th.models) == before


def test_unknown_or_inactive_family_exits_2(th: _Cli) -> None:
    before = _tree(th.models)

    for family in ("inconnue", "dummy_dir5"):
        result = th("--family", family)
        assert result.exit_code == 2
        assert family in result.output
    assert _tree(th.models) == before


RETENTION = [date(2026, 10, 16), date(2026, 10, 23), date(2026, 10, 30), date(2026, 11, 6),
             date(2026, 11, 13), date(2026, 11, 20)]  # fmt: skip


def _retention_registry(th: _Cli) -> None:
    """6 modèles retraités, le champion `OLD` et le candidat `NEW` : 8 modèles."""
    retired = [_stored(day, f"00{k:02d}aa", status="retired") for k, day in enumerate(RETENTION)]
    th.write([*retired, _stored(OLD, "77aa01", mu=0.001), _stored(NEW, "ab12cd", mu=0.002)])


def test_retention_deletes_dirs_marks_deleted(th: _Cli) -> None:
    """R10 : après la promotion, les 5 plus récents (et le champion) sont conservés ; les
    dossiers des autres sont supprimés, leurs entrées marquées `retired` et `deleted`."""
    _retention_registry(th)

    result = th()

    assert result.exit_code == 0, result.output
    entries = {m.model_id: m for m in th.registry().families[FAMILY].models}
    deleted = [model_id(FAMILY, RETENTION[k], f"00{k:02d}aa") for k in range(3)]
    assert sorted(m for m, e in entries.items() if e.deleted) == deleted
    assert all(entries[m].status == "retired" for m in deleted)
    for identifier, entry in entries.items():
        assert (th.models / identifier).exists() is not entry.deleted
    assert "3 dossier(s) supprimé(s)" in _text(result)


def test_registry_written_before_deleting_dirs(th: _Cli, monkeypatch: pytest.MonkeyPatch) -> None:
    """Le registre est réécrit avant la suppression des dossiers ; une suppression interrompue
    est reprise à la relance suivante (dossiers d'entrées `deleted` encore présents)."""
    _retention_registry(th)
    real = cli.delete_models

    def broken(root: Path, model_ids: Any) -> None:
        raise OSError("suppression impossible")

    monkeypatch.setattr(cli, "delete_models", broken)

    result = th()

    assert result.exit_code == 1
    registry = th.registry()
    deleted = [m.model_id for m in registry.families[FAMILY].models if m.deleted]
    assert len(deleted) == 3
    assert registry.families[FAMILY].champion == NEW_ID
    assert all((th.models / m).exists() for m in deleted)

    monkeypatch.setattr(cli, "delete_models", real)
    again = th()

    assert again.exit_code == 0, again.output
    assert not any((th.models / m).exists() for m in deleted)
    assert th.registry() == registry


def test_writes_nothing_in_data(th: _Cli) -> None:
    """R15 : seul le registre de modèles est écrit (rien dans `data/`)."""
    before = _tree(th.data)

    assert th().exit_code == 0

    assert _tree(th.data) == before
