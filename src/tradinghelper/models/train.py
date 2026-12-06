"""Entraînement d'une famille (F06 R1, R4, R6, R16) : module sans E/S.

Horloge, `git_sha` et `data_hash` sont reçus en paramètres (comme `backtest/reference.py`).

T20 : identité d'un modèle — `recipe_hash` (empreinte de la recette) et `model_id`.
Le walk-forward, l'évaluation et le modèle final (`train_family`) arrivent en T21 et T22.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Final

from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.features.builder import FEATURE_SET_VERSION
from tradinghelper.strategies.ml_classifier import MlClassifierParams

SHA256_PREFIX: Final = "sha256:"
MODEL_ID_HASH_LENGTH: Final = 6


def recipe_hash(entry: StrategyEntry, params: MlClassifierParams, config: BacktestConfig) -> str:
    """`"sha256:"` + SHA-256 du JSON canonique (clés triées, séparateurs `,` `:`) de la recette :
    type, `params` validés (valeurs par défaut comprises ; `active` exclu), `FEATURE_SET_VERSION`
    et `BacktestConfig`. Le code (`git_sha`) n'en fait pas partie (spec, Définitions)."""
    recipe = {
        "type": entry.type,
        "params": params.model_dump(mode="json"),
        "feature_set_version": FEATURE_SET_VERSION,
        "backtest_config": config.model_dump(mode="json"),
    }
    text = json.dumps(
        recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return SHA256_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()


def model_id(family: str, session: date, data_hash: str, recipe: str, git_sha: str | None) -> str:
    """`{family}_{S:%Y%m%d}_{h6}` (R6) : `h6` = 6 premiers caractères hexadécimaux du SHA-256 de
    `data_hash + recipe_hash + git_sha` ; sans `git_sha` (hors dépôt git), la chaîne vide."""
    key = data_hash + recipe + (git_sha or "")
    h6 = hashlib.sha256(key.encode("utf-8")).hexdigest()[:MODEL_ID_HASH_LENGTH]
    return f"{family}_{session:%Y%m%d}_{h6}"
