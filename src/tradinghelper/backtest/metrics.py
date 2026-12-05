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
- `exposure` : moyenne de `(E_t - cash_t) / E_t` ;
- `beta = cov(r, b) / var(b)`, `b` : rendements simples du benchmark sur les dates communes ;
  `alpha = (mean(r - rf_d) - beta * mean(b - rf_d)) * 252` ;
- `excess_vs_buy_hold = cagr - cagr(reference)` sur les dates communes aux deux courbes.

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
    beta: OptionalFinite = None
    alpha: OptionalFinite = None
    excess_vs_buy_hold: OptionalFinite = None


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


def _beta_alpha(
    equity_curve: Sequence[tuple[date, float, float]], benchmark: Mapping[date, float], rf_d: float
) -> tuple[float | None, float | None]:
    """Bêta et alpha sur les dates communes à la courbe et au benchmark : rendements simples entre
    dates communes successives ; `None` avec moins de 2 rendements ou une variance nulle."""
    pairs = [(row[1], benchmark[row[0]]) for row in equity_curve if row[0] in benchmark]
    if len(pairs) < 3:
        return None, None
    values = np.array(pairs, dtype=np.float64)
    if bool(np.any(values[:-1] <= 0)):
        return None, None
    r = values[1:, 0] / values[:-1, 0] - 1
    b = values[1:, 1] / values[:-1, 1] - 1
    variance = float(np.var(b, ddof=1))
    if not variance > 0 or not math.isfinite(variance):
        return None, None
    beta = _finite(float(np.cov(r, b, ddof=1)[0, 1]) / variance)
    if beta is None:
        return None, None
    alpha = (float(np.mean(r)) - rf_d - beta * (float(np.mean(b)) - rf_d)) * SESSIONS_PER_YEAR
    return beta, _finite(alpha)


def _excess_vs_buy_hold(
    equity_curve: Sequence[tuple[date, float, float]],
    reference: Sequence[tuple[date, float, float]] | None,
) -> float | None:
    """`cagr - cagr(reference)`, les deux calculés sur les dates communes aux deux courbes."""
    if reference is None:
        return None
    ref = {row[0]: row[1] for row in reference}
    pairs = [(row[1], ref[row[0]]) for row in equity_curve if row[0] in ref]
    if len(pairs) < 2 or pairs[0][0] <= 0 or pairs[0][1] <= 0:
        return None
    n = len(pairs) - 1
    own = _cagr(pairs[-1][0] / pairs[0][0], n)
    other = _cagr(pairs[-1][1] / pairs[0][1], n)
    return None if own is None or other is None else _finite(own - other)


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
    Toute valeur non finie (dépassement de capacité) devient `None` (R19).
    """
    with np.errstate(all="ignore"):
        return Metrics(**_values(equity_curve, trades, benchmark, reference, rf))


def _values(
    equity_curve: Sequence[tuple[date, float, float]],
    trades: Sequence[Trade],
    benchmark: Mapping[date, float],
    reference: Sequence[tuple[date, float, float]] | None,
    rf: float,
) -> dict[str, float | int | None]:
    equity = np.array([row[1] for row in equity_curve], dtype=np.float64)
    if equity.size < 2 or bool(np.any(equity[:-1] <= 0)):
        return {}
    returns = equity[1:] / equity[:-1] - 1
    n = int(returns.size)
    rf_d = rf / SESSIONS_PER_YEAR
    ratio = float(equity[-1] / equity[0])
    cagr = _cagr(ratio, n)
    max_drawdown, duration = _drawdown(equity)
    cash = np.array([row[2] for row in equity_curve], dtype=np.float64)
    traded = sum(t.qty * t.price for t in trades)
    mean_equity = float(np.mean(equity))
    beta, alpha = _beta_alpha(equity_curve, benchmark, rf_d)
    values: dict[str, float | int | None] = {
        "total_return": _finite(ratio - 1),
        "cagr": cagr,
        "max_drawdown": _finite(max_drawdown),
        "max_drawdown_duration": duration,
        "calmar": (
            _finite(cagr / abs(max_drawdown)) if cagr is not None and max_drawdown < 0 else None
        ),
        "hit_rate": _hit_rate(trades),
        # Moyenne nulle possible par sous-dépassement (ex. [5e-324, 0.0]) : turnover indéfini.
        "turnover": (
            _finite(traded / 2 / mean_equity * SESSIONS_PER_YEAR / n) if mean_equity > 0 else None
        ),
        "exposure": (
            _finite(float(np.mean((equity - cash) / equity))) if bool(np.all(equity > 0)) else None
        ),
        "beta": beta,
        "alpha": alpha,
        "excess_vs_buy_hold": _excess_vs_buy_hold(equity_curve, reference),
    }
    if n >= 2:
        std = float(np.std(returns, ddof=1))
        excess = float(np.mean(returns)) - rf_d
        downside = math.sqrt(float(np.mean(np.minimum(returns - rf_d, 0.0) ** 2)))
        annual = math.sqrt(SESSIONS_PER_YEAR)
        values["volatility"] = _finite(std * annual)
        values["sharpe"] = _finite(excess / std * annual) if std > 0 else None
        values["sortino"] = _finite(excess / downside * annual) if downside > 0 else None
    return values
