"""Tests de la commande `th paper` (F07 ; T19 : chargement, construction, code 2 ; T20 : écritures ;
T21 : rapport de run et isolation).

`CliRunner` dans un dépôt temporaire (`pyproject.toml`), config temporaire (`TH_CONFIG_DIR`),
données synthétiques dans `<repo>/data`, registre vide dans `TH_MODELS_DIR`, horloge et
`git_sha` remplacés. Aucun réseau.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner, Result

from fakes import FakeClock
from model_fixtures import StoredModel, card_data, write_registry
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.backtest.state import PortfolioState, Position
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.storage import (
    dumps_portfolio,
    dumps_signals,
    latest_signals_path,
    portfolio_path,
    read_portfolio,
    read_prices,
    read_signals,
    signals_path,
)
from tradinghelper.features.builder import FEATURE_SET_VERSION
from tradinghelper.models import registry as model_registry
from tradinghelper.schemas import PaperRun, RunReport, SignalsFile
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


# --- T20 : écritures — signaux, `latest`, portefeuilles, idempotence (R1, R7, R8, R11, R12) -------

ACTIVE = [BUY_HOLD, SMA, RANDOM]
SIGNALS_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[1] / "schemas" / "signals.schema.json").read_text("utf-8")
)


def _fingerprints(th: _Cli) -> dict[str, tuple[str, int]]:
    """SHA-256 et `mtime` (ns) de chaque fichier écrit par `th paper`."""
    return {
        name: (
            hashlib.sha256((th.data / name).read_bytes()).hexdigest(),
            (th.data / name).stat().st_mtime_ns,
        )
        for name in th.written()
    }


def _signals(th: _Cli, day: date = D) -> SignalsFile:
    file = read_signals(signals_path(th.data, day))
    assert file is not None
    return file


def test_first_run_creates_portfolios_and_signals(setup_repo: Callable[..., _Cli]) -> None:
    th = setup_repo(ACTIVE)

    result = th()

    assert result.exit_code == 0, result.output
    assert th.written() == [
        "portfolios/buy_hold.json", "portfolios/random_s42.json", "portfolios/sma_cross.json",
        "runs/2026-11-24.json", "signals/2026-11-24.json", "signals/latest.json",
    ]  # fmt: skip
    for strategy_id in ("buy_hold", "random_s42", "sma_cross"):
        path = portfolio_path(th.data, strategy_id)
        state = read_portfolio(path)
        assert state is not None
        assert (state.inception, state.as_of) == (D, D)
        assert path.read_bytes().decode("utf-8") == dumps_portfolio(state.to_file())
    raw = json.loads(signals_path(th.data, D).read_bytes())
    Draft202012Validator(SIGNALS_SCHEMA).validate(raw)
    signals = _signals(th)
    assert (signals.date, signals.generated_at) == (D, NOW)
    assert [(s.strategy_id, s.symbol) for s in signals.signals] == [
        (strategy_id, symbol)
        for strategy_id in ("buy_hold", "random_s42", "sma_cross")
        for symbol in SYMBOLS
    ]
    assert signals_path(th.data, D).read_bytes().decode("utf-8") == dumps_signals(signals)


def test_latest_equals_dated_file(setup_repo: Callable[..., _Cli]) -> None:
    th = setup_repo(ACTIVE)

    assert th().exit_code == 0

    assert latest_signals_path(th.data).read_bytes() == signals_path(th.data, D).read_bytes()


def test_latest_never_regresses(setup_repo: Callable[..., _Cli]) -> None:
    """Un fichier de signaux plus récent existe : une exécution pour `D` met à jour `{D}.json`
    mais `latest.json` reste la copie du plus récent (R12)."""
    th = setup_repo([BUY_HOLD])
    assert th().exit_code == 0
    later = CAL.shift(D, 1)
    newer = _signals(th).model_copy(update={"date": later})
    signals_path(th.data, later).write_text(dumps_signals(newer), encoding="utf-8", newline="\n")
    th = setup_repo([BUY_HOLD, SMA])  # nouvelle stratégie : les signaux de D changent

    assert th().exit_code == 0

    assert {s.strategy_id for s in _signals(th).signals} == {"buy_hold", "sma_cross"}
    assert latest_signals_path(th.data).read_bytes() == signals_path(th.data, later).read_bytes()


def test_rerun_same_day_rewrites_nothing(setup_repo: Callable[..., _Cli]) -> None:
    """Relance pour le même `D`, horloge différente : aucun fichier réécrit (R7, R11, R12)."""
    th = setup_repo(ACTIVE)
    assert th().exit_code == 0
    before = _fingerprints(th)
    th.clock.now = NOW + timedelta(hours=1)

    result = th()

    assert result.exit_code == 0, result.output
    assert _fingerprints(th) == before


def test_writes_signals_before_portfolios(
    setup_repo: Callable[..., _Cli], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Arrêt à l'écriture d'un portefeuille : les signaux sont déjà écrits ; la relance refait
    la séance `D`, retrouve les mêmes signaux (non réécrits) et écrit les portefeuilles (R1)."""
    th = setup_repo(ACTIVE)
    original = cli.write_text_if_changed
    order: list[str] = []

    def failing(path: Path, text: str) -> bool:
        order.append(path.relative_to(th.data).as_posix())
        if path.parent.name == "portfolios":
            raise OSError("disque plein")
        return original(path, text)

    monkeypatch.setattr(cli, "write_text_if_changed", failing)
    crashed = th()
    assert crashed.exit_code != 0
    assert order == ["signals/2026-11-24.json", "signals/latest.json", "portfolios/buy_hold.json"]
    assert th.written() == ["signals/2026-11-24.json", "signals/latest.json"]
    signals_before = _fingerprints(th)
    monkeypatch.setattr(cli, "write_text_if_changed", original)
    th.clock.now = NOW + timedelta(minutes=5)

    result = th()

    assert result.exit_code == 0, result.output
    after = _fingerprints(th)
    assert {k: after[k] for k in signals_before} == signals_before
    assert [name for name in after if name.startswith("portfolios/")] == [
        "portfolios/buy_hold.json", "portfolios/random_s42.json", "portfolios/sma_cross.json",
    ]  # fmt: skip


