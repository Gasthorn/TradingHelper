"""F06 R6, R9, R10, R12 : registre de modèles — lecture, champion, écriture (`models.registry`)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from model_fixtures import StoredModel, card_data, equity_data
from model_fixtures import write_registry as write_fixture_registry
from tradinghelper.config import find_repo_root
from tradinghelper.data.storage import dumps_oos_equity
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.models import registry as model_registry
from tradinghelper.models.family import ModelLoadError
from tradinghelper.models.registry import (
    MAX_MODEL_BYTES,
    MODELS_DIR_ENV,
    ModelExistsError,
    ModelTooLargeError,
    RegistryError,
    delete_models,
    load_champion,
    models_dir,
    read_model,
    read_registry,
    write_model,
    write_registry,
)
from tradinghelper.models.train import TrainingResult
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
    written = write_fixture_registry(tmp_path, [StoredModel(card)], champion=card["model_id"])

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
    write_fixture_registry(tmp_path, [StoredModel(card, text="tree\nversion=v4\n")])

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
    write_fixture_registry(tmp_path, [StoredModel(card)])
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
    write_fixture_registry(tmp_path, [StoredModel(card)])
    other = tmp_path / "lgbm_dir5_20261204_ffffff"
    (tmp_path / card["model_id"]).rename(other)

    with pytest.raises(RegistryError, match="model_id"):
        read_model(tmp_path, other.name)


# --- champion ------------------------------------------------------------------------------------


def test_load_champion_none_without_champion(tmp_path: Path) -> None:
    write_fixture_registry(tmp_path, [StoredModel(card_data(session=NEW))])

    assert load_champion(tmp_path, "lgbm_dir5") is None
    assert load_champion(tmp_path, "autre_famille") is None
    assert load_champion(tmp_path / "absent", "lgbm_dir5") is None


def test_load_champion_returns_card_and_text(tmp_path: Path) -> None:
    old = card_data(session=OLD, h6="77aa01")
    new = card_data(session=NEW)
    write_fixture_registry(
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
    write_fixture_registry(tmp_path, [StoredModel(card)], champion=str(card["model_id"]))

    with pytest.raises(ModelLoadError, match=r"features|feature_set_version"):
        load_champion(tmp_path, "lgbm_dir5")


def test_load_champion_broken_dir_raises_model_load_error(tmp_path: Path) -> None:
    """Champion référencé mais `model.txt` absent : modèle inutilisable (code 1)."""
    card = card_data(session=NEW)
    write_fixture_registry(tmp_path, [StoredModel(card)], champion=card["model_id"])
    (tmp_path / card["model_id"] / "model.txt").unlink()

    with pytest.raises(ModelLoadError, match=card["model_id"]):
        load_champion(tmp_path, "lgbm_dir5")


# --- écriture d'un modèle (T23) ------------------------------------------------------------------

MODEL_TEXT = "tree\nversion=v4\nmodèle écrit\n"


def _result(session: date = NEW, *, h6: str = "ab12cd", text: str = MODEL_TEXT) -> TrainingResult:
    card = card_data(session=session, h6=h6)
    return TrainingResult(
        card=ModelCard.model_validate(card),
        model_text=text,
        oos_equity=OosEquityFile.model_validate(equity_data(card)),
    )


def _snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    """Contenu et mtime de chaque fichier sous `root` (chemins relatifs, `/`)."""
    return {
        path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_model_dir_contents(tmp_path: Path) -> None:
    """R6, R9 : dossier `{model_id}/` (trois fichiers canoniques) et entrée `candidate` ajoutée,
    triée par séance puis `model_id`, sans toucher aux autres modèles."""
    older = card_data(session=OLD, h6="77aa01")
    write_fixture_registry(tmp_path, [StoredModel(older)], champion=older["model_id"])
    result = _result()

    assert write_model(tmp_path, result) == "written"

    folder = tmp_path / result.card.model_id
    assert sorted(p.name for p in folder.iterdir()) == [
        "model.txt", "model_card.json", "oos_equity.json"
    ]  # fmt: skip
    assert (folder / "model.txt").read_bytes() == MODEL_TEXT.encode("utf-8")
    card_text = (folder / "model_card.json").read_text(encoding="utf-8")
    assert card_text == json.dumps(result.card.model_dump(mode="json"), indent=2,
                                   ensure_ascii=False) + "\n"  # fmt: skip
    assert (folder / "oos_equity.json").read_text(encoding="utf-8") == dumps_oos_equity(
        result.oos_equity
    )
    family = read_registry(tmp_path).families["lgbm_dir5"]
    assert family.champion == older["model_id"]
    assert [(m.model_id, m.status, m.deleted, m.promotion) for m in family.models] == [
        (older["model_id"], "champion", False, None),
        (result.card.model_id, "candidate", False, None),
    ]
    assert read_model(tmp_path, result.card.model_id)[0] == result.card
    assert not list(tmp_path.glob(".tmp-*"))


def test_model_written_into_empty_root(tmp_path: Path) -> None:
    """Premier `th train` : racine et `registry.json` créés."""
    root = tmp_path / "models" / "registry"
    result = _result()

    assert write_model(root, result) == "written"

    registry = read_registry(root)
    assert list(registry.families) == ["lgbm_dir5"]
    assert registry.families["lgbm_dir5"].champion is None
    assert registry.history == []


def test_card_has_no_status(tmp_path: Path) -> None:
    result = _result()
    write_model(tmp_path, result)

    card = json.loads((tmp_path / result.card.model_id / "model_card.json").read_text("utf-8"))

    assert "status" not in card
    assert list(card) == list(ModelCard.model_fields)  # ordre du contrat


def test_rerun_identical_unchanged(tmp_path: Path) -> None:
    """R6 : relance identique → rien n'est réécrit (contenu et mtime inchangés)."""
    write_model(tmp_path, _result())
    before = _snapshot(tmp_path)

    assert write_model(tmp_path, _result()) == "unchanged"
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("registered", [True, False], ids=["au_registre", "orphelin"])
def test_same_id_different_content_raises(tmp_path: Path, registered: bool) -> None:
    """R6 : même `model_id`, `model.txt` différent → `ModelExistsError`, rien n'est modifié."""
    result = _result()
    write_model(tmp_path, result)
    if not registered:
        (tmp_path / "registry.json").unlink()
    before = _snapshot(tmp_path)

    with pytest.raises(ModelExistsError, match=result.card.model_id):
        write_model(tmp_path, _result(text="tree\nautre modèle\n"))
    assert _snapshot(tmp_path) == before


