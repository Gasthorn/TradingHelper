"""Registre de modèles `models/registry/` (F06 R6, R9, R10, R12) : module à effets de bord.

Un dossier par modèle (`{model_id}/model.txt`, `model_card.json`, `oos_equity.json`) et un index
`registry.json`, seule source du statut (contrat §5). La racine vaut `$TH_MODELS_DIR` si la
variable est définie et non vide, sinon `<racine du dépôt>/models/registry` (décision 6).

- T17 : lecture (`read_registry`, `read_model`) et chargement du champion (`load_champion`) ;
- T23 : écriture atomique d'un modèle et de son entrée `candidate` (`write_model`, R6, R9, R10) ;
- T27 : réécriture du registre (`write_registry`, R8) et suppression des dossiers (`delete_models`,
  rétention R10).
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ValidationError

from tradinghelper.config import find_repo_root
from tradinghelper.data.storage import atomic_write_json, atomic_write_text, dumps_oos_equity
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.models.errors import ModelLoadError
from tradinghelper.schemas import FamilyRegistry, ModelCard, OosEquityFile, Registry, RegistryModel

if TYPE_CHECKING:  # `models.train` importe `strategies`, qui importe ce module
    from tradinghelper.models.train import TrainingResult

MODELS_DIR_ENV: Final = "TH_MODELS_DIR"
REGISTRY_FILE: Final = "registry.json"
MODEL_FILE: Final = "model.txt"
CARD_FILE: Final = "model_card.json"
EQUITY_FILE: Final = "oos_equity.json"
#: Taille maximale (exclue) de `model.txt` (R10 : moins de 2 Mo).
MAX_MODEL_BYTES: Final = 2 * 1024 * 1024
#: Préfixe des dossiers temporaires d'écriture, dans la racine (même volume que la cible).
TMP_PREFIX: Final = ".tmp-"


class RegistryError(Exception):
    """Registre ou dossier de modèle absent, illisible ou non conforme (code 1)."""


class ModelExistsError(RegistryError):
    """Même `model_id` déjà présent avec un autre contenu (R6, code 1)."""


class ModelTooLargeError(RegistryError):
    """`model.txt` de `MAX_MODEL_BYTES` ou plus (R10, code 1)."""


def models_dir() -> Path:
    """Racine du registre : `$TH_MODELS_DIR` (si non vide) > `<racine du dépôt>/models/registry`."""
    from_env = os.environ.get(MODELS_DIR_ENV, "").strip()
    if from_env:
        return Path(from_env)
    return find_repo_root() / "models" / "registry"


def read_registry(root: Path) -> Registry:
    """Index du registre ; registre vide si `registry.json` n'existe pas encore (premier
    `th train`). `RegistryError` s'il est illisible ou non conforme au contrat §5."""
    path = root / REGISTRY_FILE
    if not path.exists():
        return Registry(schema_version=1, families={}, history=[])
    return _read_json(path, Registry, what=REGISTRY_FILE)


def read_model(root: Path, model_id: str) -> tuple[ModelCard, OosEquityFile, str]:
    """Carte, courbe OOS et texte `model.txt` du dossier `{root}/{model_id}`. `RegistryError`
    si un fichier manque, est illisible ou non conforme, ou si la carte porte un autre id."""
    folder = root / model_id
    card = _read_json(folder / CARD_FILE, ModelCard, what=f"{model_id}/{CARD_FILE}")
    equity = _read_json(folder / EQUITY_FILE, OosEquityFile, what=f"{model_id}/{EQUITY_FILE}")
    for name, found in (("model_card", card.model_id), ("oos_equity", equity.model_id)):
        if found != model_id:
            raise RegistryError(f"{model_id} : {name} porte le model_id {found!r}")
    try:
        text = (folder / MODEL_FILE).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RegistryError(f"{model_id}/{MODEL_FILE} illisible : {error}") from error
    return card, equity, text


def load_champion(root: Path, family: str) -> tuple[ModelCard, str] | None:
    """Carte et texte du champion de `family` ; `None` sans registre, famille ou champion.

    `ModelLoadError` si le dossier du champion est inutilisable, ou si sa carte a un
    `feature_set_version` ou une liste `features` différente du code courant (R12) : le modèle
    lirait des colonnes qui n'ont plus le même sens.
    """
    entry = read_registry(root).families.get(family)
    if entry is None or entry.champion is None:
        return None
    champion = entry.champion
    try:
        card, _equity, text = read_model(root, champion)
    except RegistryError as error:
        raise ModelLoadError(f"champion {champion} inutilisable : {error}") from error
    if card.feature_set_version != FEATURE_SET_VERSION:
        raise ModelLoadError(
            f"champion {champion} : feature_set_version {card.feature_set_version} "
            f"(code courant : {FEATURE_SET_VERSION})"
        )
    if list(card.features) != list(FEATURE_COLUMNS):
        raise ModelLoadError(f"champion {champion} : features différentes de FEATURE_COLUMNS")
    return card, text


