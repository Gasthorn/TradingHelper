"""F06 R5, R8, R10 : décision de promotion, transitions de statut et rétention
(`models.promote`, module pur).

Cartes et courbes OOS construites à la main : Sharpe contrôlés par des rendements alternés
`mu ± 1 %`, distribution des Sharpe des random traders `0,00 … 0,99`.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from market_fixtures import CALENDAR
from model_fixtures import baselines_data, card_data, model_id
from tradinghelper.backtest.metrics import compute
from tradinghelper.models.promote import (
    Candidate,
    apply_promotion,
    common_period,
    evaluate_candidate,
    mark_deleted,
    select_deletions,
)
from tradinghelper.schemas import (
    BaselinesFile,
    ModelCard,
    OosEquityFile,
    PromotionCondition,
    PromotionResult,
    Registry,
)

START = date(2025, 1, 2)
CHAMPION_END = date(2026, 11, 27)
SESSION = date(2026, 12, 4)
RECIPE_A = "sha256:" + "9c" * 32
RECIPE_B = "sha256:" + "7d" * 32
BENCHMARK = {day: 400.0 for day in CALENDAR.sessions(START, SESSION)}
#: Distribution des Sharpe des random traders : 0,00 à 0,99.
BASELINES = BaselinesFile.model_validate(baselines_data([i / 100 for i in range(100)]))


def _curve(
    start: date, end: date, mu: float, *, crash_after: date | None = None, flat: bool = False
) -> list[Any]:
    """Courbe `[date, equity, cash]` de rendements alternés `mu + 1 %`, `mu - 1 %` ; chute de
    30 % par séance après `crash_after` ; constante si `flat` (Sharpe `None`)."""
    rows: list[Any] = []
    equity = 10_000.0
    for i, day in enumerate(CALENDAR.sessions(start, end)):
        if flat:
            r = 0.0
        elif i:
            r = -0.3 if crash_after and day > crash_after else mu + (0.01 if i % 2 else -0.01)
        else:
            r = 0.0
        if i:
            equity *= 1 + r
        rows.append([day.isoformat(), equity, 100.0])
    return rows


def _model(
    end: date,
    *,
    mu: float,
    recipe: str = RECIPE_A,
    sharpe: float | None = 0.9,
    excess: float | None = 0.01,
    start: date = START,
    h6: str = "ab12cd",
    crash_after: date | None = None,
    flat: bool = False,
) -> Candidate:
    """Modèle de séance `end`, période OOS `[start, end]` ; `sharpe` et `excess` sont les
    métriques de la card (période complète), indépendantes de la courbe."""
    card = card_data(session=end, h6=h6, sharpe=sharpe if sharpe is not None else 0.0)
    card["recipe_hash"] = recipe
    card["oos_period"] = [start.isoformat(), end.isoformat()]
    card["train_period"] = [(end - timedelta(days=730)).isoformat(), end.isoformat()]
    card["segments"] = [
        {"train_start": (start - timedelta(days=730)).isoformat(),
         "train_end": (start - timedelta(days=1)).isoformat(), "test_start": start.isoformat(),
         "test_end": end.isoformat(), "n_iter": 10},
    ]  # fmt: skip
    card["metrics_oos"]["financial"]["sharpe"] = sharpe
    card["metrics_oos"]["financial"]["excess_vs_buy_hold"] = excess
    curve = _curve(start, end, mu, crash_after=crash_after, flat=flat)
    return Candidate(
        card=ModelCard.model_validate(card),
        equity=OosEquityFile.model_validate(
            {"schema_version": 1, "model_id": card["model_id"], "equity_curve": curve}
        ),
    )


def _candidate(**kwargs: Any) -> Candidate:
    return _model(SESSION, **{"mu": 0.002, **kwargs})


def _champion(**kwargs: Any) -> Candidate:
    return _model(CHAMPION_END, **{"mu": 0.001, "h6": "77aa01", **kwargs})


CASES: dict[str, tuple[Candidate, Candidate | None, list[str]]] = {
    "beats": (_candidate(), _champion(), []),
    "not_beats": (_candidate(mu=0.0005), _champion(), ["beats_champion"]),
    "refresh_equal": (_candidate(mu=0.001), _champion(), []),
    "new_recipe_equal": (_candidate(mu=0.001, recipe=RECIPE_B), _champion(), ["beats_champion"]),
    "percentile_074": (_candidate(sharpe=0.735), _champion(), ["random_percentile"]),
    "percentile_075": (_candidate(sharpe=0.745), _champion(), []),
    "excess_zero": (_candidate(excess=0.0), _champion(), ["excess_vs_buy_hold"]),
    "excess_positive": (_candidate(excess=1e-6), _champion(), []),
    "no_champion": (_candidate(mu=-0.002), None, []),
    "sharpe_none_candidate": (
        _candidate(sharpe=None), _champion(), ["random_percentile"]
    ),
    "sharpe_none_champion": (_candidate(), _champion(flat=True), ["beats_champion"]),
    "common_period_too_short": (
        _candidate(start=CHAMPION_END), _champion(), ["beats_champion"]
    ),
    "all_failed": (
        _candidate(mu=0.0005, sharpe=0.1, excess=-0.02), _champion(),
        ["beats_champion", "random_percentile", "excess_vs_buy_hold"],
    ),
}  # fmt: skip


@pytest.mark.parametrize("case", list(CASES))
def test_promotion_table(case: str) -> None:
    candidate, champion, failed = CASES[case]

    result = evaluate_candidate(candidate, champion, BASELINES, BENCHMARK, rf=0.0)

    assert result.failed == failed
    assert result.promoted is (failed == [])
    assert result.evaluated_on == SESSION


def test_refresh_flag_and_percentile_recorded() -> None:
    same = evaluate_candidate(_candidate(sharpe=0.745), _champion(), BASELINES, BENCHMARK, rf=0.0)
    other = evaluate_candidate(_candidate(recipe=RECIPE_B), _champion(), BASELINES, BENCHMARK,
                               rf=0.0)  # fmt: skip
    alone = evaluate_candidate(_candidate(), None, BASELINES, BENCHMARK, rf=0.0)

    assert (same.refresh, other.refresh, alone.refresh) == (True, False, False)
    assert same.random_percentile == pytest.approx(0.75)
    assert alone.common_period is None
    assert alone.sharpe_common is None
    assert alone.champion_sharpe_common is None


def test_sharpe_none_candidate_percentile_none() -> None:
    result = evaluate_candidate(_candidate(sharpe=None), None, BASELINES, BENCHMARK, rf=0.0)

    assert result.random_percentile is None
    assert result.failed == ["random_percentile"]


def test_common_period_is_intersection() -> None:
    candidate, champion = _candidate(), _champion(start=date(2025, 3, 3))

    assert common_period(candidate.card, champion.card) == (date(2025, 3, 3), CHAMPION_END)
    assert common_period(champion.card, candidate.card) == (date(2025, 3, 3), CHAMPION_END)
    disjoint = _model(date(2024, 12, 20), mu=0.001, start=date(2024, 6, 3), h6="0000aa")
    assert common_period(candidate.card, disjoint.card) is None


def test_sharpe_recomputed_on_common_period() -> None:
    """Les Sharpe comparés sont recalculés (`metrics.compute`) sur les lignes des courbes OOS
    comprises dans la période commune : la chute du candidat après la fin du champion est
    ignorée, la Sharpe de la card (période complète) aussi."""
    candidate = _candidate(crash_after=CHAMPION_END, sharpe=0.745)
    champion = _champion()

    result = evaluate_candidate(candidate, champion, BASELINES, BENCHMARK, rf=0.0)

    def sharpe(model: Candidate) -> float | None:
        rows = [tuple(r) for r in model.equity.equity_curve if START <= r[0] <= CHAMPION_END]
        return compute(rows, (), BENCHMARK, rf=0.0).sharpe

    assert result.common_period == (START, CHAMPION_END)
    assert result.sharpe_common == sharpe(candidate)
    assert result.champion_sharpe_common == sharpe(champion)
    full = compute([tuple(r) for r in candidate.equity.equity_curve], (), BENCHMARK).sharpe
    assert full is not None
    assert result.sharpe_common is not None
    assert full < 0 < result.sharpe_common
    assert result.promoted


def test_rf_used_for_common_sharpe() -> None:
    plain = evaluate_candidate(_candidate(), _champion(), BASELINES, BENCHMARK, rf=0.0)
    with_rf = evaluate_candidate(_candidate(), _champion(), BASELINES, BENCHMARK, rf=0.05)

    assert plain.sharpe_common is not None
    assert with_rf.sharpe_common is not None
    assert with_rf.sharpe_common < plain.sharpe_common


# --- transitions de statut et rétention (T26) ----------------------------------------------------

FAMILY = "lgbm_dir5"


def _id(session: date, h6: str = "ab12cd") -> str:
    return model_id(FAMILY, session, h6)


def _registry(models: list[tuple[date, str]], *, champion: str | None = None,
              other_family: bool = False) -> Registry:  # fmt: skip
    """Registre d'une famille : `(séance, statut)` par modèle (identifiants `_id(séance)`) ; le
    champion éventuel a une entrée d'historique."""
    entries = [
        {"model_id": _id(day), "session": day.isoformat(), "status": status, "deleted": False,
         "promotion": None}
        for day, status in sorted(models)
    ]  # fmt: skip
    families: dict[str, Any] = {FAMILY: {"champion": champion, "models": entries}}
    history = []
    if champion is not None:
        day = next(d for d, _ in models if _id(d) == champion)
        history.append({"session": day.isoformat(), "family": FAMILY, "from_model_id": None,
                        "to_model_id": champion})  # fmt: skip
    if other_family:
        other = model_id("autre", date(2026, 1, 2))
        families["autre"] = {"champion": None, "models": [
            {"model_id": other, "session": "2026-01-02", "status": "candidate", "deleted": False,
             "promotion": None}]}  # fmt: skip
    return Registry.model_validate({"schema_version": 1, "families": families,
                                    "history": history})  # fmt: skip


