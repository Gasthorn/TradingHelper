"""Anti-look-ahead de chaque type du registre (F05 R12, F06 R18, P1).

La boucle porte sur `REGISTRY` : un type ajouté plus tard sans entrée d'exemple ici fait
échouer `test_every_registry_type_has_sample_entries`, puis est couvert par le harnais.

Chaque exemple est construit par `assert_no_look_ahead_with_data` à partir des données complètes
puis tronquées à `t` (ADR 0004) : les baselines ignorent ces données, `ml_classifier` en tire
son cache de features. `ml_classifier` est essayé dans ses deux modes (walk-forward : entraîné
par `fit` ; production : champion chargé depuis un registre de test).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import pytest

from market_fixtures import BENCHMARK, sessions, synthetic_market
from model_fixtures import StoredModel, card_data, write_registry
from support.look_ahead import _context, assert_no_look_ahead_with_data
from tradinghelper.config import StrategyEntry
from tradinghelper.data.market import MarketData
from tradinghelper.strategies import REGISTRY, build
from tradinghelper.strategies.base import SignalAnnotator, Strategy
from tradinghelper.strategies.registry import BuildContext
from tradinghelper.strategies.sma_cross import SLOW

SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE")
DAYS = sessions(date(2022, 1, 3), SLOW + 60)
MARKET = synthetic_market(list(SYMBOLS), DAYS, seed=5)

# Premières séances, 200ᵉ barre (`SLOW - 1`) et la suivante, puis la fin de l'historique.
SAMPLE = [DAYS[i] for i in (0, 1, 10, SLOW - 2, SLOW - 1, SLOW, SLOW + 30, len(DAYS) - 1)]

#: `ml_classifier` : historique assez long pour le warm-up (251 séances), la validation
#: (`val_months = 2`) et l'apprentissage ; dates après le premier entraînement possible.
ML_DAYS = sessions(date(2018, 1, 2), 520)
ML_MARKET = synthetic_market(list(SYMBOLS), ML_DAYS, seed=6)
ML_SAMPLE = [ML_DAYS[i] for i in (400, 401, 460, 518, 519)]
ML_PARAMS = {
    "family": "lgbm_dir5",
    "seed": 7,
    "val_months": 2,
    # Seuils à 0,5 : presque chaque candidat est BUY ou SELL, les décisions ne sont pas nulles.
    "buy_threshold": 0.5,
    "sell_threshold": 0.5,
    "hyperparams": {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 30,
                    "num_threads": 1},
}  # fmt: skip
CHAMPION_UNTIL = ML_DAYS[380]

Mode = Literal["plain", "walk_forward", "production"]


@dataclass(frozen=True)
class Sample:
    """Entrée d'exemple : marché et dates du harnais, mode de construction."""

    entry: StrategyEntry
    mode: Mode = "plain"
    market: MarketData = MARKET
    dates: Sequence[date] = tuple(SAMPLE)

    @property
    def name(self) -> str:
        return self.entry.id if self.mode == "plain" else f"{self.entry.type}-{self.mode}"


ML_ENTRY = StrategyEntry(id="lgbm_dir5", type="ml_classifier", params=ML_PARAMS)

#: Entrées d'exemple par type ; `random_trader` avec les seeds 0 et 42 (p_trade élevé pour que
#: des tirages aient lieu sur un petit univers).
SAMPLE_ENTRIES: Mapping[str, tuple[Sample, ...]] = {
    "buy_hold": (Sample(StrategyEntry(id="buy_hold", type="buy_hold")),),
    "buy_hold_spy": (Sample(StrategyEntry(id="buy_hold_spy", type="buy_hold_spy")),),
    "ml_classifier": (
        Sample(ML_ENTRY, "walk_forward", ML_MARKET, tuple(ML_SAMPLE)),
        Sample(ML_ENTRY, "production", ML_MARKET, tuple(ML_SAMPLE)),
    ),
    "random_trader": (
        Sample(
            StrategyEntry(id="random_s0", type="random_trader", params={"seed": 0, "p_trade": 0.5})
        ),
        Sample(StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42})),
    ),
    "sma_cross": (Sample(StrategyEntry(id="sma_cross", type="sma_cross")),),
}

