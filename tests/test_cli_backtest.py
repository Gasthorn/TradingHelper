"""Tests de la commande `th backtest random` (F05 R13 à R16).

`CliRunner` dans un dépôt temporaire (`pyproject.toml`), config temporaire (`TH_CONFIG_DIR`),
données synthétiques dans `<repo>/data`, horloge et `git_sha` remplacés. Aucun réseau.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner, Result

from fakes import FakeClock
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.backtest.walk_forward import first_test_session
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.storage import prices_data_hash
from tradinghelper.schemas import BaselinesFile, Metrics

from conftest import WriteConfig

CAL = NyseCalendar()
NOW = datetime(2026, 11, 24, 22, 50, 12, tzinfo=UTC)
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
SESSIONS = CAL.sessions(date(2023, 1, 3), date(2026, 11, 23))
SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "baselines.schema.json"
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
SYMBOLS = ["AAPL", "MSFT", "NVDA"]

UNIVERSE = {
    "currency": "USD",
    "benchmark": "SPY",
    "tickers": [
        {"symbol": s, "name": s, "sector": "Tech", "start": date(2023, 1, 3)} for s in SYMBOLS
    ],
}
BACKTEST = {
    "initial_capital": 10000.0,
    "commission_fixed": 1.0,
    "commission_pct": 0.0,
    "slippage_bps": 5,
    "train_years": 2,
}
STRATEGIES = {
    "strategies": [
        {"id": "buy_hold", "type": "buy_hold", "active": True},
        {"id": "buy_hold_spy", "type": "buy_hold_spy", "active": True},
        {"id": "random_s42", "type": "random_trader", "active": True, "params": {"seed": 42}},
        {"id": "sma_cross", "type": "sma_cross", "active": True},
    ]
}


@dataclass
class _Cli:
    repo: Path
    data: Path
    runner: CliRunner

    @property
    def output_file(self) -> Path:
        return self.data / "backtests" / "baselines.json"

    def __call__(self, *args: str) -> Result:
        return self.runner.invoke(cli.app, ["backtest", "random", *args])


@pytest.fixture
def th(tmp_path: Path, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch) -> _Cli:
    """Dépôt temporaire : AAPL, MSFT, NVDA et SPY de janvier 2023 au 23/11/2026."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    data = repo / "data"
    write_synthetic_prices(data / "raw" / "prices", [*SYMBOLS, "SPY"], SESSIONS,
                           np.random.default_rng(5))  # fmt: skip
    monkeypatch.chdir(repo)
    config_dir = write_config(universe=UNIVERSE, backtest=BACKTEST, strategies=STRATEGIES)
    monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    monkeypatch.setattr(cli, "_now", FakeClock(NOW))
    monkeypatch.setattr(cli, "_git_sha", lambda: SHA)
    return _Cli(repo, data, CliRunner())


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_help_lists_random(th: _Cli) -> None:
    group = th.runner.invoke(cli.app, ["backtest", "--help"])
    command = th.runner.invoke(cli.app, ["backtest", "random", "--help"])

    assert group.exit_code == 0
    assert "random" in ANSI_ESCAPE.sub("", group.stdout)
    text = ANSI_ESCAPE.sub("", command.stdout)
    assert command.exit_code == 0
    for option in ("--n", "--p-trade", "--start", "--end"):
        assert option in text
    assert "baselines.json" in text


def test_random_writes_baselines_file(th: _Cli) -> None:
    result = th("--n", "5")

    assert result.exit_code == 0, result.output
    raw = _json(th.output_file)
    Draft202012Validator(_json(SCHEMA)).validate(raw)
    file = BaselinesFile.model_validate(raw)
    assert file.generated_at == NOW.replace(microsecond=0)
    assert file.git_sha == SHA
    assert file.data_hash == prices_data_hash(th.data, [*SYMBOLS, "SPY"])
    market_start = first_test_session_of(th)
    assert file.period == (market_start, SESSIONS[-1])  # période de référence (train_years = 2)
    assert file.config.train_years == 2
    assert [b.strategy_id for b in file.baselines] == [
        "buy_hold", "buy_hold_spy", "random_s42", "sma_cross",
    ]  # fmt: skip
    assert file.random.seeds == [0, 1, 2, 3, 4]
    assert file.random.p_trade == 0.1
    assert all(len(v) == 5 for v in file.random.metrics.values())
    assert set(file.random.metrics) == set(Metrics.model_fields)
    for name, values in file.random.metrics.items():  # percentiles = numpy.percentile (R14)
        known = [v for v in values if v is not None]
        summary = file.random.percentiles[name]
        expected = (
            [float(x) for x in np.percentile(known, [5, 25, 50, 75, 95], method="linear")]
            if known
            else [None] * 5
        )
        assert [summary.p5, summary.p25, summary.p50, summary.p75, summary.p95] == expected
    out = result.stdout
    assert "baselines.json" in out
    assert "buy_hold" in out
    assert "5 seeds" in out
    assert market_start.isoformat() in out


def first_test_session_of(th: _Cli) -> date:
    from tradinghelper.data.market import MarketData
    from tradinghelper.data.storage import read_prices

    prices = {}
    for symbol in [*SYMBOLS, "SPY"]:
        file = read_prices(th.data / "raw" / "prices" / f"{symbol}.json")
        assert file is not None
        prices[symbol] = file.bars
    market = MarketData.from_prices(prices, benchmark="SPY", universe=SYMBOLS, missing=[])
    return first_test_session(market, 2, CAL)


