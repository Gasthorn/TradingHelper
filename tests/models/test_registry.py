"""F06 R6, R12 : registre de modèles, lecture et chargement du champion (`models.registry`)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from model_fixtures import StoredModel, card_data, write_registry
from tradinghelper.config import find_repo_root
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.models.family import ModelLoadError
from tradinghelper.models.registry import (
    MODELS_DIR_ENV,
    RegistryError,
    load_champion,
    models_dir,
    read_model,
    read_registry,
)
from tradinghelper.schemas import ModelCard, OosEquityFile, Registry

OLD = date(2026, 11, 27)
NEW = date(2026, 12, 4)


# --- emplacement ---------------------------------------------------------------------------------


def test_models_dir_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Décision 6 : `TH_MODELS_DIR` redirige le registre ; défaut `models/registry/`."""
    monkeypatch.setenv(MODELS_DIR_ENV, str(tmp_path))
    assert models_dir() == tmp_path

    monkeypatch.setenv(MODELS_DIR_ENV, "  ")
    assert models_dir() == find_repo_root() / "models" / "registry"

    monkeypatch.delenv(MODELS_DIR_ENV)
    assert models_dir() == find_repo_root() / "models" / "registry"
    assert MODELS_DIR_ENV == "TH_MODELS_DIR"


# --- registry.json -------------------------------------------------------------------------------


@pytest.mark.parametrize("exists", [False, True], ids=["racine_absente", "racine_vide"])
def test_read_registry_missing_returns_empty(tmp_path: Path, exists: bool) -> None:
    root = tmp_path / "registry"
    if exists:
        root.mkdir()

    registry = read_registry(root)

    assert registry == Registry(schema_version=1, families={}, history=[])


def test_read_registry_valid(tmp_path: Path) -> None:
    card = card_data(session=NEW)
    written = write_registry(tmp_path, [StoredModel(card)], champion=card["model_id"])

    registry = read_registry(tmp_path)

    assert registry == Registry.model_validate(written)
    assert registry.families["lgbm_dir5"].champion == card["model_id"]


@pytest.mark.parametrize(
    "content",
    [
        "{pas du json",
        "[]",
        '{"schema_version": 2, "families": {}, "history": []}',
        '{"schema_version": 1, "families": {"lgbm_dir5": {"champion": "x", "models": []}},'
        ' "history": []}',
    ],
    ids=["json_invalide", "pas_un_objet", "version", "champion_inconnu"],
)
def test_read_registry_corrupted_raises(tmp_path: Path, content: str) -> None:
    (tmp_path / "registry.json").write_text(content, encoding="utf-8")

    with pytest.raises(RegistryError, match=r"registry\.json"):
        read_registry(tmp_path)


# --- dossier d'un modèle -------------------------------------------------------------------------


def test_read_model(tmp_path: Path) -> None:
    card = card_data(session=NEW)
    write_registry(tmp_path, [StoredModel(card, text="tree\nversion=v4\n")])

    loaded_card, equity, text = read_model(tmp_path, card["model_id"])

    assert loaded_card == ModelCard.model_validate(card)
    assert isinstance(equity, OosEquityFile)
    assert equity.model_id == card["model_id"]
    assert len(equity.equity_curve) == 2
    assert text == "tree\nversion=v4\n"


@pytest.mark.parametrize(
    "defect", ["dossier_absent", "card_absente", "card_invalide", "courbe_absente", "texte_absent"]
)
def test_read_model_broken_raises(tmp_path: Path, defect: str) -> None:
    card = card_data(session=NEW)
    write_registry(tmp_path, [StoredModel(card)])
    folder = tmp_path / card["model_id"]
    if defect == "dossier_absent":
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
    elif defect == "card_absente":
        (folder / "model_card.json").unlink()
    elif defect == "card_invalide":
        (folder / "model_card.json").write_text(json.dumps({**card, "n_iter": 0}), "utf-8")
    elif defect == "courbe_absente":
        (folder / "oos_equity.json").unlink()
    else:
        (folder / "model.txt").unlink()

    with pytest.raises(RegistryError, match=card["model_id"]):
        read_model(tmp_path, card["model_id"])


def test_read_model_rejects_mismatched_id(tmp_path: Path) -> None:
    """La carte d'un dossier doit porter l'identifiant du dossier."""
    card = card_data(session=NEW)
    write_registry(tmp_path, [StoredModel(card)])
    other = tmp_path / "lgbm_dir5_20261204_ffffff"
    (tmp_path / card["model_id"]).rename(other)

    with pytest.raises(RegistryError, match="model_id"):
        read_model(tmp_path, other.name)


# --- champion ------------------------------------------------------------------------------------


def test_load_champion_none_without_champion(tmp_path: Path) -> None:
    write_registry(tmp_path, [StoredModel(card_data(session=NEW))])

    assert load_champion(tmp_path, "lgbm_dir5") is None
    assert load_champion(tmp_path, "autre_famille") is None
    assert load_champion(tmp_path / "absent", "lgbm_dir5") is None


def test_load_champion_returns_card_and_text(tmp_path: Path) -> None:
    old = card_data(session=OLD, h6="77aa01")
    new = card_data(session=NEW)
    write_registry(
        tmp_path,
        [StoredModel(old, text="ancien\n"), StoredModel(new, text="nouveau\n")],
        champion=old["model_id"],
    )

    loaded = load_champion(tmp_path, "lgbm_dir5")

    assert loaded is not None
    card, text = loaded
    assert card.model_id == old["model_id"]
    assert text == "ancien\n"


@pytest.mark.parametrize(
    "card",
    [
        card_data(session=NEW, feature_set_version=FEATURE_SET_VERSION + 1),
        card_data(session=NEW, features=FEATURE_COLUMNS[:-1]),
        card_data(session=NEW, features=(*FEATURE_COLUMNS[1:], FEATURE_COLUMNS[0])),
    ],
    ids=["version", "feature_manquante", "ordre"],
)
def test_load_champion_feature_set_mismatch_raises(tmp_path: Path, card: dict[str, object]) -> None:
    write_registry(tmp_path, [StoredModel(card)], champion=str(card["model_id"]))

    with pytest.raises(ModelLoadError, match=r"features|feature_set_version"):
        load_champion(tmp_path, "lgbm_dir5")


def test_load_champion_broken_dir_raises_model_load_error(tmp_path: Path) -> None:
    """Champion référencé mais `model.txt` absent : modèle inutilisable (code 1)."""
    card = card_data(session=NEW)
    write_registry(tmp_path, [StoredModel(card)], champion=card["model_id"])
    (tmp_path / card["model_id"] / "model.txt").unlink()

    with pytest.raises(ModelLoadError, match=card["model_id"]):
        load_champion(tmp_path, "lgbm_dir5")
