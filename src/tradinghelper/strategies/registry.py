"""Registre des stratégies (F05 R1, R2) : `type` de `config/strategies.yaml` -> fabrique.

`build(entry, context)` cherche la fabrique du `type`, valide `entry.params` avec le modèle
pydantic strict du type et renvoie une stratégie d'`id` égal à `entry.id`. Toute erreur de
configuration lève `StrategyConfigError` au format `"<id> : <champ> : <motif>"` ; les commandes
`th` la convertissent en code 2.

`context` (`BuildContext`, ADR 0004) porte les données chargées et le cache de features dont les
stratégies ML ont besoin ; les baselines l'ignorent, `ml_classifier` l'exige (F06 R11).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tradinghelper.config import StrategyEntry
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import build_arrays
from tradinghelper.models import family as model_families
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.models.family import ModelFamily
from tradinghelper.models.registry import load_champion
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.buy_hold import BuyHold, BuyHoldBenchmark
from tradinghelper.strategies.ml_classifier import MlClassifier, MlClassifierParams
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


@dataclass(frozen=True)
class BuildContext:
    """Données de construction des stratégies ML (ADR 0004).

    - `market_data` : données chargées par la commande ;
    - `cache` : features construites **une fois** sur `market_data` (`for_data`) ;
    - `models_root` : racine du registre de modèles (mode production, F07) ; `None` en mode
      walk-forward (stratégie non entraînée).
    """

    market_data: MarketData
    cache: FeatureCache
    models_root: Path | None = None

    @classmethod
    def for_data(cls, market_data: MarketData, models_root: Path | None = None) -> BuildContext:
        """Contexte dont le cache couvre toutes les données (`build_arrays` jusqu'à
        `last_date`). `ValueError` si aucune donnée n'est chargée."""
        last = market_data.last_date
        if last is None:
            raise ValueError("BuildContext : aucune donnée de marché chargée")
        cache = FeatureCache.from_arrays(build_arrays(market_data, last), last)
        return cls(market_data=market_data, cache=cache, models_root=models_root)


StrategyFactory = Callable[[StrategyEntry, BuildContext | None], Strategy]


def _validate[M: BaseModel](
    entry: StrategyEntry, model: type[M], data: Any = None, prefix: str = "params"
) -> M:
    try:
        return model.model_validate(entry.params if data is None else data)
    except ValidationError as exc:
        details = " ; ".join(
            f"{'.'.join([prefix, *(str(part) for part in error['loc'])])} : {error['msg']}"
            for error in exc.errors()
        )
        raise StrategyConfigError(f"{entry.id} : {details}") from exc


def _buy_hold(entry: StrategyEntry, context: BuildContext | None) -> Strategy:
    _validate(entry, NoParams)
    return BuyHold(id=entry.id)


def _buy_hold_spy(entry: StrategyEntry, context: BuildContext | None) -> Strategy:
    _validate(entry, NoParams)
    return BuyHoldBenchmark(id=entry.id)


def _sma_cross(entry: StrategyEntry, context: BuildContext | None) -> Strategy:
    _validate(entry, NoParams)
    return SmaCross(id=entry.id)


@dataclass(frozen=True)
class MlSetup:
    """Entrée `ml_classifier` validée : params, famille et hyperparamètres validés par elle."""

    params: MlClassifierParams
    family: ModelFamily
    hyperparams: BaseModel


def resolve_ml_entry(entry: StrategyEntry) -> MlSetup:
    """F06 R11 : params stricts, famille connue, `id == params.family`, hyperparamètres validés
    par la famille. `StrategyConfigError` au format `"<id> : <champ> : <motif>"` sinon
    (partagé par `build` et `models.train`)."""
    params = _validate(entry, MlClassifierParams)
    family = model_families.FAMILIES.get(params.family)  # relu à l'appel (familles de test)
    if family is None:
        known = ", ".join(sorted(model_families.FAMILIES))
        raise StrategyConfigError(
            f"{entry.id} : params.family : famille inconnue {params.family!r} (connues : {known})"
        )
    if entry.id != params.family:
        raise StrategyConfigError(
            f"{entry.id} : id : doit valoir {params.family!r} (params.family)"
        )
    try:
        hyperparams = family.validate_hyperparams(params.hyperparams)
    except ValidationError as exc:
        details = " ; ".join(
            f"params.hyperparams.{'.'.join(str(part) for part in error['loc'])} : {error['msg']}"
            for error in exc.errors()
        )
        raise StrategyConfigError(f"{entry.id} : {details}") from exc
    return MlSetup(params=params, family=family, hyperparams=hyperparams)


def _ml_classifier(entry: StrategyEntry, context: BuildContext | None) -> Strategy:
    """F06 R11 : entrée validée par `resolve_ml_entry` ; les erreurs de configuration passent
    avant l'absence de contexte.

    R12 : avec `context.models_root`, mode production : le champion de la famille est chargé
    (`ModelLoadError` si sa carte ne correspond plus aux features courantes ou si `model.txt`
    est illisible) ; sans champion, la stratégie ne décide rien."""
    setup = resolve_ml_entry(entry)
    params, family, hyperparams = setup.params, setup.family, setup.hyperparams
    if context is None:
        raise StrategyConfigError(f"{entry.id} : contexte : données requises")
    if context.models_root is None:  # mode walk-forward : entraînée par `fit`
        return MlClassifier(
            id=entry.id, params=params, cache=context.cache, family=family, hyperparams=hyperparams
        )
    champion = load_champion(context.models_root, params.family)  # ModelLoadError → code 1
    return MlClassifier(
        id=entry.id,
        params=params,
        cache=context.cache,
        family=family,
        hyperparams=hyperparams,
        model=None if champion is None else family.load(champion[1]),
        production=True,
        model_id=None if champion is None else champion[0].model_id,
    )


def _random_trader(entry: StrategyEntry, context: BuildContext | None) -> Strategy:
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
        "ml_classifier": _ml_classifier,
        "random_trader": _random_trader,
        "sma_cross": _sma_cross,
    }
)

#: Types des baselines F05 (référence de `th backtest random`, R13).
BASELINE_TYPES: Final[frozenset[str]] = frozenset(
    {"buy_hold", "buy_hold_spy", "random_trader", "sma_cross"}
)


def build(entry: StrategyEntry, context: BuildContext | None = None) -> Strategy:
    """Stratégie d'`id` `entry.id` ; `StrategyConfigError` si le type ou les params sont
    invalides, ou si une stratégie ML est construite sans `context`."""
    factory = REGISTRY.get(entry.type)
    if factory is None:
        known = ", ".join(sorted(REGISTRY))
        raise StrategyConfigError(
            f"{entry.id} : type : type inconnu {entry.type!r} (connus : {known})"
        )
    return factory(entry, context)
