"""Erreurs des modèles ML (F06) : code de sortie 1 de `th train`, `th promote` et des commandes
qui chargent un champion (R15). Module sans dépendance, importé par les familles concrètes et
par `models.family` (pas d'import circulaire)."""

from __future__ import annotations


class TrainingError(ValueError):
    """Entraînement impossible sur un segment : `segment <train_start..until> : <motif>` (R3)."""


class ModelLoadError(ValueError):
    """Modèle inutilisable : carte incompatible avec le code courant ou `model.txt` illisible."""