def write_model(root: Path, result: TrainingResult) -> Literal["written", "unchanged"]:
    """Écrit le dossier `{root}/{model_id}/` et ajoute le modèle à `registry.json` en statut
    `candidate` (R6, R9, R10).

    Ordre : nettoyage des `.tmp-*` restants, contrôle de taille (`ModelTooLargeError`, rien
    écrit), lecture du registre (`RegistryError`), écriture des trois fichiers dans
    `.tmp-{model_id}/` puis renommage (`os.replace`), enfin `registry.json` (atomique). Si
    l'écriture du registre échoue, le dossier renommé est retiré (décision 3).

    Dossier déjà présent : `model.txt` identique → `"unchanged"` s'il est au registre (aucune
    écriture), sinon (orphelin d'un arrêt brutal) il est réenregistré sans réécrire ses
    fichiers ; contenu différent → `ModelExistsError`.
    """
    card = result.card
    text = result.model_text.encode("utf-8")
    _clean_tmp_dirs(root)
    if len(text) >= MAX_MODEL_BYTES:
        raise ModelTooLargeError(
            f"{card.model_id} : model.txt de {len(text)} octets "
            f"(maximum {MAX_MODEL_BYTES} octets, soit 2 Mo)"
        )
    registry = read_registry(root)
    family = registry.families.get(card.family)
    registered = family is not None and any(m.model_id == card.model_id for m in family.models)
    folder = root / card.model_id
    if folder.exists() or registered:
        if not _same_model(folder, text):
            raise ModelExistsError(
                f"{card.model_id} : un modèle de même identifiant existe avec un autre contenu"
            )
        if registered:
            return "unchanged"
    else:
        _write_folder(root, result)
        try:
            _register(root, registry, card)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return "written"
    _register(root, registry, card)  # orphelin identique : seul le registre est écrit
    return "written"


def _same_model(folder: Path, text: bytes) -> bool:
    try:
        return (folder / MODEL_FILE).read_bytes() == text
    except OSError:
        return False


def _clean_tmp_dirs(root: Path) -> None:
    if root.is_dir():
        for stale in root.glob(f"{TMP_PREFIX}*"):
            if stale.is_dir():
                shutil.rmtree(stale)


def _write_folder(root: Path, result: TrainingResult) -> None:
    """Trois fichiers dans `.tmp-{model_id}/`, puis renommage atomique ; le dossier temporaire
    est retiré en cas d'échec."""
    card = result.card
    tmp = root / f"{TMP_PREFIX}{card.model_id}"
    try:
        tmp.mkdir(parents=True)
        (tmp / MODEL_FILE).write_bytes(result.model_text.encode("utf-8"))
        atomic_write_json(tmp / CARD_FILE, card.model_dump(mode="json"))
        atomic_write_text(tmp / EQUITY_FILE, dumps_oos_equity(result.oos_equity))
        os.replace(tmp, root / card.model_id)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _register(root: Path, registry: Registry, card: ModelCard) -> None:
    """Ajoute l'entrée `candidate` (triée par séance puis `model_id`) et réécrit le registre."""
    family = registry.families.get(card.family) or FamilyRegistry(champion=None, models=[])
    entry = RegistryModel(
        model_id=card.model_id, session=card.session, status="candidate", promotion=None
    )
    models = sorted([*family.models, entry], key=lambda m: (m.session, m.model_id))
    families = {**registry.families, card.family: family.model_copy(update={"models": models})}
    write_registry(root, registry.model_copy(update={"families": dict(sorted(families.items()))}))


def write_registry(root: Path, registry: Registry) -> None:
    """Réécrit `registry.json` atomiquement, après revalidation complète depuis un dump
    (invariants du contrat §5 : tri, champion unique, historique)."""
    checked = Registry.model_validate(registry.model_dump())
    atomic_write_json(root / REGISTRY_FILE, checked.model_dump(mode="json"))


def delete_models(root: Path, model_ids: Sequence[str]) -> None:
    """Supprime les dossiers `{root}/{model_id}` (rétention, R10) ; un dossier déjà absent est
    ignoré (suppression reprise après interruption). À appeler après `write_registry`."""
    for model_id in model_ids:
        folder = root / model_id
        if folder.exists():
            shutil.rmtree(folder)


def _read_json[M: BaseModel](path: Path, model: type[M], *, what: str) -> M:
    try:
        return model.model_validate_json(path.read_bytes())
    except FileNotFoundError as error:
        raise RegistryError(f"{what} absent") from error
    except (OSError, ValidationError, json.JSONDecodeError) as error:
        raise RegistryError(f"{what} illisible ou non conforme : {error}") from error