def test_inactive_strategy_untouched_no_signals(setup_repo: Callable[..., _Cli]) -> None:
    th = setup_repo([BUY_HOLD, SMA])
    assert th().exit_code == 0
    th = setup_repo([BUY_HOLD, {**SMA, "active": False}])
    th.clock.now = NOW + timedelta(days=1)  # S = 25/11, mais D reste 24/11 (pas de données)
    sma = portfolio_path(th.data, "sma_cross")
    before = (sma.read_bytes(), sma.stat().st_mtime_ns)
    _write_signals_without(th, "sma_cross")

    assert th().exit_code == 0

    assert (sma.read_bytes(), sma.stat().st_mtime_ns) == before
    assert {s.strategy_id for s in _signals(th).signals} == {"buy_hold"}


def _write_signals_without(th: _Cli, strategy_id: str) -> None:
    """Retire les signaux de `strategy_id` du fichier de `D` (comme avant son activation)."""
    file = _signals(th)
    kept = [s for s in file.signals if s.strategy_id != strategy_id]
    trimmed = file.model_copy(update={"signals": kept})
    signals_path(th.data, D).write_text(dumps_signals(trimmed), encoding="utf-8", newline="\n")


def test_removed_strategy_file_untouched(setup_repo: Callable[..., _Cli]) -> None:
    """Stratégie retirée de la config : son fichier reste tel quel, ses signaux déjà publiés
    pour `D` restent (fusion par `strategy_id`, R8, R11)."""
    th = setup_repo([BUY_HOLD, RANDOM])
    assert th().exit_code == 0
    removed = portfolio_path(th.data, "random_s42")
    before = (removed.read_bytes(), removed.stat().st_mtime_ns)
    th = setup_repo([BUY_HOLD, SMA])

    assert th().exit_code == 0

    assert (removed.read_bytes(), removed.stat().st_mtime_ns) == before
    assert {s.strategy_id for s in _signals(th).signals} == {"buy_hold", "random_s42", "sma_cross"}


