"""Promotion d'un candidat (F06 R5) : module pur, sans E/S.

`evaluate_candidate` applique les trois conditions de R5 au candidat le plus récent d'une
famille ; la CLI (`th promote`) vérifie avant la cohérence de `baselines.json` (R7) et applique
ensuite les transitions de statut (R8, T26).

T25 : `Candidate`, `common_period`, `evaluate_candidate`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Final

from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.ranking import random_percentile
from tradinghelper.schemas import (
    BaselinesFile,
    ModelCard,
    OosEquityFile,
    PromotionCondition,
    PromotionResult,
)

#: Seuil de `random_percentile(sharpe)` (R5, condition 2).
MIN_RANDOM_PERCENTILE: Final = 0.75
#: Tolérance d'égalité des Sharpe pour un rafraîchissement (même `recipe_hash`, R5).
REFRESH_TOLERANCE: Final = 1e-9
#: Nombre minimal de séances de la période commune (un rendement au moins).
MIN_COMMON_SESSIONS: Final = 2


@dataclass(frozen=True)
class Candidate:
    """Modèle évalué : model card et courbe OOS (`oos_equity.json`)."""

    card: ModelCard
    equity: OosEquityFile


def common_period(a: ModelCard, b: ModelCard) -> tuple[date, date] | None:
    """Intersection des `oos_period` des deux cards ; `None` si elles sont disjointes."""
    start = max(a.oos_period[0], b.oos_period[0])
    end = min(a.oos_period[1], b.oos_period[1])
    return (start, end) if start <= end else None


def _common_sharpe(
    model: Candidate, period: tuple[date, date], benchmark: Mapping[date, float], rf: float
) -> float | None:
    """Sharpe (`metrics.compute`, sans trades) des lignes de la courbe OOS comprises dans
    `period` ; `None` s'il y a moins de `MIN_COMMON_SESSIONS` lignes."""
    start, end = period
    rows = [(day, equity, cash) for day, equity, cash in model.equity.equity_curve
            if start <= day <= end]  # fmt: skip
    if len(rows) < MIN_COMMON_SESSIONS:
        return None
    return compute(rows, (), benchmark, rf=rf).sharpe


def evaluate_candidate(
    candidate: Candidate,
    champion: Candidate | None,
    baselines: BaselinesFile,
    benchmark: Mapping[date, float],
    rf: float,
) -> PromotionResult:
    """Conditions de R5, dans l'ordre de `failed` :

    1. `beats_champion` : sans champion, vraie ; sinon Sharpe du candidat sur la période commune
       `>` celui du champion (`>= champion - 1e-9` si même `recipe_hash`, rafraîchissement) ;
       fausse si un Sharpe est `None` ou si la période commune a moins de 2 séances ;
    2. `random_percentile` : `random_percentile(sharpe de la card, Sharpe des random traders)
       >= 0.75` ; fausse si `None` ;
    3. `excess_vs_buy_hold` : `excess_vs_buy_hold` de la card `> 0` ; fausse si `None`.

    `evaluated_on` = séance `S` du candidat.
    """
    period: tuple[date, date] | None = None
    sharpe_common: float | None = None
    champion_sharpe: float | None = None
    refresh = False
    failed: list[PromotionCondition] = []
    if champion is not None:
        refresh = candidate.card.recipe_hash == champion.card.recipe_hash
        period = common_period(candidate.card, champion.card)
        if period is not None:
            sharpe_common = _common_sharpe(candidate, period, benchmark, rf)
            champion_sharpe = _common_sharpe(champion, period, benchmark, rf)
        if not _beats(sharpe_common, champion_sharpe, refresh=refresh):
            failed.append("beats_champion")
    financial = candidate.card.metrics_oos.financial
    percentile = random_percentile(financial.sharpe, baselines.random.metrics["sharpe"])
    if percentile is None or percentile < MIN_RANDOM_PERCENTILE:
        failed.append("random_percentile")
    if financial.excess_vs_buy_hold is None or not financial.excess_vs_buy_hold > 0:
        failed.append("excess_vs_buy_hold")
    return PromotionResult(
        evaluated_on=candidate.card.session,
        promoted=not failed,
        random_percentile=percentile,
        common_period=period,
        sharpe_common=sharpe_common,
        champion_sharpe_common=champion_sharpe,
        refresh=refresh,
        failed=failed,
    )


def _beats(candidate: float | None, champion: float | None, *, refresh: bool) -> bool:
    if candidate is None or champion is None:
        return False
    if refresh:
        return candidate >= champion - REFRESH_TOLERANCE
    return candidate > champion
