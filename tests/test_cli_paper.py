"""Tests de la commande `th paper` (F07 R1 à R3, R8 ; T19 : chargement, construction, code 2).

`CliRunner` dans un dépôt temporaire (`pyproject.toml`), config temporaire (`TH_CONFIG_DIR`),
données synthétiques dans `<repo>/data`, registre vide dans `TH_MODELS_DIR`, horloge et
`git_sha` remplacés. Aucun réseau.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from typer.testing import CliRunner, Result

from fakes import FakeClock
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.backtest.state import PortfolioState, Position
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.storage import dumps_portfolio, portfolio_path, read_prices
from tradinghelper.models import registry as model_registry
from tradinghelper.strategies.registry import BuildContext

from conftest import WriteConfig

CAL = NyseCalendar()
#: Mardi 24/11/2026 après la clôture : `S = D = 2026-11-24`.
NOW = datetime(2026, 11, 24, 22, 50, 12, tzinfo=UTC)
D = date(2026, 11, 24)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
SESSIONS = CAL.sessions(date(2025, 6, 2), D)
SYMBOLS = ["AAPL", "MSFT", "NVDA"]
#: Symbole retiré de l'univers mais dont un fichier de prix existe encore.
FORMER = "OLD"

UNIVERSE = {
    "currency": "USD",
    "benchmark": "SPY",
    "tickers": [
        {"symbol": s, "name": s, "sector": "Tech", "start": date(2025, 6, 2)} for s in SYMBOLS
    ],
}
BACKTEST = {
    "initial_capital": 10000.0,
    "commission_fixed": 1.0,
    "commission_pct": 0.0,
    "slippage_bps": 5,
}
BUY_HOLD = {"id": "buy_hold", "type": "buy_hold", "active": True}
SMA = {"id": "sma_cross", "type": "sma_cross", "active": True}
RANDOM = {"id": "random_s42", "type": "random_trader", "active": True,
          "params": {"seed": 42, "p_trade": 0.5}}  # fmt: skip
LGBM = {
    "id": "lgbm_dir5", "type": "ml_classifier", "active": True,
    "params": {"family": "lgbm_dir5", "seed": 42},
}  # fmt: skip


@dataclass
class _Cli:
    repo: Path
    data: Path
    models: Path
    runner: CliRunner
    clock: FakeClock

    def __call__(self, *args: str) -> Result:
        return self.runner.invoke(cli.app, ["paper", *args])

    def written(self) -> list[str]:
        """Fichiers écrits par `th paper` (portefeuilles, signaux, rapports), relatifs à data/."""
        return sorted(
            p.relative_to(self.data).as_posix()
            for folder in ("portfolios", "signals", "runs")
            for p in (self.data / folder).rglob("*")
            if p.is_file()
        )


@pytest.fixture
def setup_repo(tmp_path: Path, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Dépôt temporaire : AAPL, MSFT, NVDA, SPY et OLD du 02/06/2025 au 24/11/2026 ;
    `configure(strategies)` écrit la config."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    data = repo / "data"
    write_synthetic_prices(data / "raw" / "prices", [*SYMBOLS, "SPY", FORMER], SESSIONS,
                           np.random.default_rng(5))  # fmt: skip
    models = tmp_path / "registry"
    monkeypatch.chdir(repo)
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(models))
    clock = FakeClock(NOW)
    monkeypatch.setattr(cli, "_now", clock)
    monkeypatch.setattr(cli, "_git_sha", lambda: SHA)

    def configure(strategies: list[dict[str, Any]]) -> _Cli:
        config_dir = write_config(
            universe=UNIVERSE, backtest=BACKTEST, strategies={"strategies": strategies}
        )
        monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))
        return _Cli(repo, data, models, CliRunner(), clock)

    return configure


@pytest.fixture
def advanced(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Espion de `paper.advance` appelé par la commande : ids des stratégies avancées."""
    calls: list[str] = []
    original = cli.advance

    def spy(entry: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(entry.id)
        return original(entry, *args, **kwargs)

    monkeypatch.setattr(cli, "advance", spy)
    return calls


def test_paper_help(setup_repo: Callable[..., _Cli]) -> None:
    th = setup_repo([BUY_HOLD])

    result = th("--help")

    assert result.exit_code == 0
    assert "portefeuille" in result.output


@pytest.mark.parametrize(
    "bad",
    [
        {**SMA, "params": {"fast": 5}},  # sma_cross n'a aucun paramètre
        {**LGBM, "params": {"family": "lgbm_dir5"}},  # seed manquant
    ],
    ids=["baseline", "ml"],
)
def test_config_error_exit_2_writes_nothing(
    setup_repo: Callable[..., _Cli], advanced: list[str], bad: dict[str, Any]
) -> None:
    th = setup_repo([BUY_HOLD, bad])

    result = th()

    assert result.exit_code == 2, result.output
    assert bad["id"] in result.stderr
    assert advanced == []  # aucune stratégie avancée avant la validation de toutes
    assert th.written() == []


@pytest.mark.parametrize(
    "inception", [date(2026, 11, 23), date(2026, 11, 28)], ids=["passee", "samedi"]
)
def test_past_or_non_session_inception_exit_2(
    setup_repo: Callable[..., _Cli], advanced: list[str], inception: date
) -> None:
    th = setup_repo([BUY_HOLD, {**SMA, "inception": inception}])

    result = th()

    assert result.exit_code == 2, result.output
    assert "sma_cross : inception" in result.stderr
    assert advanced == []
    assert th.written() == []  # rapport de run compris


def test_existing_file_skips_inception_check(
    setup_repo: Callable[..., _Cli], advanced: list[str]
) -> None:
    """Un portefeuille existant fait foi : une `inception` devenue passée n'est plus validée."""
    th = setup_repo([{**BUY_HOLD, "inception": date(2026, 11, 2)}])
    _write_portfolio(th, PortfolioState.initial("buy_hold", D, 10_000.0, None))

    result = th()

    assert result.exit_code == 0, result.output
    assert advanced == ["buy_hold"]


def _write_portfolio(th: _Cli, state: PortfolioState) -> Path:
    path = portfolio_path(th.data, state.strategy_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps_portfolio(state.to_file()), encoding="utf-8", newline="\n")
    return path


def _holding_former(th: _Cli) -> PortfolioState:
    """Portefeuille `buy_hold` à jour au 23/11, qui détient OLD (retiré de l'univers)."""
    as_of = CAL.shift(D, -1)
    prices = read_prices(th.data / "raw" / "prices" / f"{FORMER}.json")
    assert prices is not None
    close = next(bar[4] for bar in prices.bars if bar[0] == as_of)
    cash = 10_000.0 - 3 * close
    return PortfolioState(
        strategy_id="buy_hold", inception=as_of, initial_capital=10_000.0, seed=None,
        as_of=as_of, cash=cash, positions=(Position(FORMER, 3, close, close),),
        equity_curve=((as_of, cash + 3 * close, cash),), trades=(), pending_orders=(),
        events=(),
    )  # fmt: skip


def test_held_symbol_outside_universe_is_loaded(
    setup_repo: Callable[..., _Cli], advanced: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Les symboles détenus hors univers sont chargés (`extra_symbols`), sans univers ni
    benchmark en double."""
    th = setup_repo([BUY_HOLD, SMA])
    _write_portfolio(th, _holding_former(th))
    seen: list[tuple[str, ...]] = []
    original = cli.load_market_data

    def spy(*args: Any, extra_symbols: tuple[str, ...] = (), **kwargs: Any) -> Any:
        seen.append(tuple(extra_symbols))
        return original(*args, extra_symbols=extra_symbols, **kwargs)

    monkeypatch.setattr(cli, "load_market_data", spy)

    result = th()

    assert result.exit_code == 0, result.output
    assert seen == [(FORMER,)]
    assert advanced == ["buy_hold", "sma_cross"]


def test_only_active_entries_processed(
    setup_repo: Callable[..., _Cli], advanced: list[str]
) -> None:
    """Entrées inactives ignorées, y compris leur `inception` invalide (R8) ; ordre par `id`."""
    th = setup_repo([
        SMA, {**RANDOM, "active": False, "inception": date(2026, 11, 2)}, BUY_HOLD,
    ])  # fmt: skip

    result = th()

    assert result.exit_code == 0, result.output
    assert advanced == ["buy_hold", "sma_cross"]


@pytest.mark.parametrize("with_ml", [False, True], ids=["baselines", "ml"])
def test_cache_built_only_with_ml(
    setup_repo: Callable[..., _Cli],
    advanced: list[str],
    monkeypatch: pytest.MonkeyPatch,
    with_ml: bool,
) -> None:
    """Le cache de features (coûteux) n'est construit que si une entrée ML est active, et une
    seule fois (ADR 0004)."""
    th = setup_repo([BUY_HOLD, LGBM if with_ml else {**LGBM, "active": False}])
    calls: list[Path | None] = []
    original = BuildContext.for_data

    def spy(market: Any, models_root: Path | None = None) -> BuildContext:
        calls.append(models_root)
        return original(market, models_root)

    monkeypatch.setattr(BuildContext, "for_data", staticmethod(spy))

    result = th()

    assert result.exit_code == 0, result.output
    assert calls == ([th.models] if with_ml else [])
    assert advanced == (["buy_hold", "lgbm_dir5"] if with_ml else ["buy_hold"])