def test_options_n_p_trade_start_end(th: _Cli) -> None:
    result = th("--n", "2", "--p-trade", "0.25", "--start", "2025-06-01", "--end", "2026-03-31")

    assert result.exit_code == 0, result.output
    file = BaselinesFile.model_validate(_json(th.output_file))
    # 01/06/2025 est un dimanche : première séance le 02/06 ; 31/03/2026 est une séance.
    assert file.period == (date(2025, 6, 2), date(2026, 3, 31))
    assert file.random.seeds == [0, 1]
    assert file.random.p_trade == 0.25


def test_start_only_runs_to_last_date(th: _Cli) -> None:
    result = th("--n", "1", "--start", "2026-01-02")

    assert result.exit_code == 0, result.output
    file = BaselinesFile.model_validate(_json(th.output_file))
    assert file.period == (date(2026, 1, 2), SESSIONS[-1])


def test_two_runs_identical_bytes(th: _Cli) -> None:
    first = th("--n", "2")
    content = th.output_file.read_bytes()
    second = th("--n", "2")

    assert first.exit_code == second.exit_code == 0
    assert th.output_file.read_bytes() == content
    assert content.endswith(b"\n")


def test_data_dir_env_respected(th: _Cli, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = tmp_path / "other"
    write_synthetic_prices(other / "raw" / "prices", [*SYMBOLS, "SPY"], SESSIONS,
                           np.random.default_rng(5))  # fmt: skip
    monkeypatch.setenv("TH_DATA_DIR", str(other))

    result = th("--n", "1")

    assert result.exit_code == 0, result.output
    assert (other / "backtests" / "baselines.json").is_file()
    assert not th.output_file.exists()


# --- Erreurs et absence d'effets de bord (T22 : R15, R2) ---------------------------------------

PREVIOUS = b'{"previous": true}\n'


def _seed_previous(th: _Cli) -> None:
    th.output_file.parent.mkdir(parents=True, exist_ok=True)
    th.output_file.write_bytes(PREVIOUS)


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.relative_to(root).parts[0] != "backtests"
    }


def test_corrupted_price_file_exits_1_file_unchanged(th: _Cli) -> None:
    _seed_previous(th)
    (th.data / "raw" / "prices" / "MSFT.json").write_text("{ pas du json", encoding="utf-8")

    result = th("--n", "1")

    assert result.exit_code == 1
    assert "MSFT" in result.stderr
    assert "unreadable" in result.stderr
    assert th.output_file.read_bytes() == PREVIOUS


def test_failing_run_exits_1_no_partial_file(th: _Cli, monkeypatch: pytest.MonkeyPatch) -> None:
    from tradinghelper.backtest import reference

    _seed_previous(th)
    real_run = reference.engine.run

    def failing(strategy, *args, **kwargs):  # type: ignore[no-untyped-def]
        if strategy.id == "random_s1":
            raise RuntimeError("panne simulée")
        return real_run(strategy, *args, **kwargs)

    monkeypatch.setattr(reference.engine, "run", failing)

    result = th("--n", "3")

    assert result.exit_code == 1
    assert "panne simulée" in result.stderr
    assert th.output_file.read_bytes() == PREVIOUS
    assert sorted(p.name for p in th.output_file.parent.iterdir()) == ["baselines.json"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--n", "0"], "--n"),
        (["--p-trade", "0"], "--p-trade"),
        (["--p-trade", "1.5"], "--p-trade"),
        (["--start", "2026-03-31", "--end", "2025-06-01"], "start"),
        (["--start", "2025-13-01"], "--start"),
        (["--start", "2026-12-01", "--end", "2026-12-20"], "aucune séance"),
    ],
    ids=["n_0", "p_trade_0", "p_trade_gt_1", "start_after_end", "bad_date", "no_session"],
)
def test_invalid_args_exit_2(th: _Cli, args: list[str], message: str) -> None:
    _seed_previous(th)

    result = th(*args)

    assert result.exit_code == 2, result.output
    assert message in result.stderr
    assert th.output_file.read_bytes() == PREVIOUS


def test_default_period_without_session_exits_2(
    th: _Cli, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = write_config(
        universe=UNIVERSE, backtest={**BACKTEST, "train_years": 10}, strategies=STRATEGIES
    )
    monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))

    result = th("--n", "1")

    assert result.exit_code == 2
    assert "aucune séance" in result.stderr
    assert not th.output_file.exists()


def test_invalid_strategy_config_exits_2(
    th: _Cli, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_previous(th)
    bad = {"strategies": [{"id": "random_s7", "type": "random_trader", "params": {"seed": 42}}]}
    monkeypatch.setenv(
        "TH_CONFIG_DIR", str(write_config(universe=UNIVERSE, backtest=BACKTEST, strategies=bad))
    )

    result = th("--n", "1")

    assert result.exit_code == 2
    assert "random_s7" in result.stderr
    assert th.output_file.read_bytes() == PREVIOUS


def test_writes_nothing_else(th: _Cli) -> None:
    before = _snapshot(th.data)

    result = th("--n", "2")

    assert result.exit_code == 0, result.output
    assert _snapshot(th.data) == before
    assert [p.relative_to(th.data).as_posix() for p in (th.data / "backtests").rglob("*")] == [
        "backtests/baselines.json"
    ]
    for forbidden in ("portfolios", "signals", "runs"):
        assert not (th.data / forbidden).exists()
