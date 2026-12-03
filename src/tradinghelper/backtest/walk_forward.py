"""Walk-forward (F04 R20) : ré-entraînement en début de segment, un seul run continu (P2).

Découpage : `[start, end]` est divisé en segments de test consécutifs de `test_months` mois
calendaires. Le premier commence à la première séance `>= max(start, première date des données +
train_years ans)` ; les frontières sont comptées depuis ce début (`add_months`), pour éviter la
dérive des fins de mois. Le dernier segment est tronqué à `end`. Chaque segment est entraîné sur
`[test_start - train_years ans, dernière séance < test_start]`.
"""

from __future__ import annotations

import calendar as gregorian
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tradinghelper.data.calendar import NyseCalendar


class WalkForwardError(ValueError):
    """Paramètres de walk-forward invalides ou période sans séance de test (R20)."""


@dataclass(frozen=True)
class Segment:
    """Fenêtre d'entraînement `[train_start, train_end]` et segment de test
    `[test_start, test_end]` (séances NYSE, sauf `train_start`, date calendaire)."""

    train_start: date
    train_end: date
    test_start: date
    test_end: date


def add_months(day: date, months: int) -> date:
    """`day` décalé de `months` mois calendaires ; jour ramené à la fin du mois si besoin
    (31/01 + 1 mois = 28 ou 29/02)."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    last_day = gregorian.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last_day))


def add_years(day: date, years: int) -> date:
    """`day` décalé de `years` années (29/02 ramené au 28/02 hors année bissextile)."""
    return add_months(day, 12 * years)


def split_segments(
    first_data_date: date,
    start: date,
    end: date,
    calendar: NyseCalendar,
    *,
    train_years: int,
    test_months: int,
    step_months: int,
) -> Iterator[Segment]:
    """Segments contigus couvrant les séances de `[premier test, end]` (R20).

    Lève `WalkForwardError` si `step_months != test_months`, si une fenêtre n'est pas
    strictement positive, ou si aucune séance de test n'existe avant `end`.
    """
    if step_months != test_months:
        raise WalkForwardError(
            f"step_months ({step_months}) doit être égal à test_months ({test_months})"
        )
    if train_years <= 0 or test_months <= 0:
        raise WalkForwardError("train_years et test_months doivent être strictement positifs")
    begin = max(start, add_years(first_data_date, train_years))
    sessions = calendar.sessions(begin, end)
    if not sessions:
        raise WalkForwardError(
            f"aucune séance de test entre {begin.isoformat()} et {end.isoformat()} "
            f"({train_years} ans d'entraînement après le {first_data_date.isoformat()})"
        )
    return _segments(sessions, train_years, test_months, calendar)


def _segments(
    sessions: list[date], train_years: int, test_months: int, calendar: NyseCalendar
) -> Iterator[Segment]:
    first, last = sessions[0], sessions[-1]
    k = 0
    test_start = first
    while test_start <= last:
        boundary = add_months(first, test_months * (k + 1))
        window = calendar.sessions(test_start, min(boundary - timedelta(days=1), last))
        yield Segment(
            train_start=add_years(test_start, -train_years),
            train_end=calendar.shift(test_start, -1),
            test_start=test_start,
            test_end=window[-1],
        )
        k += 1
        test_start = calendar.shift(window[-1], 1)
