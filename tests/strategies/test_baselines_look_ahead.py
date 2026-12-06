"""Anti-look-ahead de chaque type du registre (F05 R12, P1).

La boucle porte sur `REGISTRY` : un type ajouté plus tard (F06) sans entrée d'exemple ici fait
échouer `test_every_registry_type_has_sample_entries`, puis est couvert par le harnais.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

import pytest

from market_fixtures import BENCHMARK, sessions, synthetic_market
from support.look_ahead import _context, assert_no_look_ahead
from tradinghelper.config import StrategyEntry
from tradinghelper.strategies import REGISTRY, build
from tradinghelper.strategies.sma_cross import SLOW

SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE")
DAYS = sessions(date(2022, 1, 3), SLOW + 60)
MARKET = synthetic_market(list(SYMBOLS), DAYS, seed=5)

# Premières séances, 200ᵉ barre (`SLOW - 1`) et la suivante, puis la fin de l'historique.
SAMPLE = [DAYS[i] for i in (0, 1, 10, SLOW - 2, SLOW - 1, SLOW, SLOW + 30, len(DAYS) - 1)]

#: Entrées d'exemple par type ; `random_trader` avec les seeds 0 et 42 (p_trade élevé pour que
#: des tirages aient lieu sur un petit univers).
SAMPLE_ENTRIES: Mapping[str, tuple[StrategyEntry, ...]] = {
    "buy_hold": (StrategyEntry(id="buy_hold", type="buy_hold"),),
    "buy_hold_spy": (StrategyEntry(id="buy_hold_spy", type="buy_hold_spy"),),
    "random_trader": (
        StrategyEntry(id="random_s0", type="random_trader", params={"seed": 0, "p_trade": 0.5}),
        StrategyEntry(id="random_s42", type="random_trader", params={"seed": 42}),
    ),
    "sma_cross": (StrategyEntry(id="sma_cross", type="sma_cross"),),
}

PORTFOLIOS: Mapping[str, Mapping[str, int]] = {
    "empty": {},
    "held": {"AAA": 10, "CCC": 4, BENCHMARK: 2},
}


@pytest.mark.xfail(
    strict=True, reason="F06 T19 : entrée d'exemple ml_classifier et harnais avec données"
)
def test_every_registry_type_has_sample_entries() -> None:
    assert set(SAMPLE_ENTRIES) == set(REGISTRY)
    for kind, entries in SAMPLE_ENTRIES.items():
        assert entries
        assert all(entry.type == kind for entry in entries)


#: F06 T13 → T19 : `ml_classifier` n'a pas encore d'entrée d'exemple ni de harnais avec données.
_PENDING_T19 = pytest.mark.xfail(
    strict=True, raises=KeyError, reason="F06 T19 : harnais avec données pour ml_classifier"
)


@pytest.mark.parametrize("portfolio", sorted(PORTFOLIOS))
@pytest.mark.parametrize(
    "kind",
    [
        pytest.param(kind, marks=_PENDING_T19) if kind == "ml_classifier" else kind
        for kind in sorted(REGISTRY)
    ],
)
def test_registry_type_has_no_look_ahead(kind: str, portfolio: str) -> None:
    for entry in SAMPLE_ENTRIES[kind]:
        assert_no_look_ahead(
            lambda entry=entry: build(entry), MARKET, SAMPLE, positions=PORTFOLIOS[portfolio]
        )


def test_samples_produce_decisions() -> None:
    """Garde-fou : le harnais compare de vraies décisions (pas seulement des `None`)."""
    decided: set[str] = set()
    for entries in SAMPLE_ENTRIES.values():
        for entry in entries:
            for positions in PORTFOLIOS.values():
                for day in SAMPLE:
                    ctx = _context(MARKET.view(day), day, positions)
                    if build(entry).decide(ctx) is not None:
                        decided.add(entry.id)
    assert decided == {e.id for entries in SAMPLE_ENTRIES.values() for e in entries}
