"""Métriques ML des prédictions out-of-sample (F06 R4).

Module pur (numpy) : pas de scikit-learn (décision du plan). Les entrées sont des labels
`y` dans `{0, 1}` et des probabilités `p` dans `[0, 1]`, de même taille, non vides ; sinon
`ValueError`.
"""

from __future__ import annotations

from typing import Final

import numpy as np
import numpy.typing as npt

from tradinghelper.data.market import DateArray, FloatArray
from tradinghelper.schemas import CALIBRATION_BINS, CalibrationBin, MlMetrics

#: Borne des probabilités de la log-loss : une erreur certaine coûte `-ln(1e-15)` ≈ 34,5.
LOG_LOSS_EPS: Final = 1e-15


def auc(y: FloatArray, p: FloatArray) -> float | None:
    """Aire sous la courbe ROC (statistique de Mann-Whitney sur les rangs moyens) : probabilité
    qu'un positif ait un `p` supérieur à un négatif, les ex aequo comptant pour moitié. `None` si
    `y` ne contient qu'une classe."""
    _check(y, p)
    positives = int(np.count_nonzero(y == 1.0))
    negatives = y.size - positives
    if positives == 0 or negatives == 0:
        return None
    ranks = _average_ranks(p)
    rank_sum = float(ranks[y == 1.0].sum())
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


def log_loss(y: FloatArray, p: FloatArray) -> float:
    """Entropie croisée moyenne, `p` borné à `[1e-15, 1 - 1e-15]` (toujours finie)."""
    _check(y, p)
    clipped = np.clip(p, LOG_LOSS_EPS, 1.0 - LOG_LOSS_EPS)
    losses = -(y * np.log(clipped) + (1.0 - y) * np.log1p(-clipped))
    return float(losses.mean())


def accuracy(y: FloatArray, p: FloatArray) -> float:
    """Part des prédictions justes, prédiction = `1[p > 0.5]` (`p = 0.5` compte comme 0)."""
    _check(y, p)
    predicted = (p > 0.5).astype(np.float64)
    return float(np.mean(predicted == y))


def calibration(
    y: FloatArray,
    p: FloatArray,
    dates: DateArray,
    symbols: npt.NDArray[np.str_],
    bins: int = CALIBRATION_BINS,
) -> list[CalibrationBin]:
    """Classes de calibration à effectifs égaux de `p` (R4) : prédictions triées par
    `(p, date, symbol)` (ex aequo départagés par la clé de ligne), découpées en `min(bins, n)`
    classes de tailles égales à 1 près (les premières plus grandes). Chaque classe donne son
    `p` moyen, la fréquence observée du label et son effectif."""
    _check(y, p)
    if dates.shape != y.shape or symbols.shape != y.shape:
        raise ValueError(
            f"dates et symbols doivent avoir la taille de y ({dates.shape}, {symbols.shape}, "
            f"{y.shape})"
        )
    order = np.lexsort((symbols, dates, p))
    return [
        CalibrationBin(p_mean=float(p[part].mean()), observed=float(y[part].mean()), n=part.size)
        for part in np.array_split(order, min(bins, y.size))
    ]


def ml_metrics(y: FloatArray, p: FloatArray) -> MlMetrics:
    """`auc` (`None` si une seule classe), `log_loss`, `accuracy`, `n_predictions` et
    `positive_rate` (part des labels à 1) des prédictions OOS (R4)."""
    _check(y, p)
    return MlMetrics(
        auc=auc(y, p),
        log_loss=log_loss(y, p),
        accuracy=accuracy(y, p),
        n_predictions=int(y.size),
        positive_rate=float(y.mean()),
    )


def _average_ranks(values: FloatArray) -> FloatArray:
    """Rangs (à partir de 1) de `values`, ex aequo au rang moyen de leur groupe."""
    order = np.argsort(values, kind="stable")
    sorted_values = values[order]
    starts = np.flatnonzero(np.r_[True, sorted_values[1:] != sorted_values[:-1]])
    ends = np.r_[starts[1:], values.size]
    group_ranks = (starts + 1 + ends) / 2.0  # moyenne des rangs starts+1 .. ends
    ranks = np.empty(values.size, dtype=np.float64)
    ranks[order] = np.repeat(group_ranks, ends - starts)
    return ranks


def _check(y: FloatArray, p: FloatArray) -> None:
    if y.ndim != 1 or p.ndim != 1 or y.size != p.size:
        raise ValueError(f"y et p doivent être des vecteurs de même taille ({y.shape}, {p.shape})")
    if y.size == 0:
        raise ValueError("y et p vides : aucune prédiction à évaluer")
    if not np.isin(y, (0.0, 1.0)).all():
        raise ValueError("y doit ne contenir que 0 et 1")
    if not (np.isfinite(p).all() and (p >= 0.0).all() and (p <= 1.0).all()):
        raise ValueError("p doit être fini et dans [0, 1]")
