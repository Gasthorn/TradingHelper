"""Harnais anti-look-ahead (P1, F04 R3 et R4), réutilisable par F05 et F06.

Usage (F05, F06) : appliquer `assert_no_look_ahead` à chaque stratégie de
`strategies.REGISTRY`, avec une fabrique qui renvoie une instance neuve à chaque appel :

    assert_no_look_ahead(lambda: MyStrategy(seed=0), market_data, sampled_dates)

Une stratégie construite à partir des données (cache de features ML, ADR 0004) passe par
`assert_no_look_ahead_with_data`, dont la fabrique reçoit les données complètes ou tronquées :

    assert_no_look_ahead_with_data(
        lambda data: build(entry, BuildContext.for_data(data)), market_data, sampled_dates
    )

À chaque date `t`, deux instances neuves sont entraînées (`fit`) puis interrogées (`decide`) :
l'une sur `market_data` complet (vue bornée à `t`), l'autre sur `market_data.truncated(t)`,
copie **physiquement** tronquée. Une stratégie honnête décide identiquement. Une stratégie qui
contourne la vue (par exemple par `ndarray.base`, qui donne le tableau complet derrière une
tranche) décide différemment, et le harnais lève `AssertionError`.

Le module fournit aussi des stratégies de test : `HonestStrategy`, `LeakyStrategy` (fuite par
`ndarray.base`), `SpyStrategy` (lecture interdite via `ctx`) et `FitSpyStrategy` (lecture
interdite dans `fit`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from tradinghelper.data.market import LookAheadError, MarketData, MarketDataView
from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights

#: Portefeuille présenté aux stratégies par le harnais (tout en cash).
HARNESS_CASH = 10_000.0


def _context(view: MarketDataView, day: date, positions: Mapping[str, int]) -> DecisionContext:
    return DecisionContext(
        date=day, data=view, cash=HARNESS_CASH, positions=dict(positions), weights={},
        equity=HARNESS_CASH,
    )  # fmt: skip


def assert_no_look_ahead(
    factory: Callable[[], Strategy],
    market_data: MarketData,
    dates: Sequence[date],
    *,
    positions: Mapping[str, int] | None = None,
) -> None:
    """Lève `AssertionError` si une décision à `t` diffère entre les données complètes et leur
    copie tronquée à `t` (`fit` puis `decide`, sur des instances neuves).

    `positions` (F05) : portefeuille présenté à `decide` (défaut : vide), pour exercer les
    stratégies dont la décision dépend des positions détenues. `cash` et `equity` valent
    `HARNESS_CASH` et `weights` est vide : le harnais compare des décisions, il ne valorise rien.
    Délègue à `assert_no_look_ahead_with_data` avec une fabrique qui ignore les données.
    """
    assert_no_look_ahead_with_data(lambda _data: factory(), market_data, dates, positions=positions)


def assert_no_look_ahead_with_data(
    factory_for_data: Callable[[MarketData], Strategy],
    market_data: MarketData,
    dates: Sequence[date],
    *,
    positions: Mapping[str, int] | None = None,
) -> None:
    """Variante d'`assert_no_look_ahead` pour les stratégies qui reçoivent des données à la
    construction (ADR 0004 : cache de features des stratégies ML).

    À chaque date `t`, `factory_for_data` est appelée une fois avec `market_data` et une fois
    avec `market_data.truncated(t)` : la stratégie construite sur les données tronquées n'a
    aucune ligne postérieure à `t` dans son cache, donc toute lecture au-delà de `ctx.date`
    change la décision et lève `AssertionError`.
    """
    last = market_data.last_date
    if not dates or last is None or any(day > last for day in dates):
        raise ValueError("dates à échantillonner : au moins une, toutes <= last_date des données")
    for day in dates:
        truncated = market_data.truncated(day)
        decisions: list[TargetWeights | None] = []
        for data in (market_data, truncated):
            strategy = factory_for_data(data)
            strategy.fit(data.view(day), day)
            decisions.append(strategy.decide(_context(data.view(day), day, positions or {})))
        full, cut = decisions
        if full != cut:
            raise AssertionError(
                f"look-ahead détecté à {day.isoformat()} : décision {full!r} avec les données "
                f"complètes, {cut!r} avec les données tronquées à cette date"
            )


@dataclass
class HonestStrategy:
    """Momentum sur 5 séances, calculé uniquement sur la vue : poids égaux (90 %) sur les
    symboles en hausse."""

    symbols: tuple[str, ...]
    id: str = "honest"
    seed: int | None = None
    decisions: list[TargetWeights | None] = field(default_factory=list)

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        rising = []
        for symbol in self.symbols:
            closes = ctx.data.column(symbol, "close")
            if closes.size >= 6 and closes[-1] > closes[-6]:
                rising.append(symbol)
        decision = (
            TargetWeights({s: 0.9 / len(rising) for s in rising}) if rising else TargetWeights({})
        )
        self.decisions.append(decision)
        return decision


@dataclass
class LeakyStrategy:
    """Stratégie fautive : lit la dernière clôture du tableau complet via `ndarray.base` (la vue
    n'en protège pas) et achète les symboles qui montent ensuite."""

    symbols: tuple[str, ...]
    id: str = "leaky"
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        winners = []
        for symbol in self.symbols:
            closes = ctx.data.column(symbol, "close")
            everything = closes if closes.base is None else closes.base
            if closes.size and everything[-1] > closes[-1]:
                winners.append(symbol)
        return TargetWeights({s: 0.9 / len(winners) for s in winners}) if winners else None


@dataclass
class SpyStrategy:
    """Tente de lire, via `ctx.data`, la barre qui suit `ctx.date` (par date ou par index) ;
    `allowed` ne lit que des barres `<= ctx.date` (contrôle)."""

    mode: Literal["by_date", "by_index", "allowed"]
    id: str = "spy"
    seed: int | None = None

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        symbol = ctx.data.universe[0]
        if self.mode == "by_date":
            ctx.data.bar(symbol, ctx.date + timedelta(days=1))
        elif self.mode == "by_index":
            ctx.data.bar_at(symbol, ctx.data.dates(symbol).size)
        else:
            ctx.data.bar(symbol, ctx.date)
            ctx.data.bar_at(symbol, -1)
        return None


@dataclass
class FitSpyStrategy:
    """Enregistre ce que `fit` voit : `until`, la dernière date de l'historique, et le nombre de
    lectures au-delà de `until` refusées par `LookAheadError`."""

    id: str = "fit_spy"
    seed: int | None = None
    fitted: list[date] = field(default_factory=list)
    last_dates: list[tuple[date, date | None]] = field(default_factory=list)
    blocked: int = 0

    def fit(self, history: MarketDataView, until: date) -> None:
        self.fitted.append(until)
        self.last_dates.append((until, history.last_date))
        symbol = history.universe[0]
        try:
            history.bar(symbol, until + timedelta(days=1))
        except LookAheadError:
            self.blocked += 1

    def decide(self, ctx: DecisionContext) -> TargetWeights | None:
        return None
