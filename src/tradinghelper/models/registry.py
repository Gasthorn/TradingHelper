"""Registre de modèles `models/registry/` (F06 R6, R9, R10, R12) : module à effets de bord.

Un dossier par modèle (`{model_id}/model.txt`, `model_card.json`, `oos_equity.json`) et un index
`registry.json`, seule source du statut (contrat §5). La racine vaut `$TH_MODELS_DIR` si la
variable est définie et non vide, sinon `<racine du dépôt>/models/registry` (décision 6).

T17 : lecture (`read_registry`, `read_model`) et chargement du champion (`load_champion`).
L'écriture atomique d'un modèle et la suppression arrivent en T23 et T27.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ValidationError

from tradinghelper.config import find_repo_root
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.models.errors import ModelLoadError
from tradinghelper.schemas import ModelCard, OosEquityFile, Registry

MODELS_DIR_ENV: Final = "TH_MODELS_DIR"
REGISTRY_FILE: Final = "registry.json"
MODEL_FILE: Final = "model.txt"
CARD_FILE: Final = "model_card.json"
EQUITY_FILE: Final = "oos_equity.json"


class RegistryError(Exception):
    """Registre ou dossier de modèle absent, illisible ou non conforme (code 1)."""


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


def _read_json[M: BaseModel](path: Path, model: type[M], *, what: str) -> M:
    try:
        return model.model_validate_json(path.read_bytes())
    except FileNotFoundError as error:
        raise RegistryError(f"{what} absent") from error
    except (OSError, ValidationError, json.JSONDecodeError) as error:
        raise RegistryError(f"{what} illisible ou non conforme : {error}") from error
