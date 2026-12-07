"""Stratégies de trading (F04 : protocole et types ; F05 : baselines et registre ; F06 : ML ;
F07 : annotations des signaux)."""

from __future__ import annotations

from tradinghelper.strategies.base import SignalAnnotation, SignalAnnotator
from tradinghelper.strategies.registry import REGISTRY, StrategyConfigError, build

__all__ = [
    "REGISTRY",
    "SignalAnnotation",
    "SignalAnnotator",
    "StrategyConfigError",
    "build",
]
