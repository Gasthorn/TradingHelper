"""F06 R5 : décision de promotion d'un candidat (`models.promote`, module pur).

Cartes et courbes OOS construites à la main : Sharpe contrôlés par des rendements alternés
`mu ± 1 %`, distribution des Sharpe des random traders `0,00 … 0,99`.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from market_fixtures import CALENDAR
from model_fixtures import baselines_data, card_data
from tradinghelper.backtest.metrics import compute
from tradinghelper.models.promote import Candidate, common_period, evaluate_candidate
from tradinghelper.schemas import BaselinesFile, ModelCard, OosEquityFile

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
