"""F07 T14 et suivantes : avancée d'un portefeuille fictif (`portfolio.paper`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from paper_fixtures import CALENDAR, CONFIG, PAPER_DAYS, entry, market_until
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.market import MarketDataView
from tradinghelper.portfolio.paper import StrategyRun, advance, check_inception
from tradinghelper.strategies import StrategyConfigError, build
from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights

D = PAPER_DAYS[10]


@dataclass
class Spy:
    """Stratégie espionne : enregistre les séances où `fit` et `decide` sont appelés."""

    inner: Strategy
    decided: list[date] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.inner.id

    @property
    def seed(self) -> int | None:
        return self.inner.seed

    def fit(self, history: MarketDataView, until: date) -> None:
        self.inner.fit(history, until)

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        self.decided.append(ctx.date)
        return self.inner.decide(ctx)


def _advance(
    item: StrategyEntry,
    state: PortfolioState | None,
    day: date,
    config: BacktestConfig = CONFIG,
    strategy: Strategy | None = None,
) -> StrategyRun:
    return advance(
        item, strategy or build(item), state, market_until(day), config, calendar=CALENDAR,
        signal_date=day,
    )  # fmt: skip


def _saturday_after(day: date) -> date:
    return day + timedelta(days=(5 - day.weekday()) % 7 or 7)


# --- T14 : création et `inception` (R3) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "inception", "expected"),
    [
        ("absente", None, D),
        ("egale_d", D, D),
        ("future_seance", PAPER_DAYS[12], PAPER_DAYS[12]),
        ("passee", PAPER_DAYS[9], None),
        ("samedi", _saturday_after(D), None),
    ],
)
def test_check_inception(case: str, inception: date | None, expected: date | None) -> None:
    item = entry(inception=inception)

    if expected is None:
        with pytest.raises(StrategyConfigError, match=r"^buy_hold : inception : "):
            check_inception(item, D, CALENDAR)
    else:
        assert check_inception(item, D, CALENDAR) == expected


def test_create_with_inception_d_simulates_d() -> None:
    """Sans fichier, `inception = D` : séance `D` simulée dans l'exécution, valorisée au capital
    initial de la config, première décision à la clôture de `D`."""
    item = entry("random_trader", id="random_s42", params={"seed": 42, "p_trade": 1.0})

    run = _advance(item, None, D)

    assert run.status == "created"
    assert (run.changed, run.sessions, run.error) == (True, 1, None)
    state = run.state
    assert state is not None
    assert (state.strategy_id, state.inception, state.as_of) == ("random_s42", D, D)
    assert state.initial_capital == CONFIG.initial_capital
    assert state.seed == 42
    assert state.equity_curve == ((D, 10_000.0, 10_000.0),)
    assert state.trades == ()
    assert state.pending_orders
    assert all(order.decided_on == D for order in state.pending_orders)


def test_future_inception_pending() -> None:
    """`inception > D` : fichier créé avec `as_of: null`, moteur non appelé, aucun instantané."""
    item = entry(inception=PAPER_DAYS[12])
    spy = Spy(build(item))

    run = _advance(item, None, D, strategy=spy)

    assert run.status == "pending_inception"
    assert (run.changed, run.sessions, run.snapshot, run.error) == (True, 0, None, None)
    assert run.state == PortfolioState.initial("buy_hold", PAPER_DAYS[12], 10_000.0, None)
    assert spy.decided == []

    again = _advance(item, run.state, D, strategy=spy)  # relance avant `inception`
    assert (again.status, again.changed, again.state) == ("pending_inception", False, run.state)
    assert spy.decided == []


def test_pending_inception_starts_at_inception() -> None:
    """Portefeuille en attente : la séance `inception` atteinte, il démarre à `inception`."""
    item = entry(inception=PAPER_DAYS[12])
    pending = _advance(item, None, D).state

    run = _advance(item, pending, PAPER_DAYS[13])

    assert run.status == "advanced"
    assert run.sessions == 2
    assert run.state is not None
    assert [point[0] for point in run.state.equity_curve] == PAPER_DAYS[12:14]


def test_file_wins_over_config() -> None:
    """Fichier existant : `inception` et `initial_capital` de la config sont ignorés (et une
    `inception` devenue passée n'est plus validée)."""
    created = _advance(entry(), None, D).state
    assert created is not None
    changed = entry(inception=PAPER_DAYS[2])
    richer = CONFIG.model_copy(update={"initial_capital": 50_000.0})

    run = _advance(changed, created, PAPER_DAYS[11], richer)

    assert run.status == "advanced"
    assert run.state is not None
    assert (run.state.inception, run.state.initial_capital) == (D, 10_000.0)
    assert run.state.equity_curve[0] == created.equity_curve[0]
