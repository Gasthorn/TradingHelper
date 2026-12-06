"""Avancée d'un portefeuille fictif d'une séance de signal `D` (F07 R3 à R9, R13).

Sans E/S : les états lus, la stratégie construite, les données, la config et le calendrier sont
reçus en paramètres ; `th paper` lit et écrit les fichiers. Le moteur F04 (`engine.run`) simule
les séances, en reprise incrémentale depuis `as_of` (P2 : un seul moteur).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from tradinghelper.backtest import engine
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.schemas import PaperStatus
from tradinghelper.strategies import StrategyConfigError
from tradinghelper.strategies.base import SignalAnnotator

if TYPE_CHECKING:
    from tradinghelper.config import BacktestConfig, StrategyEntry
    from tradinghelper.data.calendar import NyseCalendar
    from tradinghelper.data.market import MarketData
    from tradinghelper.portfolio.signals import DecisionSnapshot
    from tradinghelper.strategies.base import Strategy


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
    - sinon `engine.run(strategy, market, None, D, config, state)` : reprise à la séance qui
      suit `as_of` (ou à `inception`), jusqu'à `D`.
    """
    created = state is None
    if state is None:
        inception = check_inception(entry, signal_date, calendar)
        state = PortfolioState.initial(entry.id, inception, config.initial_capital, strategy.seed)
    model_id = strategy.model_id if isinstance(strategy, SignalAnnotator) else None
    if state.as_of is None and state.inception > signal_date:
        return StrategyRun(
            strategy_id=entry.id, status="pending_inception", state=state, changed=created,
            sessions=0, snapshot=None, model_id=model_id, error=None,
        )  # fmt: skip
    simulated = engine.run(strategy, market, None, signal_date, config, state, calendar=calendar)
    sessions = len(simulated.equity_curve) - len(state.equity_curve)
    status: PaperStatus = "unchanged"
    if sessions:
        status = "created" if created else "advanced"
    return StrategyRun(
        strategy_id=entry.id, status=status, state=simulated, changed=created or sessions > 0,
        sessions=sessions, snapshot=None, model_id=model_id, error=None,
    )  # fmt: skip