def _result(session: date, failed: list[PromotionCondition] | None = None) -> PromotionResult:
    failed = failed or []
    return PromotionResult(
        evaluated_on=session, promoted=not failed, random_percentile=0.8,
        common_period=(date(2025, 1, 2), session - timedelta(days=7)), sharpe_common=0.9,
        champion_sharpe_common=0.8, refresh=False, failed=failed,
    )  # fmt: skip


def _status(registry: Registry, session: date) -> str:
    (entry,) = (m for m in registry.families[FAMILY].models if m.model_id == _id(session))
    return entry.status


OLD_S = date(2026, 11, 27)
NEW_S = date(2026, 12, 4)


def test_promoted_becomes_champion_old_retired_history() -> None:
    registry = _registry([(OLD_S, "champion"), (NEW_S, "candidate")], champion=_id(OLD_S),
                         other_family=True)  # fmt: skip

    updated = apply_promotion(registry, FAMILY, _id(NEW_S), _result(NEW_S))

    family = updated.families[FAMILY]
    assert family.champion == _id(NEW_S)
    assert (_status(updated, OLD_S), _status(updated, NEW_S)) == ("retired", "champion")
    assert updated.history[-1].model_dump() == {
        "session": NEW_S, "family": FAMILY, "from_model_id": _id(OLD_S), "to_model_id": _id(NEW_S)
    }  # fmt: skip
    assert len(updated.history) == 2
    assert updated.families["autre"] == registry.families["autre"]
    assert registry.families[FAMILY].champion == _id(OLD_S)  # entrée non modifiée


