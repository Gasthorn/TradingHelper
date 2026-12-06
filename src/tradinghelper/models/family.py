"""Familles de modèles ML (F06 R14) : erreurs d'entraînement et de chargement.

`TrainingError` et `ModelLoadError` se traduisent par le code de sortie 1 de `th train`,
`th promote` et des commandes qui chargent un champion (R15).
"""

from __future__ import annotations


class TrainingError(ValueError):
    """Entraînement impossible sur un segment : `segment <train_start..until> : <motif>` (R3)."""


class ModelLoadError(ValueError):
    """Modèle inutilisable : carte incompatible avec le code courant ou `model.txt` illisible."""