def test_no_signal_file_without_simulated_strategy(setup_repo: Callable[..., _Cli]) -> None:
    """Aucune stratégie avancée à `D` (inception future) : aucun fichier de signaux vide."""
    th = setup_repo([{**BUY_HOLD, "inception": date(2026, 11, 30)}])

    result = th()

    assert result.exit_code == 0, result.output
    assert th.written() == ["portfolios/buy_hold.json", "runs/2026-11-24.json"]


def test_unreadable_signals_file_exit_1_writes_nothing(setup_repo: Callable[..., _Cli]) -> None:
    """Fichier de signaux de `D` illisible : la fusion est impossible, aucun portefeuille ni
    signal écrit (la relance, une fois le fichier réparé, refera la séance `D`) ; chaque
    stratégie est en échec dans le rapport."""
    th = setup_repo([BUY_HOLD])
    path = signals_path(th.data, D)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"{not json")

    result = th()

    assert result.exit_code == 1
    assert "2026-11-24.json" in result.stderr
    assert th.written() == ["runs/2026-11-24.json", "signals/2026-11-24.json"]
    assert path.read_bytes() == b"{not json"
    (run,) = _paper_runs(th)
    assert [(s.strategy_id, s.status) for s in run.strategies] == [("buy_hold", "failed")]


# --- T21 : rapport de run, isolation et code 1 (R2, R13, R14) -----------------------------------

LATE = {"id": "buy_hold_late", "type": "buy_hold", "active": True, "inception": date(2026, 11, 30)}


def _paper_runs(th: _Cli, session: date = D) -> list[PaperRun]:
    path = th.data / "runs" / f"{session.isoformat()}.json"
    report = RunReport.model_validate_json(path.read_bytes())
    assert report.session_date == session
    return report.paper


def _results(run: PaperRun) -> dict[str, tuple[str, int, date | None, str | None]]:
    return {s.strategy_id: (s.status, s.sessions, s.as_of, s.model_id) for s in run.strategies}


def test_report_paper_section(setup_repo: Callable[..., _Cli]) -> None:
    """Section `paper` du rapport de `S` : une entrée par exécution qui écrit quelque chose,
    une ligne par stratégie suivie (R14)."""
    th = setup_repo([BUY_HOLD, LATE, LGBM])

    first = th()

    assert first.exit_code == 0, first.output
    (run,) = _paper_runs(th)
    assert (run.started_at, run.finished_at, run.duration_s) == (NOW, NOW, 0.0)
    assert (run.exit_code, run.signal_date, run.signals_written) == (0, D, True)
    assert _results(run) == {
        "buy_hold": ("created", 1, D, None),
        "buy_hold_late": ("pending_inception", 0, None, None),
        "lgbm_dir5": ("created", 1, D, None),  # aucun champion : HOLD, aucun modèle
    }
    assert all(s.error is None for s in run.strategies)
    assert "buy_hold : created, 1 séance(s), as_of 2026-11-24" in first.stdout

    th = setup_repo([BUY_HOLD, LATE, LGBM, SMA])  # nouvelle stratégie : signaux de D modifiés
    th.clock.now = NOW + timedelta(minutes=10)
    assert th().exit_code == 0

    runs = _paper_runs(th)
    assert len(runs) == 2
    assert runs[1].signals_written is True
    assert _results(runs[1]) == {
        "buy_hold": ("unchanged", 0, D, None),
        "buy_hold_late": ("pending_inception", 0, None, None),
        "lgbm_dir5": ("unchanged", 0, D, None),
        "sma_cross": ("created", 1, D, None),
    }


def test_holiday_no_report(setup_repo: Callable[..., _Cli]) -> None:
    """Jour férié (Thanksgiving) : `S` avance mais pas `D`, rien ne change, aucun rapport (R14)."""
    th = setup_repo(ACTIVE)
    assert th().exit_code == 0
    before = _fingerprints(th)
    th.clock.now = datetime(2026, 11, 26, 22, 50, tzinfo=UTC)

    result = th()

    assert result.exit_code == 0, result.output
    assert _fingerprints(th) == before
    assert not (th.data / "runs" / "2026-11-25.json").exists()
    assert not (th.data / "runs" / "2026-11-26.json").exists()


