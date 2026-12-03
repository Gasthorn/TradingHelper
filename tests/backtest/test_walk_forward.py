"""F04 : walk-forward (R20) — T24 : arithmétique de dates et découpage en segments."""

from __future__ import annotations

from datetime import date
from itertools import pairwise

import pytest

from tradinghelper.backtest.walk_forward import (
    Segment,
    WalkForwardError,
    add_months,
    add_years,
    split_segments,
)
from tradinghelper.data.calendar import NyseCalendar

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
