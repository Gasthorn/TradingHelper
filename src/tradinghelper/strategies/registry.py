"""Registre des stratégies (F05 R1, R2) : `type` de `config/strategies.yaml` -> fabrique.

`build(entry)` cherche la fabrique du `type`, valide `entry.params` avec le modèle pydantic strict
du type et renvoie une stratégie d'`id` égal à `entry.id`. Toute erreur de configuration lève
`StrategyConfigError` au format `"<id> : <champ> : <motif>"` ; les commandes `th` la convertissent
en code 2. F06 ajoutera ses familles au registre.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Annotated, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tradinghelper.config import StrategyEntry
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.buy_hold import BuyHold, BuyHoldBenchmark
from tradinghelper.strategies.random_trader import RandomTrader
from tradinghelper.strategies.sma_cross import SmaCross


class StrategyConfigError(ValueError):
    """Entrée de `config/strategies.yaml` invalide ; message `"<id> : <champ> : <motif>"`."""


class NoParams(BaseModel):
    """Baselines sans paramètre (`buy_hold`, `buy_hold_spy`, `sma_cross`)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class RandomTraderParams(BaseModel):
    """Paramètres du random trader : strict, refuse `true` et `"42"` pour `seed`."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    seed: Annotated[int, Field(ge=0)]
    p_trade: Annotated[float, Field(gt=0, le=1)] = 0.1


StrategyFactory = Callable[[StrategyEntry], Strategy]


def _validate[M: BaseModel](entry: StrategyEntry, model: type[M]) -> M:
    try:
        return model.model_validate(entry.params)
    except ValidationError as exc:
        details = " ; ".join(
            f"params.{'.'.join(str(part) for part in error['loc'])} : {error['msg']}"
            for error in exc.errors()
        )
        raise StrategyConfigError(f"{entry.id} : {details}") from exc


def _buy_hold(entry: StrategyEntry) -> Strategy:
    _validate(entry, NoParams)
    return BuyHold(id=entry.id)


def _buy_hold_spy(entry: StrategyEntry) -> Strategy:
    _validate(entry, NoParams)
    return BuyHoldBenchmark(id=entry.id)


def _sma_cross(entry: StrategyEntry) -> Strategy:
    _validate(entry, NoParams)
    return SmaCross(id=entry.id)


def _random_trader(entry: StrategyEntry) -> Strategy:
    params = _validate(entry, RandomTraderParams)
    expected = f"random_s{params.seed}"
    if entry.id != expected:
        raise StrategyConfigError(
            f"{entry.id} : id : doit valoir {expected!r} (params.seed = {params.seed})"
        )
    return RandomTrader(id=entry.id, seed=params.seed, p_trade=params.p_trade)


#: Fabriques indexées par `type` (lecture seule).
REGISTRY: Final[Mapping[str, StrategyFactory]] = MappingProxyType(
    {
        "buy_hold": _buy_hold,
        "buy_hold_spy": _buy_hold_spy,
        "random_trader": _random_trader,
        "sma_cross": _sma_cross,
    }
)

#: Types des baselines F05 (référence de `th backtest random`, R13).
BASELINE_TYPES: Final[frozenset[str]] = frozenset(
    {"buy_hold", "buy_hold_spy", "random_trader", "sma_cross"}
)


def build(entry: StrategyEntry) -> Strategy:
    """Stratégie d'`id` `entry.id` ; `StrategyConfigError` si le type ou les params sont
    invalides."""
    factory = REGISTRY.get(entry.type)
    if factory is None:
        known = ", ".join(sorted(REGISTRY))
        raise StrategyConfigError(
            f"{entry.id} : type : type inconnu {entry.type!r} (connus : {known})"
        )
    return factory(entry)