def test_market_data_error_exit_1_writes_no_data(setup_repo: Callable[..., _Cli]) -> None:
    """Données invalides : code 1, aucun portefeuille ni signal écrit, entrée `paper` avec
    `signal_date: null` et chaque stratégie suivie en échec (R2, R14)."""
    th = setup_repo([BUY_HOLD, SMA])
    _write_portfolio(th, PortfolioState.initial("buy_hold", D, 10_000.0, None))
    (th.data / "raw" / "prices" / "MSFT.json").write_text("{", encoding="utf-8")

    result = th()

    assert result.exit_code == 1
    assert "MSFT" in result.stderr
    assert th.written() == ["portfolios/buy_hold.json", "runs/2026-11-24.json"]
    (run,) = _paper_runs(th)
    assert (run.exit_code, run.signal_date, run.signals_written) == (1, None, False)
    assert [(s.strategy_id, s.status, s.as_of) for s in run.strategies] == [
        ("buy_hold", "failed", None), ("sma_cross", "failed", None),
    ]  # fmt: skip
    assert all((s.error or "").startswith("MarketDataError") for s in run.strategies)


def test_model_load_error_isolated(setup_repo: Callable[..., _Cli]) -> None:
    """Champion dont la carte ne correspond plus aux features : la stratégie ML est en échec,
    son portefeuille inchangé ; les baselines sont avancées et écrites ; code 1 (R13)."""
    th = setup_repo([BUY_HOLD, LGBM])
    ml = _write_portfolio(th, PortfolioState.initial("lgbm_dir5", D, 10_000.0, 42))
    before = (ml.read_bytes(), ml.stat().st_mtime_ns)
    stored = StoredModel(card_data(feature_set_version=FEATURE_SET_VERSION + 1), text="x\n")
    write_registry(th.models, [stored], champion=stored.card["model_id"])

    result = th()

    assert result.exit_code == 1
    assert "lgbm_dir5 : en échec : ModelLoadError" in result.stderr
    assert "feature_set_version" in result.stderr
    assert (ml.read_bytes(), ml.stat().st_mtime_ns) == before
    assert portfolio_path(th.data, "buy_hold").exists()
    assert {s.strategy_id for s in _signals(th).signals} == {"buy_hold"}
    (run,) = _paper_runs(th)
    assert run.exit_code == 1
    failed = next(s for s in run.strategies if s.strategy_id == "lgbm_dir5")
    assert (failed.status, failed.sessions, failed.as_of) == ("failed", 0, None)
    assert (failed.error or "").startswith("ModelLoadError: ")


def test_unreadable_portfolio_isolated(setup_repo: Callable[..., _Cli]) -> None:
    th = setup_repo([BUY_HOLD, SMA])
    bad = portfolio_path(th.data, "buy_hold")
    bad.parent.mkdir(parents=True)
    bad.write_text('{"schema_version": 1}', encoding="utf-8")
    before = (bad.read_bytes(), bad.stat().st_mtime_ns)

    result = th()

    assert result.exit_code == 1
    assert "buy_hold : en échec : PortfolioFileError" in result.stderr
    assert (bad.read_bytes(), bad.stat().st_mtime_ns) == before
    assert portfolio_path(th.data, "sma_cross").exists()
    (run,) = _paper_runs(th)
    assert _results(run)["buy_hold"] == ("failed", 0, None, None)
    assert _results(run)["sma_cross"] == ("created", 1, D, None)


def test_failed_strategy_reports_previous_as_of(setup_repo: Callable[..., _Cli]) -> None:
    """Stratégie en échec pendant l'avancée : `as_of` du rapport = celui du fichier, inchangé."""
    th = setup_repo([BUY_HOLD])
    _write_portfolio(th, _holding_former(th))
    (th.data / "raw" / "prices" / f"{FORMER}.json").unlink()  # symbole détenu sans données

    result = th()

    assert result.exit_code == 1
    (run,) = _paper_runs(th)
    assert _results(run)["buy_hold"] == ("failed", 0, CAL.shift(D, -1), None)
