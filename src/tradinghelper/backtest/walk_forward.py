"""Walk-forward (F04 R20) : ré-entraînement en début de segment, un seul run continu (P2).

Découpage : `[start, end]` est divisé en segments de test consécutifs de `test_months` mois
calendaires. Le premier commence à la première séance `>= max(start, première date des données +
train_years ans)` ; les frontières sont comptées depuis ce début (`add_months`), pour éviter la
dérive des fins de mois. Le dernier segment est tronqué à `end`. Chaque segment est entraîné sur
`[test_start - train_years ans, dernière séance < test_start]`.

`run` instancie une stratégie neuve par segment (`strategy_factory()`), l'entraîne sur une vue
bornée des deux côtés (R3), puis simule le segment avec `engine.run` en reprenant l'état du
segment précédent (R13) : le résultat est une seule courbe out-of-sample continue.
"""

from __future__ import annotations

import calendar as gregorian
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from tradinghelper.backtest import engine
from tradinghelper.data.calendar import NyseCalendar

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tradinghelper.backtest.state import PortfolioState
    from tradinghelper.config import BacktestConfig
    from tradinghelper.data.market import MarketData
    from tradinghelper.strategies.base import Strategy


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


def _test_begin(first_data_date: date, train_years: int) -> date:
    """Date à partir de laquelle un test est possible : `train_years` ans après les données."""
    return add_years(first_data_date, train_years)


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
    begin = max(start, _test_begin(first_data_date, train_years))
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


@dataclass(frozen=True)
class WalkForwardResult:
    """État final (courbe out-of-sample continue) et segments simulés."""

    state: PortfolioState
    segments: tuple[Segment, ...]


def first_data_date(market_data: MarketData) -> date:
    """Première date présente dans les données, tous symboles confondus (benchmark compris)."""
    firsts = [market_data.dates(s)[0] for s in market_data.symbols if market_data.dates(s).size]
    if not firsts:
        raise WalkForwardError("données de marché vides")
    first: date = min(firsts).astype(object)
    return first


def first_test_session(market_data: MarketData, train_years: int, calendar: NyseCalendar) -> date:
    """Première séance de test du walk-forward lancé depuis le début des données : première
    séance `>= first_data_date + train_years ans` et `<= last_date` (F04 R20, F05 R13).

    Lève `WalkForwardError` si `train_years <= 0`, si les données sont vides ou s'il n'existe
    aucune séance dans cet intervalle.
    """
    if train_years <= 0:
        raise WalkForwardError("train_years doit être strictement positif")
    first = first_data_date(market_data)
    last = market_data.last_date
    assert last is not None  # données non vides (sinon first_data_date a levé)
    begin = _test_begin(first, train_years)
    found = calendar.sessions(begin, last) if begin <= last else []
    if not found:
        raise WalkForwardError(
            f"aucune séance de test entre {begin.isoformat()} et {last.isoformat()} "
            f"({train_years} ans d'entraînement après le {first.isoformat()})"
        )
    return found[0]


def run(
    strategy_factory: Callable[[], Strategy],
    market_data: MarketData,
    start: date,
    end: date,
    config: BacktestConfig,
    train_years: int,
    test_months: int,
    step_months: int,
    *,
    calendar: NyseCalendar | None = None,
) -> WalkForwardResult:
    """Walk-forward de `[start, end]` (`end` borné par `market_data.last_date`), R20."""
    calendar = calendar or NyseCalendar()
    last = market_data.last_date
    if last is None:
        raise WalkForwardError("données de marché vides")
    segments = tuple(
        split_segments(
            first_data_date(market_data),
            start,
            min(end, last),
            calendar,
            train_years=train_years,
            test_months=test_months,
            step_months=step_months,
        )
    )
    state: PortfolioState | None = None
    for segment in segments:
        strategy = strategy_factory()
        strategy.fit(market_data.view(segment.train_end, segment.train_start), segment.train_end)
        state = engine.run(
            strategy,
            market_data,
            segment.test_start if state is None else None,
            segment.test_end,
            config,
            state,
            calendar=calendar,
        )
    assert state is not None  # au moins un segment (sinon WalkForwardError)
    return WalkForwardResult(state=state, segments=segments)
