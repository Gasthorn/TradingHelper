"""F04 : walk-forward (R20) — T24 : dates et segments ; T25 : ré-entraînement et run continu."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise

import pytest

from market_fixtures import BENCHMARK, flat_bars, make_market, sessions, synthetic_market
from tradinghelper.backtest import engine
from tradinghelper.backtest.walk_forward import (
    Segment,
    WalkForwardError,
    WalkForwardResult,
    add_months,
    add_years,
    first_data_date,
    first_test_session,
    run,
    split_segments,
)
from tradinghelper.config import BacktestConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import LookAheadError, MarketDataView
from tradinghelper.strategies.base import DecisionContext, TargetWeights

CALENDAR = NyseCalendar()
FIRST_DATA = date(2015, 1, 2)


def _split(start: date, end: date, *, train_years: int = 5, test_months: int = 3) -> list[Segment]:
    return list(
        split_segments(
            FIRST_DATA, start, end, CALENDAR,
            train_years=train_years, test_months=test_months, step_months=test_months,
        )
    )  # fmt: skip


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2025, 1, 31), 1, date(2025, 2, 28)),
        (date(2024, 1, 31), 1, date(2024, 2, 29)),
        (date(2024, 2, 29), 12, date(2025, 2, 28)),
        (date(2025, 3, 31), -1, date(2025, 2, 28)),
        (date(2025, 11, 15), 3, date(2026, 2, 15)),
        (date(2025, 1, 15), -13, date(2023, 12, 15)),
        (date(2025, 5, 31), 0, date(2025, 5, 31)),
    ],
)
def test_add_months_end_of_month(day: date, months: int, expected: date) -> None:
    assert add_months(day, months) == expected


def test_add_years() -> None:
    assert add_years(date(2024, 2, 29), 1) == date(2025, 2, 28)
    assert add_years(date(2024, 2, 29), -4) == date(2020, 2, 29)
    assert add_years(date(2025, 6, 2), -5) == date(2020, 6, 2)


def test_segments_contiguous_cover_period() -> None:
    # 8 ans de données, 5 ans d'entraînement : 3 ans de test en 12 trimestres.
    end = date(2022, 12, 30)

    segments = _split(FIRST_DATA, end)

    assert len(segments) == 12
    covered = [d for s in segments for d in CALENDAR.sessions(s.test_start, s.test_end)]
    assert covered == CALENDAR.sessions(segments[0].test_start, end)
    for previous, current in pairwise(segments):
        assert current.test_start == CALENDAR.shift(previous.test_end, 1)
    for segment in segments:
        assert CALENDAR.is_session(segment.test_start)
        assert CALENDAR.is_session(segment.test_end)
        assert segment.train_end == CALENDAR.shift(segment.test_start, -1)
        assert segment.train_start == add_years(segment.test_start, -5)
        assert segment.test_start <= segment.test_end


def test_segments_follow_calendar_months() -> None:
    segments = _split(FIRST_DATA, date(2020, 12, 31))

    assert [(s.test_start, s.test_end) for s in segments] == [
        (date(2020, 1, 2), date(2020, 4, 1)),
        (date(2020, 4, 2), date(2020, 7, 1)),
        (date(2020, 7, 2), date(2020, 10, 1)),
        (date(2020, 10, 2), date(2020, 12, 31)),
    ]


def test_first_segment_after_train_years() -> None:
    # `start` antérieur à « données + 5 ans » : le premier test commence à 2020-01-02.
    early = _split(date(2016, 3, 1), date(2021, 6, 30))
    # `start` postérieur (un samedi) : première séance >= start.
    late = _split(date(2020, 8, 1), date(2021, 6, 30))

    assert early[0].test_start == date(2020, 1, 2)
    assert early[0].train_start == date(2015, 1, 2)
    assert early[0].train_end == date(2019, 12, 31)
    assert late[0].test_start == date(2020, 8, 3)
    assert late[0].train_start == date(2015, 8, 3)


def test_last_segment_truncated() -> None:
    segments = _split(FIRST_DATA, date(2020, 5, 13))

    assert [(s.test_start, s.test_end) for s in segments] == [
        (date(2020, 1, 2), date(2020, 4, 1)),
        (date(2020, 4, 2), date(2020, 5, 13)),
    ]


def test_end_on_non_session_truncates_to_previous_session() -> None:
    segments = _split(FIRST_DATA, date(2020, 5, 16))  # samedi

    assert segments[-1].test_end == date(2020, 5, 15)


def test_step_ne_test_raises() -> None:
    with pytest.raises(WalkForwardError, match="step_months"):
        split_segments(
            FIRST_DATA, FIRST_DATA, date(2022, 12, 30), CALENDAR,
            train_years=5, test_months=3, step_months=1,
        )  # fmt: skip


@pytest.mark.parametrize(("train_years", "test_months"), [(0, 3), (5, 0), (-1, 3), (5, -2)])
def test_non_positive_windows_raise(train_years: int, test_months: int) -> None:
    with pytest.raises(WalkForwardError):
        _split(FIRST_DATA, date(2022, 12, 30), train_years=train_years, test_months=test_months)


def test_no_test_session_raises() -> None:
    # Données insuffisantes : premier test possible en 2020, fin en 2019.
    with pytest.raises(WalkForwardError, match="aucune séance de test"):
        _split(FIRST_DATA, date(2019, 6, 28))


# --- T25 : walk_forward.run ---------------------------------------------------------------------

WF_DAYS = sessions(date(2022, 1, 3), 650)  # environ 2 ans et 7 mois
WF_SYMBOLS = ("AAA", "BBB", "CCC")
WF_MARKET = synthetic_market(list(WF_SYMBOLS), WF_DAYS, seed=3)
WF_CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)
WF_END = WF_DAYS[-1]


@dataclass
class FittedMomentum:
    """Entraînement : moyenne des rendements sur la fenêtre ; décision : poids sur les symboles
    dont le momentum 5 séances dépasse ce seuil appris. Enregistre ce que `fit` voit."""

    id: str = "fitted_momentum"
    seed: int | None = 1
    fits: list[tuple[date, date, date]] = field(default_factory=list)
    blocked: int = 0
    threshold: dict[str, float] = field(default_factory=dict)

    def fit(self, history: MarketDataView, until: date) -> None:
        firsts, lasts = [], []
        for symbol in WF_SYMBOLS:
            dates = history.dates(symbol)
            closes = history.column(symbol, "close")
            firsts.append(dates[0].astype(object))
            lasts.append(dates[-1].astype(object))
            self.threshold[symbol] = float(closes[-1] / closes[0] - 1) / max(closes.size, 1) * 5
        self.fits.append((until, min(firsts), max(lasts)))
        assert history.since is not None
        for probe in (until + timedelta(days=1), history.since - timedelta(days=1)):
            try:
                history.bar(WF_SYMBOLS[0], probe)
            except LookAheadError:
                self.blocked += 1

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        chosen = []
        for symbol in WF_SYMBOLS:
            closes = ctx.data.column(symbol, "close")
            if closes.size > 5 and closes[-1] / closes[-6] - 1 > self.threshold[symbol]:
                chosen.append(symbol)
        return TargetWeights({s: 0.9 / len(chosen) for s in chosen}) if chosen else None


def _wf(factory: object = FittedMomentum) -> WalkForwardResult:
    return run(
        factory,  # type: ignore[arg-type]
        WF_MARKET, WF_DAYS[0], WF_END, WF_CONFIG,
        train_years=1, test_months=3, step_months=3,
    )  # fmt: skip


def _expected_segments() -> list[Segment]:
    return list(
        split_segments(
            WF_DAYS[0], WF_DAYS[0], WF_END, CALENDAR, train_years=1, test_months=3, step_months=3
        )
    )


def test_result_lists_segments() -> None:
    result = _wf()

    assert list(result.segments) == _expected_segments()
    assert len(result.segments) >= 6
    assert result.state.as_of == WF_END
    days = [row[0] for row in result.state.equity_curve]
    assert days == CALENDAR.sessions(result.segments[0].test_start, WF_END)  # courbe continue
    assert result.state.trades  # le scénario passe des ordres
    result.state.to_file()


def test_new_strategy_per_segment() -> None:
    created: list[FittedMomentum] = []

    def factory() -> FittedMomentum:
        created.append(FittedMomentum())
        return created[-1]

    result = _wf(factory)

    assert len(created) == len(result.segments)
    assert all(len(strategy.fits) == 1 for strategy in created)
    assert [s.fits[0][0] for s in created] == [seg.train_end for seg in result.segments]


def test_fit_view_bounded_both_sides() -> None:
    created: list[FittedMomentum] = []

    def factory() -> FittedMomentum:
        created.append(FittedMomentum())
        return created[-1]

    result = _wf(factory)

    for strategy, segment in zip(created, result.segments, strict=True):
        ((until, first_seen, last_seen),) = strategy.fits
        assert until == segment.train_end
        assert first_seen >= segment.train_start
        assert last_seen <= segment.train_end
        assert strategy.blocked == 2  # au-delà de `until` et avant `train_start`


def test_equals_manual_chained_runs() -> None:
    state = None
    for segment in _expected_segments():
        strategy = FittedMomentum()
        strategy.fit(WF_MARKET.view(segment.train_end, segment.train_start), segment.train_end)
        state = engine.run(
            strategy, WF_MARKET, segment.test_start if state is None else None,
            segment.test_end, WF_CONFIG, state,
        )  # fmt: skip

    assert _wf().state == state


def test_end_clipped_to_last_date() -> None:
    result = run(
        FittedMomentum, WF_MARKET, WF_DAYS[0], WF_END + timedelta(days=200), WF_CONFIG,
        train_years=1, test_months=3, step_months=3,
    )  # fmt: skip

    assert result.segments[-1].test_end == WF_END
    assert result.state == _wf().state


def test_run_step_ne_test_raises() -> None:
    with pytest.raises(WalkForwardError, match="step_months"):
        run(
            FittedMomentum, WF_MARKET, WF_DAYS[0], WF_END, WF_CONFIG,
            train_years=1, test_months=3, step_months=6,
        )  # fmt: skip


def test_eight_years_train5_test3_acceptance() -> None:
    # Critère d'acceptation R20 tel qu'écrit : 8 ans de données synthétiques, 5 ans / 3 mois.
    days = sessions(date(2015, 1, 2), 8 * 252)
    market = synthetic_market(list(WF_SYMBOLS), days, seed=8)
    created: list[FittedMomentum] = []

    def factory() -> FittedMomentum:
        created.append(FittedMomentum())
        return created[-1]

    result = run(
        factory, market, days[0], days[-1], WF_CONFIG,
        train_years=5, test_months=3, step_months=3,
    )  # fmt: skip

    segments = result.segments
    assert len(segments) >= 11  # environ 3 ans de test en trimestres
    assert segments[0].test_start == CALENDAR.sessions(add_years(days[0], 5), days[-1])[0]
    for previous, current in pairwise(segments):
        # ni trou ni chevauchement
        assert current.test_start == CALENDAR.shift(previous.test_end, 1)
    curve = [row[0] for row in result.state.equity_curve]
    assert curve == CALENDAR.sessions(segments[0].test_start, days[-1])
    for strategy, segment in zip(created, segments, strict=True):
        ((until, first_seen, last_seen),) = strategy.fits
        assert until == segment.train_end
        assert first_seen >= segment.train_start
        assert last_seen <= segment.train_end
        assert strategy.blocked == 2
    state = None
    for segment in segments:
        strategy = FittedMomentum()
        strategy.fit(market.view(segment.train_end, segment.train_start), segment.train_end)
        state = engine.run(
            strategy, market, segment.test_start if state is None else None,
            segment.test_end, WF_CONFIG, state,
        )  # fmt: skip
    assert result.state == state


# --- F05 T17 : période de référence partagée (R13) --------------------------------------------


@pytest.mark.parametrize(
    ("train_years", "first_day"), [(1, date(2015, 1, 2)), (5, date(2015, 3, 6))]
)
def test_first_test_session_is_first_segment_start(train_years: int, first_day: date) -> None:
    days = sessions(first_day, 7 * 252)
    market = synthetic_market(list(WF_SYMBOLS), days, seed=3)

    first = first_test_session(market, train_years, CALENDAR)
    result = run(
        FittedMomentum, market, days[0], days[-1], WF_CONFIG,
        train_years=train_years, test_months=3, step_months=3,
    )  # fmt: skip

    assert first == result.segments[0].test_start
    assert first == CALENDAR.sessions(add_years(days[0], train_years), days[-1])[0]
    assert first in days


def test_first_test_session_on_non_session_anniversary() -> None:
    """Anniversaire un dimanche (07/03/2021) : première séance qui suit (lundi 08/03/2021)."""
    days = sessions(date(2016, 3, 7), 6 * 252)  # lundi 07/03/2016
    market = synthetic_market(["AAA"], days, seed=1)

    assert add_years(days[0], 5).weekday() == 6  # dimanche 07/03/2021
    assert first_test_session(market, 5, CALENDAR) == date(2021, 3, 8)


@pytest.mark.parametrize("train_years", [7, 30])
def test_first_test_session_without_session_raises(train_years: int) -> None:
    days = sessions(date(2015, 1, 2), 6 * 252)
    market = synthetic_market(["AAA"], days, seed=1)

    with pytest.raises(WalkForwardError, match="aucune séance"):
        first_test_session(market, train_years, CALENDAR)


@pytest.mark.parametrize("train_years", [0, -1])
def test_first_test_session_rejects_non_positive_train_years(train_years: int) -> None:
    days = sessions(date(2015, 1, 2), 30)
    market = synthetic_market(["AAA"], days, seed=1)

    with pytest.raises(WalkForwardError, match="train_years"):
        first_test_session(market, train_years, CALENDAR)


def test_first_data_date_includes_benchmark() -> None:
    days = sessions(date(2015, 1, 2), 20)
    market = make_market(
        {"AAA": flat_bars(days[5:]), "BBB": flat_bars(days[3:]), BENCHMARK: flat_bars(days)},
        universe=["AAA", "BBB"],
    )

    assert first_data_date(market) == days[0]


def test_first_data_date_empty_market_raises() -> None:
    market = make_market({BENCHMARK: []}, universe=[])

    with pytest.raises(WalkForwardError, match="vides"):
        first_data_date(market)
    with pytest.raises(WalkForwardError, match="vides"):
        first_test_session(market, 1, CALENDAR)
