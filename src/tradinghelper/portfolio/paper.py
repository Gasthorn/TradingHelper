"""Avancée d'un portefeuille fictif d'une séance de signal `D` (F07 R3 à R9, R13).

Sans E/S : les états lus, la stratégie construite, les données, la config et le calendrier sont
reçus en paramètres ; `th paper` lit et écrit les fichiers. Le moteur F04 (`engine.run`) simule
les séances, en reprise incrémentale depuis `as_of` (P2 : un seul moteur).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from typing import TYPE_CHECKING

from tradinghelper.backtest import engine
from tradinghelper.backtest.state import Event, PortfolioState
from tradinghelper.portfolio.signals import DecisionSnapshot
from tradinghelper.schemas import PaperStatus
from tradinghelper.strategies import StrategyConfigError
from tradinghelper.strategies.base import SignalAnnotator

if TYPE_CHECKING:
    from tradinghelper.backtest.state import PendingOrder
    from tradinghelper.config import BacktestConfig, StrategyEntry
    from tradinghelper.data.calendar import NyseCalendar
    from tradinghelper.data.market import MarketData
    from tradinghelper.strategies.base import DecisionContext, Strategy, TargetWeights


@dataclass(frozen=True)
class StrategyRun:
    """Résultat de l'avancée d'une stratégie (R13, R14).

    `state` : nouvel état (`None` en échec) ; `changed` : à écrire (fichier créé ou séances
    simulées, R7) ; `sessions` : séances simulées dans l'exécution ; `snapshot` : décision
    capturée à `D` si `D` a été simulée (R9) ; `model_id` : modèle de la stratégie ML (`None`
    sinon) ; `error` : type et message de l'erreur en échec.
    """

    strategy_id: str
    status: PaperStatus
    state: PortfolioState | None
    changed: bool
    sessions: int
    snapshot: DecisionSnapshot | None
    model_id: str | None
    error: str | None


def check_inception(entry: StrategyEntry, signal_date: date, calendar: NyseCalendar) -> date:
    """Date de création d'un nouveau portefeuille (R3) : `entry.inception`, par défaut `D`.

    `StrategyConfigError` (code 2) si elle n'est pas une séance NYSE ou si elle est antérieure à
    `D` : un portefeuille fictif ne simule jamais une séance antérieure à sa création. Ne
    s'applique qu'à la création : un fichier existant fait foi.
    """
    inception = entry.inception or signal_date
    if not calendar.is_session(inception):
        raise StrategyConfigError(
            f"{entry.id} : inception : {inception.isoformat()} n'est pas une séance NYSE"
        )
    if inception < signal_date:
        raise StrategyConfigError(
            f"{entry.id} : inception : {inception.isoformat()} antérieure à la date de signal "
            f"{signal_date.isoformat()} (pas de backfill rétroactif)"
        )
    return inception


def first_session(state: PortfolioState, calendar: NyseCalendar) -> date:
    """Première séance que la prochaine avancée simulera : `inception` pour un portefeuille non
    démarré, sinon la séance NYSE qui suit `as_of` (date d'un `model_switch`, R6)."""
    if state.as_of is None:
        return state.inception
    return calendar.shift(state.as_of, 1)


def last_model_used(state: PortfolioState) -> str | None:
    """`to_model_id` du dernier `model_switch` du portefeuille ; `None` si aucun modèle n'a
    encore décidé (R6)."""
    for event in reversed(state.events):
        if event.type == "model_switch":
            return event.to_model_id
    return None


def held_symbols(states: Iterable[PortfolioState]) -> set[str]:
    """Symboles détenus (positions et ordres en attente) de `states` : à charger même s'ils ont
    quitté l'univers (`extra_symbols` de `load_market_data`, R1)."""
    return {
        symbol
        for state in states
        for symbol in (
            *(p.symbol for p in state.positions),
            *(o.symbol for o in state.pending_orders),
        )
    }


def advance(
    entry: StrategyEntry,
    strategy: Strategy,
    state: PortfolioState | None,
    market: MarketData,
    config: BacktestConfig,
    *,
    calendar: NyseCalendar,
    signal_date: date,
) -> StrategyRun:
    """Avance le portefeuille de `entry` jusqu'à `D = signal_date` (R3, R4).

    - sans état : création avec `PortfolioState.initial(id, inception, initial_capital, seed)`
      (`check_inception`, capital de `config`, `seed` de la stratégie) ; un fichier existant
      fait foi (son `inception` et son `initial_capital` ne changent jamais) ;
    - `inception > D` : `pending_inception`, moteur non appelé ;
    - `D < as_of` (données revenues en arrière) : `failed`, aucun état renvoyé ;
    - `SignalAnnotator` dont le `model_id` diffère du dernier modèle utilisé, au moins une
      séance à simuler : événement `model_switch` daté de `first_session`, ajouté avant l'appel
      au moteur (qui ajoute ensuite les dividendes, splits et annulations de cette séance : il
      les précède donc, R6) ; plus de champion alors qu'un modèle a déjà décidé : `failed` ;
    - sinon `engine.run(strategy, market, None, D, config, state)` : reprise à la séance qui
      suit `as_of` (ou à `inception`), jusqu'à `D` ; `as_of == D` donne `unchanged`.

    Toute erreur levée pendant `engine.run` (`EngineError`, `InvalidTargetWeights`, symbole
    détenu absent des données, erreur de la stratégie) donne `failed` avec `error` = type et
    message (R13) ; l'état reçu n'est jamais modifié (les états sont immuables).

    La décision du moteur à `D` est capturée par l'observateur `on_decision` (R9, P2) : `decide`
    n'est appelé que par le moteur ; `annotate` (`SignalAnnotator`) une seule fois, avec le
    contexte de `D`.
    """
    created = state is None
    if state is None:
        inception = check_inception(entry, signal_date, calendar)
        state = PortfolioState.initial(entry.id, inception, config.initial_capital, strategy.seed)
    annotator = strategy if isinstance(strategy, SignalAnnotator) else None
    model_id = None if annotator is None else annotator.model_id

    def result(
        status: PaperStatus,
        new: PortfolioState | None,
        sessions: int = 0,
        snapshot: DecisionSnapshot | None = None,
        error: str | None = None,
    ) -> StrategyRun:
        changed = new is not None and (created or sessions > 0)
        return StrategyRun(entry.id, status, new, changed, sessions, snapshot, model_id, error)

    if state.as_of is None and state.inception > signal_date:
        return result("pending_inception", state)
    if state.as_of is not None and signal_date < state.as_of:
        return result(
            "failed", None, error=f"données revenues en arrière : date de signal "
            f"{signal_date.isoformat()} antérieure à as_of {state.as_of.isoformat()}",
        )  # fmt: skip
    if annotator is not None and state.as_of != signal_date:
        last = last_model_used(state)
        if model_id is None and last is not None:
            return result(
                "failed", None, error=f"champion absent : le dernier modèle utilisé ({last}) "
                "n'a pas de successeur",
            )  # fmt: skip
        if model_id is not None and model_id != last:
            switch = Event(
                date=first_session(state, calendar), type="model_switch", symbol=None,
                value=None, from_model_id=last, to_model_id=model_id,
            )  # fmt: skip
            state = replace(state, events=(*state.events, switch))

    snapshots: list[DecisionSnapshot] = []

    def observe(
        ctx: DecisionContext, target: TargetWeights | None, orders: tuple[PendingOrder, ...]
    ) -> None:
        if ctx.date != signal_date:
            return
        snapshots.append(
            DecisionSnapshot(
                strategy_id=entry.id,
                date=ctx.date,
                universe=market.universe,
                tradable=market.tradable,
                positions=ctx.positions,
                weights=ctx.weights,
                target=target,
                orders=orders,
                annotations=None if annotator is None else annotator.annotate(ctx),
                model_id=model_id,
                horizon_days=None if annotator is None else annotator.horizon_days,
            )
        )

    try:
        simulated = engine.run(
            strategy, market, None, signal_date, config, state, calendar=calendar,
            on_decision=observe,
        )  # fmt: skip
    except Exception as exc:  # R13, P7 : une stratégie en échec n'arrête pas les autres
        return result("failed", None, error=f"{type(exc).__name__}: {exc}")
    sessions = len(simulated.equity_curve) - len(state.equity_curve)
    if not sessions:
        return result("unchanged", simulated)
    snapshot = snapshots[0] if snapshots else None
    return result("created" if created else "advanced", simulated, sessions, snapshot)