PORTFOLIOS: Mapping[str, Mapping[str, int]] = {
    "empty": {},
    "held": {"AAA": 10, "CCC": 4, BENCHMARK: 2},
}

ALL_SAMPLES = [(kind, sample) for kind, samples in SAMPLE_ENTRIES.items() for sample in samples]


@pytest.fixture(scope="module")
def champion_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Registre de test dont le champion `lgbm_dir5` est entraîné sur `ML_MARKET` jusqu'à
    `CHAMPION_UNTIL` (avant toutes les dates du harnais)."""
    trainer = build(ML_ENTRY, BuildContext.for_data(ML_MARKET))
    trainer.fit(ML_MARKET.view(CHAMPION_UNTIL), CHAMPION_UNTIL)
    model = getattr(trainer, "model", None)
    assert model is not None
    root = tmp_path_factory.mktemp("registry")
    stored = StoredModel(card_data(), text=model.to_text())
    write_registry(root, [stored], champion=stored.card["model_id"])
    return root


def _factory(sample: Sample, models_root: Path) -> Callable[[MarketData], Strategy]:
    if sample.mode == "walk_forward":
        return lambda data: build(sample.entry, BuildContext.for_data(data))
    if sample.mode == "production":
        return lambda data: build(sample.entry, BuildContext.for_data(data, models_root))
    return lambda _data: build(sample.entry)


def test_every_registry_type_has_sample_entries() -> None:
    assert set(SAMPLE_ENTRIES) == set(REGISTRY)
    for kind, samples in SAMPLE_ENTRIES.items():
        assert samples
        assert all(sample.entry.type == kind for sample in samples)
    modes = {sample.mode for sample in SAMPLE_ENTRIES["ml_classifier"]}
    assert modes == {"walk_forward", "production"}  # F06 R18 : les deux modes


@pytest.mark.parametrize("portfolio", sorted(PORTFOLIOS))
@pytest.mark.parametrize(
    "sample", [sample for _, sample in ALL_SAMPLES], ids=[s.name for _, s in ALL_SAMPLES]
)
def test_registry_type_has_no_look_ahead(
    sample: Sample, portfolio: str, champion_root: Path
) -> None:
    assert_no_look_ahead_with_data(
        _factory(sample, champion_root),
        sample.market,
        sample.dates,
        positions=PORTFOLIOS[portfolio],
    )


def test_samples_produce_decisions(champion_root: Path) -> None:
    """Garde-fou : le harnais compare de vraies décisions (pas seulement des `None`)."""
    decided: set[str] = set()
    for _, sample in ALL_SAMPLES:
        make = _factory(sample, champion_root)
        for positions in PORTFOLIOS.values():
            for day in sample.dates:
                strategy = make(sample.market)
                strategy.fit(sample.market.view(day), day)
                if strategy.decide(_context(sample.market.view(day), day, positions)) is not None:
                    decided.add(sample.name)
    assert decided == {sample.name for _, sample in ALL_SAMPLES}


def test_annotate_no_look_ahead(champion_root: Path) -> None:
    """F07 R9, F06 A1 : à chaque date `t`, `annotate` donne le même résultat avec le cache des
    données complètes et avec celui de `truncated(t)` (P1)."""
    full = build(ML_ENTRY, BuildContext.for_data(ML_MARKET, champion_root))
    assert isinstance(full, SignalAnnotator)
    for day in ML_SAMPLE:
        truncated_data = ML_MARKET.truncated(day)
        truncated = build(ML_ENTRY, BuildContext.for_data(truncated_data, champion_root))
        assert isinstance(truncated, SignalAnnotator)

        expected = full.annotate(_context(ML_MARKET.view(day), day, {}))
        actual = truncated.annotate(_context(truncated_data.view(day), day, {}))

        assert expected  # garde-fou : de vraies annotations sont comparées
        assert actual == expected, day
