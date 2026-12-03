"""F04 T12 : `PortfolioState` et conversion vers/depuis `PortfolioFile` (R15, R16, R13)."""

from __future__ import annotations

import dataclasses
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator

from tradinghelper.backtest.state import (
    Event,
    PendingOrder,
    PortfolioState,
    Position,
    Trade,
)
from tradinghelper.schemas import PortfolioFile

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / "schemas" / "portfolio.schema.json").read_text("utf-8"))
INCEPTION = date(2026, 1, 2)


def _sample_state() -> PortfolioState:
    day1, day2 = INCEPTION, date(2026, 1, 5)
    return PortfolioState(
        strategy_id="momentum_v1",
        inception=INCEPTION,
        initial_capital=10000.0,
        seed=42,
        as_of=day2,
        cash=7798.0,
        positions=(Position(symbol="AAPL", qty=10, avg_cost=219.85, last_close=223.34),),
        equity_curve=((day1, 10000.0, 10000.0), (day2, 10031.4, 7798.0)),
        trades=(
            Trade(
                date=day2,
                symbol="AAPL",
                side="BUY",
                qty=10,
                price=219.85,
                fees=3.5,
                reason="score=0.81",
                realized_pnl=None,
            ),
        ),
        pending_orders=(
            PendingOrder(decided_on=day2, symbol="MSFT", side="BUY", qty=3, reason="score=0.7"),
        ),
        events=(
            Event(date=day2, type="dividend", symbol="AAPL", value=2.4),
            Event(date=day2, type="model_switch", symbol=None, value=None, to_model_id="m2"),
        ),
    )


def test_initial_state() -> None:
    state = PortfolioState.initial("momentum_v1", INCEPTION, 10000.0, seed=7)

    assert state.strategy_id == "momentum_v1"
    assert state.inception == INCEPTION
    assert state.initial_capital == 10000.0
    assert state.seed == 7
    assert state.as_of is None
    assert state.cash == 10000.0
    assert state.positions == ()
    assert state.equity_curve == ()
    assert state.trades == ()
    assert state.pending_orders == ()
    assert state.events == ()
    assert PortfolioState.from_file(state.to_file()) == state


def test_sample_state_roundtrip_json() -> None:
    state = _sample_state()

    file = state.to_file()
    reread = PortfolioFile.model_validate_json(file.model_dump_json())

    assert file.schema_version == 1
    assert PortfolioState.from_file(reread) == state


def test_file_validates_json_schema() -> None:
    Draft202012Validator.check_schema(SCHEMA)
    for state in (_sample_state(), PortfolioState.initial("s", INCEPTION, 500.0, seed=None)):
        payload = json.loads(state.to_file().model_dump_json())

        assert list(Draft202012Validator(SCHEMA).iter_errors(payload)) == []


def test_positions_sorted_by_symbol() -> None:
    state = dataclasses.replace(
        _sample_state(),
        cash=0.0,
        equity_curve=((INCEPTION, 10000.0, 10000.0), (date(2026, 1, 5), 10031.4, 0.0)),
        positions=(
            Position(symbol="MSFT", qty=1, avg_cost=1.0, last_close=10000.0),
            Position(symbol="AAPL", qty=1, avg_cost=1.0, last_close=31.4),
        ),
    )

    assert [p.symbol for p in state.positions] == ["AAPL", "MSFT"]
    assert [p.symbol for p in state.to_file().positions] == ["AAPL", "MSFT"]


def test_state_immutable() -> None:
    state = _sample_state()

    with pytest.raises(dataclasses.FrozenInstanceError):
        state.cash = 0.0  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        state.positions[0].qty = 1  # type: ignore[misc]
    assert isinstance(state.positions, tuple)
    assert isinstance(state.equity_curve, tuple)


def test_to_file_rejects_inconsistent_state() -> None:
    """La conversion passe par la validation du contrat : un état incohérent est refusé."""
    state = dataclasses.replace(_sample_state(), cash=1.0)

    with pytest.raises(ValueError, match="cash"):
        state.to_file()


# --- Aller-retour exact (hypothesis) -------------------------------------------------------------

_cents = st.integers(min_value=0, max_value=10**9).map(lambda c: c / 100)
_prices = st.integers(min_value=1, max_value=10**8).map(lambda p: p / 10_000)
_symbols = st.from_regex(r"[A-Z]{1,5}", fullmatch=True)
_reasons = st.text(max_size=20)


@st.composite
def _states(draw: st.DrawFn) -> PortfolioState:
    inception = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2030, 1, 1)))
    capital = draw(_cents.filter(lambda c: c > 0))
    seed = draw(st.none() | st.integers(min_value=0, max_value=2**32 - 1))
    days_count = draw(st.integers(min_value=0, max_value=5))
    if days_count == 0:
        return PortfolioState.initial("strat", inception, capital, seed)
    offsets = draw(st.lists(st.integers(1, 5), min_size=days_count - 1, max_size=days_count - 1))
    days = [inception]
    for offset in offsets:
        days.append(days[-1] + timedelta(days=offset))
    as_of = days[-1]
    symbols = sorted(draw(st.sets(_symbols, max_size=4)))
    positions = tuple(
        Position(
            symbol=s,
            qty=draw(st.integers(1, 10_000)),
            avg_cost=draw(_prices),
            last_close=draw(_prices),
        )
        for s in symbols
    )
    cash = draw(_cents)
    equity = cash + sum(p.qty * p.last_close for p in positions)
    history = [(day, draw(_cents), draw(_cents)) for day in days[:-1]]
    curve = (*history, (as_of, equity, cash))
    sides = st.sampled_from(["BUY", "SELL"])
    trades = []
    for _ in range(draw(st.integers(0, 3))):
        side = draw(sides)
        trades.append(
            Trade(
                date=draw(st.sampled_from(days)),
                symbol=draw(_symbols),
                side=side,
                qty=draw(st.integers(1, 1000)),
                price=draw(_prices),
                fees=draw(_cents),
                reason=draw(_reasons),
                realized_pnl=None if side == "BUY" else draw(_cents) - draw(_cents),
            )
        )
    pending = tuple(
        PendingOrder(
            decided_on=as_of,
            symbol=draw(_symbols),
            side=draw(sides),
            qty=draw(st.integers(1, 1000)),
            reason=draw(_reasons),
        )
        for _ in range(draw(st.integers(0, 3)))
    )
    events = (
        Event(date=draw(st.sampled_from(days)), type="dividend", symbol="AAPL", value=0.01),
        Event(date=as_of, type="split", symbol="MSFT", value=2.0),
        Event(date=as_of, type="order_cancelled", symbol="X", value=None),
        Event(
            date=as_of,
            type="model_switch",
            symbol=None,
            value=None,
            from_model_id=draw(st.none() | st.just("m1")),
            to_model_id="m2",
        ),
    )
    return PortfolioState(
        strategy_id="strat",
        inception=inception,
        initial_capital=capital,
        seed=seed,
        as_of=as_of,
        cash=cash,
        positions=positions,
        equity_curve=curve,
        trades=tuple(trades),
        pending_orders=pending,
        events=events[: draw(st.integers(0, len(events)))],
    )


@settings(max_examples=200, deadline=None)
@given(_states())
def test_roundtrip_exact(state: PortfolioState) -> None:
    file = state.to_file()

    assert PortfolioState.from_file(file) == state
    reread = PortfolioFile.model_validate_json(file.model_dump_json())
    assert PortfolioState.from_file(reread) == state
