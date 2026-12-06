"""F07 T11 à T13 : signaux d'une décision capturée à `D` (R10), fusion et `latest` (R11, R12)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from tradinghelper.backtest.state import PendingOrder
from tradinghelper.portfolio.signals import (
    DecisionSnapshot,
    latest_source,
    merge_signals,
    signals_for,
)
from tradinghelper.schemas import Signal, SignalsFile
from tradinghelper.strategies.base import SignalAnnotation, TargetWeights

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


# --- T12 : symboles de signal et champs facultatifs (R10) ---------------------------------------


def test_signal_symbols() -> None:
    """Univers, positions après `D` et ordres de `D` : benchmark de `buy_hold_spy`, symbole retiré
    de l'univers en liquidation ; triés par symbole, sans doublon."""
    spy = signals_for(
        _snapshot(
            strategy_id="buy_hold_spy",
            target=TargetWeights({"SPY": 1.0}),
            orders=(_order("SPY", "BUY"),),
        )
    )
    held = signals_for(_snapshot(positions={"SPY": 3, "AAA": 1}, weights={"SPY": 0.9, "AAA": 0.1}))
    liquidated = signals_for(
        _snapshot(
            positions={"OLD": 4}, weights={"OLD": 0.2}, target=TargetWeights({}),
            orders=(_order("OLD", "SELL", 4),),
        )
    )  # fmt: skip

    assert [s.symbol for s in spy] == ["AAA", "BBB", "CCC", "SPY"]
    assert _by_symbol(spy)["SPY"].action == "BUY"
    assert [s.symbol for s in held] == ["AAA", "BBB", "CCC", "SPY"]
    assert [s.symbol for s in liquidated] == ["AAA", "BBB", "CCC", "OLD"]
    assert _by_symbol(liquidated)["OLD"].action == "SELL"


def test_baseline_nulls() -> None:
    signals = signals_for(
        _snapshot(target=TargetWeights({"AAA": 0.5}), orders=(_order("AAA", "BUY"),))
    )

    for signal in signals:
        assert signal.confidence is None
        assert signal.explanation is None
        assert signal.horizon_days is None
        assert signal.model_id is None
    dumped = signals[0].model_dump(mode="json")
    assert {k: dumped[k] for k in ("confidence", "horizon_days", "model_id", "explanation")} == {
        "confidence": None, "horizon_days": None, "model_id": None, "explanation": None,
    }  # fmt: skip


EXPLANATION = (("ret_5", -0.9), ("ret_1", 0.5), ("vol_20", 0.3), ("rsi_14", 0.2), ("macd", -0.05))


def test_ml_fields() -> None:
    """Avec annotation : confiance, 5 contributions, horizon et `model_id` ; sans ligne de
    features : confiance et explication `null`, horizon et `model_id` renseignés ; sans
    champion : `model_id` `null`."""
    annotations = {"AAA": SignalAnnotation(confidence=0.67, explanation=EXPLANATION)}
    ml = _by_symbol(
        signals_for(
            _snapshot(
                strategy_id="lgbm_dir5", annotations=annotations,
                model_id="lgbm_dir5_20261122_ab12cd", horizon_days=5,
                target=TargetWeights({"AAA": 0.15}), orders=(_order("AAA", "BUY"),),
            )
        )
    )  # fmt: skip
    no_champion = signals_for(_snapshot(strategy_id="lgbm_dir5", annotations={}, horizon_days=5))

    aaa = ml["AAA"]
    assert (aaa.action, aaa.confidence, aaa.horizon_days) == ("BUY", 0.67, 5)
    assert aaa.model_id == "lgbm_dir5_20261122_ab12cd"
    assert aaa.explanation is not None
    assert [(c.feature, c.contribution) for c in aaa.explanation] == list(EXPLANATION)
    bbb = ml["BBB"]  # candidat sans ligne de features à D
    assert (bbb.confidence, bbb.explanation) == (None, None)
    assert (bbb.horizon_days, bbb.model_id) == (5, "lgbm_dir5_20261122_ab12cd")
    assert all(s.model_id is None and s.confidence is None for s in no_champion)
    assert all(s.horizon_days == 5 for s in no_champion)


# --- T13 : fusion par stratégie et fichier `latest` (R11, R12) ----------------------------------

NOW = datetime(2026, 12, 2, 22, 45, tzinfo=UTC)
LATER = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)


