"""Métriques de performance d'un portefeuille (F04 R18, R19) : module pur, numpy uniquement.

Avec `r_t = E_t / E_{t-1} - 1`, `N` le nombre de rendements et `rf_d = rf / 252` :
- `total_return = E_last / E_first - 1` ; `cagr = (E_last / E_first)^(252 / N) - 1` ;
- `volatility = std(r, ddof=1) * sqrt(252)` ;
- `sharpe = (mean(r) - rf_d) / std(r, ddof=1) * sqrt(252)` ;
- `sortino = (mean(r) - rf_d) / sqrt(mean(min(r - rf_d, 0)^2)) * sqrt(252)` ;
- `max_drawdown = min_t(E_t / max_{u<=t} E_u - 1)` ; `max_drawdown_duration` : plus longue suite
  de séances sous le précédent plus haut ; `calmar = cagr / |max_drawdown|` ;
- `hit_rate` : part des ventes avec `realized_pnl > 0` ;
- `turnover = somme(qty * price) des trades / 2 / mean(E) * 252 / N` ;
- `exposure` : moyenne de `(E_t - cash_t) / E_t`.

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

type FloatArray = np.ndarray[tuple[int], np.dtype[np.float64]]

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
    max_drawdown: OptionalFinite = None
    max_drawdown_duration: Annotated[int | None, Field(ge=0)] = None
    calmar: OptionalFinite = None
    hit_rate: OptionalFinite = None
    turnover: OptionalFinite = None
    exposure: OptionalFinite = None


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _cagr(ratio: float, n: int) -> float | None:
    try:
        return _finite(ratio ** (SESSIONS_PER_YEAR / n) - 1)
    except OverflowError:
        return None


def _drawdown(equity: FloatArray) -> tuple[float, int]:
    """`(max_drawdown, max_drawdown_duration)` ; la durée compte les séances consécutives sous
    le plus haut précédent, jusqu'au retour à ce plus haut ou à la fin de la courbe."""
    peaks = np.maximum.accumulate(equity)
    longest = run = 0
    for below in equity < peaks:
        run = run + 1 if below else 0
        longest = max(longest, run)
    return float(np.min(equity / peaks - 1)), longest


def _hit_rate(trades: Sequence[Trade]) -> float | None:
    sells = [t for t in trades if t.side == "SELL"]
    if not sells:
        return None
    return sum(1 for t in sells if t.realized_pnl is not None and t.realized_pnl > 0) / len(sells)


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
    cagr = _cagr(ratio, n)
    max_drawdown, duration = _drawdown(equity)
    cash = np.array([row[2] for row in equity_curve], dtype=np.float64)
    traded = sum(t.qty * t.price for t in trades)
    values: dict[str, float | int | None] = {
        "total_return": _finite(ratio - 1),
        "cagr": cagr,
        "max_drawdown": max_drawdown,
        "max_drawdown_duration": duration,
        "calmar": (
            _finite(cagr / abs(max_drawdown)) if cagr is not None and max_drawdown < 0 else None
        ),
        "hit_rate": _hit_rate(trades),
        "turnover": _finite(traded / 2 / float(np.mean(equity)) * SESSIONS_PER_YEAR / n),
        "exposure": (
            float(np.mean((equity - cash) / equity)) if bool(np.all(equity > 0)) else None
        ),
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
