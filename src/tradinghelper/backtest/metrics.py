"""Métriques de performance d'un portefeuille (F04 R18, R19) : module pur, numpy uniquement.

Avec `r_t = E_t / E_{t-1} - 1`, `N` le nombre de rendements et `rf_d = rf / 252` :
- `total_return = E_last / E_first - 1` ; `cagr = (E_last / E_first)^(252 / N) - 1` ;
- `volatility = std(r, ddof=1) * sqrt(252)` ;
- `sharpe = (mean(r) - rf_d) / std(r, ddof=1) * sqrt(252)` ;
- `sortino = (mean(r) - rf_d) / sqrt(mean(min(r - rf_d, 0)^2)) * sqrt(252)`.

Une métrique indéfinie (pas assez de points, écart-type nul, equity nulle, valeur non
représentable) vaut `None` : `Metrics` ne contient jamais `NaN` ni infini (R19).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Annotated, Final

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from tradinghelper.backtest.state import Trade

#: Séances par an (annualisation).
SESSIONS_PER_YEAR: Final = 252

type OptionalFinite = Annotated[float | None, Field(allow_inf_nan=False)]


class Metrics(BaseModel):
    """Métriques d'une courbe d'equity ; `None` si indéfinie (R19)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_return: OptionalFinite = None
    cagr: OptionalFinite = None
    volatility: OptionalFinite = None
    sharpe: OptionalFinite = None
    sortino: OptionalFinite = None


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _cagr(ratio: float, n: int) -> float | None:
    try:
        return _finite(ratio ** (SESSIONS_PER_YEAR / n) - 1)
    except OverflowError:
        return None


def compute(
    equity_curve: Sequence[tuple[date, float, float]],
    trades: Sequence[Trade],
    benchmark: Mapping[date, float],
    reference: Sequence[tuple[date, float, float]] | None = None,
    rf: float = 0.0,
) -> Metrics:
    """Métriques de R18 pour une courbe `(séance, equity, cash)` (R15).

    `trades` : trades du portefeuille ; `benchmark` : `adj_close` du benchmark par date ;
    `reference` : courbe de `buy_hold` (F05) ; `rf` : taux sans risque annuel simple.
    """
    equity = np.array([row[1] for row in equity_curve], dtype=np.float64)
    if equity.size < 2 or bool(np.any(equity[:-1] <= 0)):
        return Metrics()
    returns = equity[1:] / equity[:-1] - 1
    n = int(returns.size)
    rf_d = rf / SESSIONS_PER_YEAR
    ratio = float(equity[-1] / equity[0])
    values: dict[str, float | None] = {
        "total_return": _finite(ratio - 1),
        "cagr": _cagr(ratio, n),
    }
    if n >= 2:
        std = float(np.std(returns, ddof=1))
        excess = float(np.mean(returns)) - rf_d
        downside = math.sqrt(float(np.mean(np.minimum(returns - rf_d, 0.0) ** 2)))
        annual = math.sqrt(SESSIONS_PER_YEAR)
        values["volatility"] = _finite(std * annual)
        values["sharpe"] = _finite(excess / std * annual) if std > 0 else None
        values["sortino"] = _finite(excess / downside * annual) if downside > 0 else None
    return Metrics(**values)
