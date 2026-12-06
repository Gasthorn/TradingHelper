"""F07 T11 : signaux d'une décision capturée à `D` — action et poids cible (R10)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import pytest

from tradinghelper.backtest.state import PendingOrder
from tradinghelper.portfolio.signals import DecisionSnapshot, signals_for
from tradinghelper.schemas import Signal
from tradinghelper.strategies.base import TargetWeights

D = date(2026, 12, 2)
UNIVERSE = ("AAA", "BBB", "CCC")
TRADABLE = frozenset({*UNIVERSE, "SPY"})


def _order(symbol: str, side: str, qty: int = 3) -> PendingOrder:
    return PendingOrder(decided_on=D, symbol=symbol, side=side, qty=qty, reason="r")  # type: ignore[arg-type]


def _snapshot(**changes: Any) -> DecisionSnapshot:
    base: dict[str, Any] = {
        "strategy_id": "sma_cross",
        "date": D,
        "universe": UNIVERSE,
        "tradable": TRADABLE,
        "positions": {},
        "weights": {},
        "target": None,
        "orders": (),
        "annotations": None,
        "model_id": None,
        "horizon_days": None,
    }
    return DecisionSnapshot(**{**base, **changes})


def _by_symbol(signals: list[Signal]) -> Mapping[str, Signal]:
    return {signal.symbol: signal for signal in signals}


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("ordre_achat", "BUY"),
        ("ordre_vente", "SELL"),
        ("sous_min_rebalance", "HOLD"),
        ("decide_none", "HOLD"),
        ("sans_barre", "HOLD"),
    ],
)
def test_action_from_orders(case: str, expected: str) -> None:
    """BUY/SELL ⇔ ordre en attente décidé à `D` sur le symbole ; HOLD sinon."""
    snapshots = {
        "ordre_achat": _snapshot(
            target=TargetWeights({"AAA": 0.5}), orders=(_order("AAA", "BUY"),)
        ),
        "ordre_vente": _snapshot(
            positions={"AAA": 5}, weights={"AAA": 0.5}, target=TargetWeights({}),
            orders=(_order("AAA", "SELL", 5),),
        ),
        # Poids cible différent du poids courant, mais écart < min_rebalance : aucun ordre.
        "sous_min_rebalance": _snapshot(
            positions={"AAA": 5}, weights={"AAA": 0.5}, target=TargetWeights({"AAA": 0.52})
        ),
        "decide_none": _snapshot(positions={"AAA": 5}, weights={"AAA": 0.5}),
        # Cible > 0 mais pas de barre à D : le moteur ne passe aucun ordre.
        "sans_barre": _snapshot(target=TargetWeights({"AAA": 0.3})),
    }  # fmt: skip

    signals = _by_symbol(signals_for(snapshots[case]))

    assert signals["AAA"].action == expected
    assert {signals[s].action for s in ("BBB", "CCC")} == {"HOLD"}


def test_target_weight_rules() -> None:
    target = TargetWeights({"AAA": 0.4, "BBB": 0.6})
    decided = _by_symbol(
        signals_for(
            _snapshot(
                positions={"CCC": 2, "OLD": 4},
                weights={"CCC": 0.1, "OLD": 0.2},
                target=target,
                orders=(_order("AAA", "BUY"), _order("CCC", "SELL", 2), _order("OLD", "SELL", 4)),
            )
        )
    )
    kept = _by_symbol(
        signals_for(_snapshot(positions={"AAA": 3}, weights={"AAA": 0.35, "BBB": 0.0}))
    )

    assert decided["AAA"].target_weight == 0.4
    assert decided["BBB"].target_weight == 0.6
    assert decided["CCC"].target_weight == 0.0  # absent des poids cibles
    assert decided["OLD"].target_weight == 0.0  # liquidé : non négociable (F04 R8)
    assert (decided["OLD"].action, decided["CCC"].action) == ("SELL", "SELL")
    assert kept["AAA"].target_weight == 0.35  # decide à None : poids courant w_s(D)
    assert kept["BBB"].target_weight == 0.0
    assert kept["CCC"].target_weight == 0.0


@pytest.mark.parametrize(("raw", "bounded"), [(1.0000000001, 1.0), (-1e-12, 0.0)])
def test_target_weight_bounded(raw: float, bounded: float) -> None:
    """Arrondis du moteur : le poids publié reste dans `[0, 1]` (contrat §4)."""
    signals = _by_symbol(signals_for(_snapshot(positions={"AAA": 1}, weights={"AAA": raw})))

    assert signals["AAA"].target_weight == bounded


def test_signals_fields_and_order() -> None:
    signals = signals_for(_snapshot(target=TargetWeights({"CCC": 0.2})))

    assert [s.symbol for s in signals] == sorted(UNIVERSE)
    assert all(s.strategy_id == "sma_cross" for s in signals)
    assert all(isinstance(s, Signal) for s in signals)