def test_model_too_large_raises_nothing_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10 : `model.txt` >= `MAX_MODEL_BYTES` → `ModelTooLargeError`, rien n'est écrit."""
    assert MAX_MODEL_BYTES == 2 * 1024 * 1024
    monkeypatch.setattr(model_registry, "MAX_MODEL_BYTES", len(MODEL_TEXT.encode("utf-8")))

    with pytest.raises(ModelTooLargeError, match=r"Mo|octets"):
        write_model(tmp_path, _result())
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(model_registry, "MAX_MODEL_BYTES", len(MODEL_TEXT.encode("utf-8")) + 1)
    assert write_model(tmp_path, _result()) == "written"


def test_failure_during_model_write_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9 : échec pendant l'écriture du dossier → ni dossier (temporaire ou final), ni registre
    modifié."""
    older = card_data(session=OLD, h6="77aa01")
    write_fixture_registry(tmp_path, [StoredModel(older)])
    before = _snapshot(tmp_path)

    def broken(curve: OosEquityFile) -> str:
        raise OSError("disque plein")

    monkeypatch.setattr(model_registry, "dumps_oos_equity", broken)

    with pytest.raises(OSError, match="disque plein"):
        write_model(tmp_path, _result())
    assert _snapshot(tmp_path) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == [older["model_id"], "registry.json"]


def test_failure_before_registry_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9, décision 3 : échec de l'écriture de `registry.json` → le dossier renommé est retiré,
    registre inchangé."""
    older = card_data(session=OLD, h6="77aa01")
    write_fixture_registry(tmp_path, [StoredModel(older)])
    before = _snapshot(tmp_path)
    real = model_registry.atomic_write_json

    def broken(path: Path, data: object) -> None:
        if path.name == "registry.json":
            raise OSError("écriture du registre impossible")
        real(path, data)  # type: ignore[arg-type]

    monkeypatch.setattr(model_registry, "atomic_write_json", broken)

    with pytest.raises(OSError, match="registre"):
        write_model(tmp_path, _result())
    assert _snapshot(tmp_path) == before
    assert not (tmp_path / _result().card.model_id).exists()


