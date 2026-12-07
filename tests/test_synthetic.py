"""Tests du générateur de prix synthétiques utilisé par les tests de volume (F08 — R19)."""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from synthetic import (
    synthetic_bars,
    synthetic_model_card,
    synthetic_portfolio,
    synthetic_prices,
    write_synthetic_prices,
)
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.quality import check_rows
from tradinghelper.data.storage import dumps_prices, read_prices
from tradinghelper.schemas import ModelCard, PortfolioFile, PricesFile

CAL = NyseCalendar()
S = date(2026, 11, 24)
SESSIONS = CAL.sessions(date(2026, 1, 2), S)


def test_generated_files_are_valid_prices(tmp_path: Path) -> None:
    """Fichiers conformes au contrat §2, sans violation F02, en sérialisation canonique."""
    paths = write_synthetic_prices(
        tmp_path, ["AAPL", "BRK.B", "SPY"], SESSIONS, np.random.default_rng(1)
    )

    assert sorted(paths) == ["AAPL", "BRK.B", "SPY"]
    for symbol, path in paths.items():
        assert path == tmp_path / f"{symbol}.json"
        prices = read_prices(path)
        assert prices is not None
        assert prices.symbol == symbol
        assert path.read_text(encoding="utf-8") == dumps_prices(prices)
        rows = json.loads(path.read_text(encoding="utf-8"))["bars"]
        check = check_rows(symbol, rows, last_session=S, is_session=CAL.is_session)
        assert check.violations == []


def test_same_seed_same_bytes(tmp_path: Path) -> None:
    first = write_synthetic_prices(tmp_path / "a", ["AAPL"], SESSIONS, np.random.default_rng(42))
    second = write_synthetic_prices(tmp_path / "b", ["AAPL"], SESSIONS, np.random.default_rng(42))
    other = write_synthetic_prices(tmp_path / "c", ["AAPL"], SESSIONS, np.random.default_rng(43))

    assert first["AAPL"].read_bytes() == second["AAPL"].read_bytes()
    assert first["AAPL"].read_bytes() != other["AAPL"].read_bytes()


def test_dates_are_nyse_sessions() -> None:
    bars = synthetic_bars(SESSIONS, np.random.default_rng(3))

    assert [bar[0] for bar in bars] == SESSIONS


def test_prices_use_four_decimals() -> None:
    """Pire cas pour les tailles (R19) : la plupart des prix ont 4 décimales."""
    bars = synthetic_bars(SESSIONS, np.random.default_rng(5))

    closes = [bar[4] for bar in bars]
    four_decimals = [c for c in closes if round(c, 3) != c]
    assert len(four_decimals) > 0.8 * len(closes)


def test_empty_sessions() -> None:
    assert synthetic_bars([], np.random.default_rng(0)) == []


@pytest.mark.parametrize("n_symbols", [21])
def test_volume_generation_is_fast(tmp_path: Path, n_symbols: int) -> None:
    """21 symboles sur 15 ans (≈ 3 780 séances) en moins de 5 s."""
    sessions = CAL.sessions(date(2011, 11, 25), S)
    symbols = [f"T{i:02d}" for i in range(n_symbols)]

    started = time.perf_counter()
    paths = write_synthetic_prices(tmp_path, symbols, sessions, np.random.default_rng(7))
    elapsed = time.perf_counter() - started

    assert len(paths) == n_symbols
    assert len(sessions) > 3_700
    assert elapsed < 5.0, f"{elapsed:.1f} s"


# --- Portefeuilles et model cards synthétiques (F08 T38, R19) --------------------------------

PORTFOLIO_SESSIONS = CAL.sessions(date(2024, 1, 2), date(2024, 12, 31))


def _portfolio_prices(seed: int = 3) -> dict[str, PricesFile]:
    rng = np.random.default_rng(seed)
    return {s: synthetic_prices(s, PORTFOLIO_SESSIONS, rng) for s in ("AAA", "BBB", "SPY")}


def test_synthetic_portfolio_valid() -> None:
    """`PortfolioFile` valide simulé par le moteur F04 (random trader), seedé, reproductible ;
    `strategy_id` renomme le portefeuille (stratégie ML simulée par un random trader)."""
    prices = _portfolio_prices()

    file = synthetic_portfolio(prices, seed=5, p_trade=0.2, strategy_id="lgbm_dir5")

    assert PortfolioFile.model_validate(file.model_dump(mode="json")) == file
    assert (file.strategy_id, file.seed) == ("lgbm_dir5", None)
    assert len(file.equity_curve) == len(PORTFOLIO_SESSIONS)
    assert file.as_of == PORTFOLIO_SESSIONS[-1]
    assert len(file.trades) > 50
    assert synthetic_portfolio(prices, seed=5, p_trade=0.2, strategy_id="lgbm_dir5") == file
    assert synthetic_portfolio(prices, seed=6, p_trade=0.2) != file


def test_synthetic_portfolio_keeps_random_trader_id() -> None:
    file = synthetic_portfolio(_portfolio_prices(), seed=42, p_trade=0.1)

    assert (file.strategy_id, file.seed) == ("random_s42", 42)


def test_synthetic_model_card_valid() -> None:
    """Card réaliste d'un walk-forward de 12 ans : 48 segments trimestriels, 28 features,
    10 classes de calibration."""
    card = synthetic_model_card("lgbm_dir5", date(2026, 11, 20), h6="a1b2c3")

    assert ModelCard.model_validate(card.model_dump(mode="json")) == card
    assert card.model_id == "lgbm_dir5_20261120_a1b2c3"
    assert len(card.segments) == 48
    assert len(card.features) == 28
    assert len(card.metrics_oos.calibration) == 10
    assert card.oos_period[1] == card.session
