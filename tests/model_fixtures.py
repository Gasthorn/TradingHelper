"""Registres de modèles de test écrits à la main (F06), sans passer par `write_model`.

`card_data` renvoie une model card valide (contrat §5) pour une famille et une séance ;
`write_registry` écrit les dossiers `{model_id}/` et `registry.json` sous une racine.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.schemas import Metrics

METRIC_NAMES = list(Metrics.model_fields)
GIT_SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"


def model_id(family: str, session: date, h6: str = "ab12cd") -> str:
    return f"{family}_{session:%Y%m%d}_{h6}"


def _metrics(value: float) -> dict[str, Any]:
    data: dict[str, Any] = {name: value for name in METRIC_NAMES}
    data["max_drawdown_duration"] = 12
    data["hit_rate"] = None
    return data


def card_data(
    family: str = "lgbm_dir5",
    session: date = date(2026, 12, 4),
    *,
    h6: str = "ab12cd",
    features: Sequence[str] = FEATURE_COLUMNS,
    feature_set_version: int = FEATURE_SET_VERSION,
    sharpe: float = 0.5,
) -> dict[str, Any]:
    """Model card valide : un segment de test `[2026-07-01, session]`, 20 prédictions."""
    return {
        "schema_version": 1,
        "model_id": model_id(family, session, h6),
        "family": family,
        "created_at": "2026-12-05T03:10:00Z",
        "session": session.isoformat(),
        "git_sha": GIT_SHA,
        "data_hash": "sha256:" + "ab" * 32,
        "recipe_hash": "sha256:" + "9c" * 32,
        "feature_set_version": feature_set_version,
        "features": list(features),
        "seed": 42,
        "params": {
            "h": 5, "threshold": 0.0, "buy_threshold": 0.55, "sell_threshold": 0.45,
            "max_weight": 0.15, "test_months": 3, "val_months": 6, "hyperparams": {},
        },
        "backtest_config": {
            "initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
            "slippage_bps": 5.0, "min_rebalance": 0.02, "risk_free_rate": 0.0, "train_years": 5,
        },
        "train_period": ["2021-12-06", session.isoformat()],
        "n_iter": 212,
        "oos_period": ["2026-07-01", session.isoformat()],
        "segments": [
            {"train_start": "2021-07-01", "train_end": "2026-06-30", "test_start": "2026-07-01",
             "test_end": session.isoformat(), "n_iter": 187},
        ],
        "metrics_oos": {
            "financial": {**_metrics(0.1), "sharpe": sharpe},
            "ml": {"auc": 0.531, "log_loss": 0.6912, "accuracy": 0.521, "n_predictions": 20,
                   "positive_rate": 0.55},
            "calibration": [
                {"p_mean": 0.44, "observed": 0.4, "n": 10},
                {"p_mean": 0.58, "observed": 0.7, "n": 10},
            ],
        },
    }  # fmt: skip


def equity_data(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "model_id": card["model_id"],
        "equity_curve": [["2026-07-01", 10000.0, 10000.0], [card["session"], 10100.0, 500.0]],
    }


@dataclass(frozen=True)
class StoredModel:
    """Modèle écrit par `write_registry` ; `equity` remplace la courbe OOS par défaut (deux
    points), `promotion` le résultat d'évaluation (`null` par défaut)."""

    card: dict[str, Any]
    text: str = "tree\nmodèle de test\n"
    status: str = "candidate"
    equity: list[list[Any]] | None = None
    promotion: dict[str, Any] | None = None


def write_registry(
    root: Path, models: Sequence[StoredModel], *, champion: str | None = None
) -> dict[str, Any]:
    """Écrit les dossiers des modèles et `registry.json` (une famille par carte ; le champion
    éventuel reçoit le statut `champion` et une entrée d'historique)."""
    families: dict[str, Any] = {}
    history: list[dict[str, Any]] = []
    for stored in models:
        card = stored.card
        folder = root / card["model_id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
        equity = equity_data(card)
        if stored.equity is not None:
            equity["equity_curve"] = stored.equity
        (folder / "oos_equity.json").write_text(json.dumps(equity), encoding="utf-8")
        (folder / "model.txt").write_bytes(stored.text.encode("utf-8"))
        status = "champion" if card["model_id"] == champion else stored.status
        family = families.setdefault(card["family"], {"champion": None, "models": []})
        family["models"].append(
            {"model_id": card["model_id"], "session": card["session"], "status": status,
             "deleted": False, "promotion": stored.promotion}
        )  # fmt: skip
        if status == "champion":
            family["champion"] = card["model_id"]
            history.append(
                {"session": card["session"], "family": card["family"], "from_model_id": None,
                 "to_model_id": card["model_id"]}
            )  # fmt: skip
    registry = {"schema_version": 1, "families": families, "history": history}
    (root / "registry.json").write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return registry


def baselines_data(
    sharpes: Sequence[float | None],
    *,
    period: tuple[str, str] = ("2026-07-01", "2026-12-04"),
    data_hash: str = "sha256:" + "ab" * 32,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`baselines.json` valide (contrat §8) dont la distribution des Sharpe des random traders
    vaut `sharpes` (seeds `0..n-1`) ; période, `data_hash` et config de `card_data` par défaut."""
    from tradinghelper.backtest.ranking import percentile_summary

    n = len(sharpes)
    values: dict[str, list[float | None]] = {name: [0.1] * n for name in METRIC_NAMES}
    values["sharpe"] = list(sharpes)
    return {
        "schema_version": 1,
        "generated_at": "2026-12-05T03:20:41Z",
        "git_sha": GIT_SHA,
        "data_hash": data_hash,
        "period": list(period),
        "config": config or card_data()["backtest_config"],
        "baselines": [
            {"strategy_id": "buy_hold", "type": "buy_hold", "seed": None, "metrics": _metrics(0.1)}
        ],
        "random": {
            "p_trade": 0.1,
            "seeds": list(range(n)),
            "metrics": values,
            "percentiles": {name: percentile_summary(v).model_dump() for name, v in values.items()},
        },
    }