def _signal(strategy_id: str, symbol: str, action: str = "HOLD", weight: float = 0.0) -> Signal:
    return Signal(
        strategy_id=strategy_id, symbol=symbol, action=action, confidence=None,  # type: ignore[arg-type]
        target_weight=weight, horizon_days=None,
    )  # fmt: skip


def _keys(file: SignalsFile) -> list[tuple[str, str]]:
    return [(s.strategy_id, s.symbol) for s in file.signals]


def test_merge_new_file() -> None:
    """Sans fichier existant : entrées de toutes les stratégies, triées par `(strategy_id,
    symbol)` quel que soit l'ordre reçu."""
    new = {
        "sma_cross": [_signal("sma_cross", "BBB"), _signal("sma_cross", "AAA")],
        "buy_hold": [_signal("buy_hold", "CCC"), _signal("buy_hold", "AAA")],
    }

    merged = merge_signals(None, new, D, NOW)

    assert merged is not None
    assert (merged.schema_version, merged.date, merged.generated_at) == (1, D, NOW)
    assert _keys(merged) == [
        ("buy_hold", "AAA"), ("buy_hold", "CCC"), ("sma_cross", "AAA"), ("sma_cross", "BBB"),
    ]  # fmt: skip


def test_merge_replaces_by_strategy() -> None:
    """Entrées des stratégies avancées remplacées (symboles disparus compris) ; celles des autres
    stratégies conservées telles quelles, `generated_at` mis à jour."""
    existing = SignalsFile(
        schema_version=1, date=D, generated_at=NOW,
        signals=[
            _signal("buy_hold", "AAA", weight=0.5),
            _signal("lgbm_dir5", "AAA"),
            _signal("lgbm_dir5", "OLD", "SELL"),
            _signal("sma_cross", "AAA", weight=0.25),
        ],
    )  # fmt: skip
    new = {"lgbm_dir5": [_signal("lgbm_dir5", "AAA", "BUY", 0.15), _signal("lgbm_dir5", "BBB")]}

    merged = merge_signals(existing, new, D, LATER)

    assert merged is not None
    assert merged.generated_at == LATER
    assert _keys(merged) == [
        ("buy_hold", "AAA"), ("lgbm_dir5", "AAA"), ("lgbm_dir5", "BBB"), ("sma_cross", "AAA"),
    ]  # fmt: skip
    assert merged.signals[0] == existing.signals[0]
    assert merged.signals[1].action == "BUY"
    assert merged.signals[3] == existing.signals[3]


def test_merge_unchanged_returns_none() -> None:
    """Même contenu hors `generated_at` → `None` (fichier non réécrit, R11)."""
    signals = [_signal("buy_hold", "AAA", weight=0.5), _signal("sma_cross", "AAA")]
    existing = SignalsFile(schema_version=1, date=D, generated_at=NOW, signals=signals)

    assert merge_signals(existing, {"sma_cross": [_signal("sma_cross", "AAA")]}, D, LATER) is None
    assert merge_signals(existing, {}, D, LATER) is None
    changed = merge_signals(existing, {"sma_cross": [_signal("sma_cross", "AAA", "BUY")]}, D, LATER)
    assert changed is not None


def test_merge_rejects_other_date() -> None:
    existing = SignalsFile(schema_version=1, date=date(2026, 12, 1), generated_at=NOW, signals=[])

    with pytest.raises(ValueError, match="2026-12-01"):
        merge_signals(existing, {}, D, NOW)


def test_merge_rejects_foreign_strategy_entries() -> None:
    with pytest.raises(ValueError, match="buy_hold"):
        merge_signals(None, {"sma_cross": [_signal("buy_hold", "AAA")]}, D, NOW)


def test_latest_source_most_recent(tmp_path: Path) -> None:
    """Fichier de la date la plus récente, quel que soit l'ordre ; liste vide → `None`."""
    older, newest, middle = (
        (date(2026, 11, 30), tmp_path / "2026-11-30.json"),
        (date(2026, 12, 2), tmp_path / "2026-12-02.json"),
        (date(2026, 12, 1), tmp_path / "2026-12-01.json"),
    )

    assert latest_source([older, newest, middle]) == newest[1]
    # Relance d'une date antérieure (rattrapage) : `latest` ne recule pas.
    assert latest_source([newest, older]) == newest[1]
    assert latest_source([older]) == older[1]
    assert latest_source([]) is None