def test_not_promoted_stays_candidate() -> None:
    registry = _registry([(OLD_S, "champion"), (NEW_S, "candidate")], champion=_id(OLD_S))

    updated = apply_promotion(registry, FAMILY, _id(NEW_S), _result(NEW_S, ["beats_champion"]))

    assert updated.families[FAMILY].champion == _id(OLD_S)
    assert (_status(updated, OLD_S), _status(updated, NEW_S)) == ("champion", "candidate")
    assert updated.history == registry.history


@pytest.mark.parametrize("promoted", [True, False])
def test_promotion_result_recorded(promoted: bool) -> None:
    registry = _registry([(OLD_S, "champion"), (NEW_S, "candidate")], champion=_id(OLD_S))
    result = _result(NEW_S, None if promoted else ["random_percentile", "excess_vs_buy_hold"])

    updated = apply_promotion(registry, FAMILY, _id(NEW_S), result)

    entries = {m.model_id: m for m in updated.families[FAMILY].models}
    assert entries[_id(NEW_S)].promotion == result
    assert entries[_id(OLD_S)].promotion is None


@pytest.mark.parametrize("promoted", [True, False])
def test_candidate_older_than_28_days_retired(promoted: bool) -> None:
    """Tout `candidate` dont `S` est antérieure de plus de 28 jours calendaires à celle du
    candidat évalué devient `retired` (27 et 28 jours : reste ; 29 jours : retraité)."""
    days = {offset: NEW_S - timedelta(days=offset) for offset in (27, 28, 29, 40)}
    registry = _registry(
        [(OLD_S - timedelta(days=60), "champion"), *((d, "candidate") for d in days.values()),
         (NEW_S, "candidate")],
        champion=_id(OLD_S - timedelta(days=60)),
    )  # fmt: skip

    updated = apply_promotion(
        registry, FAMILY, _id(NEW_S), _result(NEW_S, None if promoted else ["beats_champion"])
    )

    assert [_status(updated, days[k]) for k in (27, 28, 29, 40)] == [
        "candidate", "candidate", "retired", "retired"
    ]  # fmt: skip
    old_champion = _status(updated, OLD_S - timedelta(days=60))
    assert old_champion == ("retired" if promoted else "champion")  # un champion n'expire pas