def test_orphan_dir_reregistered_on_rerun(tmp_path: Path) -> None:
    """Décision 3 : dossier identique présent mais absent du registre (arrêt brutal entre le
    renommage et le registre) → réenregistré, fichiers du dossier non réécrits."""
    older = card_data(session=OLD, h6="77aa01")
    write_fixture_registry(tmp_path, [StoredModel(older)], champion=older["model_id"])
    registry_before = (tmp_path / "registry.json").read_bytes()
    result = _result()
    write_model(tmp_path, result)
    (tmp_path / "registry.json").write_bytes(registry_before)  # registre d'avant l'arrêt
    folder = {k: v for k, v in _snapshot(tmp_path).items() if k.startswith(result.card.model_id)}

    assert write_model(tmp_path, result) == "written"

    after = _snapshot(tmp_path)
    assert {k: v for k, v in after.items() if k.startswith(result.card.model_id)} == folder
    family = read_registry(tmp_path).families["lgbm_dir5"]
    assert [m.model_id for m in family.models] == [older["model_id"], result.card.model_id]
    assert family.models[1].status == "candidate"


def test_stale_tmp_dirs_cleaned(tmp_path: Path) -> None:
    """Dossiers temporaires laissés par un arrêt brutal (`.tmp-*`) supprimés à l'écriture
    suivante ; les autres entrées sont intactes."""
    stale = tmp_path / ".tmp-lgbm_dir5_20261127_77aa01"
    stale.mkdir()
    (stale / "model.txt").write_text("partiel", encoding="utf-8")
    (tmp_path / "notes.md").write_text("garder", encoding="utf-8")

    write_model(tmp_path, _result())

    assert not stale.exists()
    assert (tmp_path / "notes.md").read_text(encoding="utf-8") == "garder"


def test_write_model_corrupted_registry_raises(tmp_path: Path) -> None:
    (tmp_path / "registry.json").write_text("{pas du json", encoding="utf-8")

    with pytest.raises(RegistryError, match=r"registry\.json"):
        write_model(tmp_path, _result())
    assert sorted(p.name for p in tmp_path.iterdir()) == ["registry.json"]


# --- réécriture du registre et suppression (T27) -------------------------------------------------


def test_write_registry_roundtrip_and_validation(tmp_path: Path) -> None:
    card = card_data(session=NEW)
    written = write_fixture_registry(tmp_path, [StoredModel(card)], champion=card["model_id"])
    registry = Registry.model_validate(written)
    (tmp_path / "registry.json").unlink()

    write_registry(tmp_path, registry)

    assert read_registry(tmp_path) == registry
    assert (tmp_path / "registry.json").read_text(encoding="utf-8").endswith("}\n")
    family = registry.families["lgbm_dir5"]
    broken = registry.model_copy(update={"families": {"lgbm_dir5": family.model_copy(
        update={"champion": None})}})  # fmt: skip
    with pytest.raises(ValueError, match="champion"):
        write_registry(tmp_path, broken)
    assert read_registry(tmp_path) == registry  # fichier inchangé


def test_delete_models_ignores_missing(tmp_path: Path) -> None:
    old = card_data(session=OLD, h6="77aa01")
    new = card_data(session=NEW)
    write_fixture_registry(tmp_path, [StoredModel(old), StoredModel(new)])

    delete_models(tmp_path, [old["model_id"], "lgbm_dir5_20260102_000000"])

    assert not (tmp_path / old["model_id"]).exists()
    assert (tmp_path / new["model_id"] / "model.txt").exists()
    assert (tmp_path / "registry.json").exists()
