"""Promotion d'un candidat (F06 R5) : module pur, sans E/S.

`evaluate_candidate` applique les trois conditions de R5 au candidat le plus récent d'une
famille ; la CLI (`th promote`) vérifie avant la cohérence de `baselines.json` (R7) et applique
ensuite les transitions de statut (R8, T26).

- T25 : `Candidate`, `common_period`, `evaluate_candidate` (R5) ;
- T26 : `apply_promotion` (transitions de statut, R8), `select_deletions` et `mark_deleted`
  (rétention, R10).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final

from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.ranking import random_percentile
from tradinghelper.schemas import (
    BaselinesFile,
    ChampionChange,
    FamilyRegistry,
    ModelCard,
    ModelStatus,
    OosEquityFile,
    PromotionCondition,
    PromotionResult,
    Registry,
    RegistryModel,
)

#: Seuil de `random_percentile(sharpe)` (R5, condition 2).
MIN_RANDOM_PERCENTILE: Final = 0.75
#: Tolérance d'égalité des Sharpe pour un rafraîchissement (même `recipe_hash`, R5).
REFRESH_TOLERANCE: Final = 1e-9
#: Nombre minimal de séances de la période commune (un rendement au moins).
MIN_COMMON_SESSIONS: Final = 2
#: Un `candidate` plus ancien que le candidat évalué de plus de ce délai est retraité (R8).
CANDIDATE_MAX_AGE: Final = timedelta(days=28)
#: Nombre de modèles conservés par famille, champion en plus s'il est plus ancien (R10).
KEEP_MODELS: Final = 5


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


def _family(registry: Registry, family: str) -> FamilyRegistry:
    entry = registry.families.get(family)
    if entry is None:
        raise ValueError(f"famille inconnue du registre : {family!r}")
    return entry


def _with_family(registry: Registry, family: str, entry: FamilyRegistry,
                 history: list[ChampionChange] | None = None) -> Registry:  # fmt: skip
    """Nouveau registre où `family` est remplacée par `entry`, entièrement revalidé depuis un
    dump (`model_copy` ne vérifie pas les invariants du contrat §5)."""
    families = {**registry.families, family: entry}
    return Registry.model_validate(
        {
            "schema_version": registry.schema_version,
            "families": {name: value.model_dump() for name, value in families.items()},
            "history": [c.model_dump() for c in (registry.history if history is None else history)],
        }
    )


def apply_promotion(
    registry: Registry, family: str, candidate_id: str, result: PromotionResult
) -> Registry:
    """Transitions de R8 pour le candidat évalué `candidate_id` de séance `S` :

    - son entrée reçoit `promotion = result` ;
    - promu : il devient `champion`, l'ancien champion `retired`, et l'événement
      `{S, family, from_model_id, to_model_id}` est ajouté à `history` (sauf s'il était déjà
      champion : réappliquer le même résultat ne change rien) ;
    - non promu : il reste `candidate` ;
    - tout autre `candidate` dont la séance précède `S` de plus de 28 jours devient `retired`.

    Pur : renvoie un nouveau registre. `ValueError` si la famille ou le modèle est inconnu.
    """
    entry = _family(registry, family)
    current = next((m for m in entry.models if m.model_id == candidate_id), None)
    if current is None:
        raise ValueError(f"{family} : modèle inconnu du registre : {candidate_id!r}")
    session = current.session
    previous = entry.champion
    promote = result.promoted and previous != candidate_id

    def status(model: RegistryModel) -> ModelStatus:
        if model.model_id == candidate_id:
            return "champion" if result.promoted else model.status
        if promote and model.model_id == previous:
            return "retired"
        if model.status == "candidate" and session - model.session > CANDIDATE_MAX_AGE:
            return "retired"
        return model.status

    models = [
        model.model_copy(
            update={"status": status(model)}
            | ({"promotion": result} if model.model_id == candidate_id else {})
        )
        for model in entry.models
    ]
    champion = candidate_id if result.promoted else previous
    history = list(registry.history)
    if promote:
        history.append(ChampionChange(session=session, family=family, from_model_id=previous,
                                      to_model_id=candidate_id))  # fmt: skip
    return _with_family(registry, family, FamilyRegistry(champion=champion, models=models), history)


def select_deletions(registry: Registry, family: str, keep: int = KEEP_MODELS) -> list[str]:
    """Modèles de `family` à supprimer (R10) : ceux non encore supprimés au-delà des `keep`
    plus récents (par séance puis `model_id`), le champion étant toujours conservé. Triés par
    séance puis `model_id` ; vide pour une famille inconnue."""
    entry = registry.families.get(family)
    if entry is None:
        return []
    alive = sorted(
        (m for m in entry.models if not m.deleted), key=lambda m: (m.session, m.model_id)
    )
    older = alive[: max(0, len(alive) - keep)]
    return [m.model_id for m in older if m.model_id != entry.champion]


def mark_deleted(registry: Registry, family: str, model_ids: Sequence[str]) -> Registry:
    """Marque `model_ids` de `family` `retired` et `deleted` (entrées conservées, R10)."""
    entry = _family(registry, family)
    if entry.champion in model_ids:
        raise ValueError(f"{family} : le champion {entry.champion} ne peut pas être supprimé")
    chosen = set(model_ids)
    models = [
        m.model_copy(update={"status": "retired", "deleted": True}) if m.model_id in chosen else m
        for m in entry.models
    ]
    return _with_family(registry, family, entry.model_copy(update={"models": models}))