def test_single_champion() -> None:
    registry = _registry([(OLD_S, "champion"), (NEW_S, "candidate")], champion=_id(OLD_S))

    updated = apply_promotion(registry, FAMILY, _id(NEW_S), _result(NEW_S))

    champions = [m.model_id for m in updated.families[FAMILY].models if m.status == "champion"]
    assert champions == [_id(NEW_S)]


def test_first_champion_history_from_null() -> None:
    registry = _registry([(NEW_S, "candidate")])

    updated = apply_promotion(registry, FAMILY, _id(NEW_S), _result(NEW_S))

    assert updated.families[FAMILY].champion == _id(NEW_S)
    assert [(c.from_model_id, c.to_model_id, c.session) for c in updated.history] == [
        (None, _id(NEW_S), NEW_S)
    ]


def test_apply_promotion_idempotent() -> None:
    """Réappliquer le même résultat ne change rien (pas de second événement d'historique)."""
    registry = _registry([(OLD_S, "champion"), (NEW_S, "candidate")], champion=_id(OLD_S))
    once = apply_promotion(registry, FAMILY, _id(NEW_S), _result(NEW_S))

    assert apply_promotion(once, FAMILY, _id(NEW_S), _result(NEW_S)) == once


@pytest.mark.parametrize(
    ("family", "candidate"),
    [("inconnue", _id(NEW_S)), (FAMILY, _id(date(2026, 1, 2)))],
    ids=["famille", "modèle"],
)
def test_apply_promotion_unknown_raises(family: str, candidate: str) -> None:
    registry = _registry([(NEW_S, "candidate")])

    with pytest.raises(ValueError, match="inconnu"):
        apply_promotion(registry, family, candidate, _result(NEW_S))


def test_retention_keeps_5_latest_and_champion() -> None:
    """R10 : 7 modèles → les 5 plus récents (par `S` puis `model_id`) et le champion, même
    ancien, sont conservés ; les autres sont supprimés puis marqués `retired` et `deleted`."""
    days = [date(2026, 10, 2) + timedelta(days=7 * k) for k in range(7)]
    statuses = ["retired", "champion", "retired", "candidate", "retired", "candidate", "candidate"]
    registry = _registry(list(zip(days, statuses, strict=True)), champion=_id(days[1]))

    deletions = select_deletions(registry, FAMILY)

    assert deletions == [_id(days[0])]
    eight = [*days, days[-1] + timedelta(days=7)]
    bigger = _registry(list(zip(eight, [*statuses, "candidate"], strict=True)),
                       champion=_id(days[1]))  # fmt: skip
    assert select_deletions(bigger, FAMILY) == [_id(eight[0]), _id(eight[2])]
    assert select_deletions(bigger, FAMILY, keep=7) == [_id(eight[0])]

    marked = mark_deleted(bigger, FAMILY, select_deletions(bigger, FAMILY))

    entries = {m.model_id: m for m in marked.families[FAMILY].models}
    for day in (eight[0], eight[2]):
        assert (entries[_id(day)].status, entries[_id(day)].deleted) == ("retired", True)
    assert sum(m.deleted for m in entries.values()) == 2
    assert select_deletions(marked, FAMILY) == []  # supprimés déjà marqués : ignorés


def test_retention_unknown_family_empty() -> None:
    assert select_deletions(_registry([(NEW_S, "candidate")]), "inconnue") == []
