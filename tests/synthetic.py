"""Générateur de fichiers de prix synthétiques pour les tests de volume (F08 — R19).

Marche aléatoire géométrique seedée : aucun réseau, résultat identique pour un même
`numpy.random.Generator` (CLAUDE.md). Les fichiers respectent le contrat §2 et les règles
bloquantes de F02 ; les prix gardent 4 décimales (pire cas pour la taille des exports).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from model_fixtures import card_data
from tradinghelper.backtest import engine
from tradinghelper.config import BacktestConfig, StrategiesConfig, StrategyEntry, UniverseConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.data.storage import dumps_prices
from tradinghelper.export.dashboard import Sources, render_files
from tradinghelper.features.builder import FEATURE_COLUMNS
from tradinghelper.schemas import (
    PRICE_COLUMNS,
    Bar,
    ModelCard,
    PortfolioFile,
    PricesFile,
    RunReport,
    SignalsFile,
)
from tradinghelper.strategies.registry import build

#: Exports sans stratégie configurée (jeux M1) : sections M3 vides, `models.json` vide.
NO_STRATEGIES = StrategiesConfig(strategies=[])
NO_BACKTEST = BacktestConfig(
    initial_capital=10000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)

LAST_UPDATED = datetime(2026, 11, 24, 22, 41, 5, tzinfo=UTC)


def synthetic_bars(
    sessions: Sequence[date], rng: np.random.Generator, *, start: float | None = None
) -> list[Bar]:
    """Une barre par séance : clôtures en marche aléatoire, OHLC cohérents après arrondi.

    `start` : premier cours (défaut : tiré entre 20 et 500 $) ; un cours proche de 0,1 $
    reproduit les cours anciens ajustés des splits (ex. NVDA en 2010).
    """
    n = len(sessions)
    if n == 0:
        return []
    if start is None:
        start = float(rng.uniform(20.0, 500.0))
    close = start * np.exp(np.cumsum(rng.normal(0.0003, 0.015, n)))
    previous = np.concatenate(([start], close[:-1]))
    open_ = previous * np.exp(rng.normal(0.0, 0.005, n))
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.008, n)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.008, n)))
    adj_factor = np.linspace(rng.uniform(0.7, 0.95), 1.0, n)
    volume = rng.integers(1_000_000, 50_000_000, n)

    o, h, lo, c = (np.round(a, 4) for a in (open_, high, low, close))
    # L'arrondi peut casser low <= min(open, close) <= max(open, close) <= high : on borne.
    h = np.maximum(h, np.maximum(o, c))
    lo = np.minimum(lo, np.minimum(o, c))
    adj = np.round(c * adj_factor, 4)

    return [
        (day, float(o[i]), float(h[i]), float(lo[i]), float(c[i]), float(adj[i]), int(volume[i]))
        for i, day in enumerate(sessions)
    ]


def synthetic_prices(
    symbol: str, sessions: Sequence[date], rng: np.random.Generator, *, start: float | None = None
) -> PricesFile:
    """Fichier de prix synthétique en mémoire (contrat §2)."""
    return PricesFile(
        schema_version=1,
        symbol=symbol,
        currency="USD",
        source="yfinance",
        columns=PRICE_COLUMNS,
        last_updated=LAST_UPDATED,
        bars=synthetic_bars(sessions, rng, start=start),
    )


def write_synthetic_prices(
    directory: Path, symbols: Sequence[str], sessions: Sequence[date], rng: np.random.Generator
) -> dict[str, Path]:
    """Écrit `{directory}/{SYMBOL}.json` (sérialisation canonique) pour chaque symbole, dans
    l'ordre donné, avec le même générateur : même seed → mêmes octets."""
    directory.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for symbol in symbols:
        prices = synthetic_prices(symbol, sessions, rng)
        path = directory / f"{symbol}.json"
        path.write_text(dumps_prices(prices), encoding="utf-8", newline="\n")
        paths[symbol] = path
    return paths


# --- Export d'exemple en mémoire (F08 T18) ------------------------------------------------------

# --- Portefeuilles et model cards (F08 T38, R19) ------------------------------------------------


def simulate_portfolio(
    entry: StrategyEntry,
    prices: Mapping[str, PricesFile],
    *,
    benchmark: str = "SPY",
    config: BacktestConfig = NO_BACKTEST,
) -> PortfolioFile:
    """Portefeuille de `entry` simulé par le moteur F04 sur toutes les séances de `prices`
    (univers = symboles hors benchmark) : fichier réaliste et valide (contrat §3)."""
    market = MarketData.from_prices(
        {symbol: file.bars for symbol, file in prices.items()},
        benchmark=benchmark,
        universe=[symbol for symbol in prices if symbol != benchmark],
    )
    days = [bar[0] for bar in prices[benchmark].bars]
    state = engine.run(build(entry), market, days[0], days[-1], config, calendar=NyseCalendar())
    return state.to_file()


def synthetic_portfolio(
    prices: Mapping[str, PricesFile],
    *,
    seed: int,
    p_trade: float,
    strategy_id: str | None = None,
    benchmark: str = "SPY",
) -> PortfolioFile:
    """Portefeuille d'un random trader (`random_s{seed}`) simulé par le moteur, seedé et
    reproductible ; `strategy_id` le renomme (sans seed) pour figurer une stratégie ML."""
    entry = StrategyEntry(
        id=f"random_s{seed}", type="random_trader", params={"seed": seed, "p_trade": p_trade}
    )
    file = simulate_portfolio(entry, prices, benchmark=benchmark)
    if strategy_id is None:
        return file
    return file.model_copy(update={"strategy_id": strategy_id, "seed": None})


#: Walk-forward synthétique : segments de test trimestriels (F06, `test_months: 3`).
CARD_SEGMENTS = 48


def synthetic_model_card(family: str, session: date, *, h6: str = "ab12cd") -> ModelCard:
    """Model card d'un walk-forward de 12 ans finissant à `session` : 48 segments de test de
    3 mois (5 ans d'entraînement chacun), 28 features, 10 classes de calibration (pire cas pour
    la taille de `models.json`)."""
    ends = [session - timedelta(days=91 * i) for i in range(CARD_SEGMENTS)][::-1]
    segments = []
    for index, test_end in enumerate(ends):
        test_start = (ends[index - 1] + timedelta(days=1)) if index else test_end - timedelta(90)
        train_end = test_start - timedelta(days=1)
        segments.append(
            {"train_start": (train_end - timedelta(days=5 * 365)).isoformat(),
             "train_end": train_end.isoformat(), "test_start": test_start.isoformat(),
             "test_end": test_end.isoformat(), "n_iter": 150 + 7 * index}
        )  # fmt: skip
    n_per_bin = 1_250
    calibration = [
        {"p_mean": round(0.305 + 0.0437 * i, 4), "observed": round(0.32 + 0.0412 * i, 4),
         "n": n_per_bin}
        for i in range(10)
    ]  # fmt: skip
    data = card_data(family, session, h6=h6, features=FEATURE_COLUMNS, sharpe=0.6123)
    data["segments"] = segments
    data["oos_period"] = [segments[0]["test_start"], session.isoformat()]
    data["metrics_oos"]["calibration"] = calibration
    data["metrics_oos"]["ml"]["n_predictions"] = n_per_bin * len(calibration)
    return ModelCard.model_validate(data)


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "export"
SAMPLE_NOW = datetime(2026, 11, 24, 22, 50, 12, tzinfo=UTC)
SAMPLE_SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"


def sample_universe() -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": "SPY",
            "tickers": [
                {"symbol": s, "name": s, "sector": "Tech", "start": "2010-01-01"}
                for s in ("AAPL", "MSFT", "NVDA")
            ],
        }
    )


def sample_export_files() -> dict[str, bytes]:
    """Tous les fichiers d'un export M1 réaliste, rendus en mémoire : 300 séances de prix
    synthétiques (NVDA vers 0,12 $), rapports de run et signaux des fixtures."""
    calendar = NyseCalendar()
    first = calendar.shift(date(2026, 11, 23), -299)
    days = calendar.sessions(first, date(2026, 11, 23))
    rng = np.random.default_rng(2026)
    prices = {
        symbol: synthetic_prices(symbol, days, rng, start=0.12 if symbol == "NVDA" else None)
        for symbol in ("AAPL", "MSFT", "NVDA", "SPY")
    }
    reports = sorted(
        (RunReport.model_validate_json(p.read_bytes()) for p in (FIXTURES / "runs").glob("*.json")),
        key=lambda report: report.session_date,
        reverse=True,
    )
    signals = sorted(
        (
            SignalsFile.model_validate_json(p.read_bytes())
            for p in (FIXTURES / "signals").glob("2*.json")
        ),
        key=lambda file: file.date,
    )
    sources = Sources(prices=prices, reports=reports, signals=signals)
    return render_files(
        sample_universe(),
        NO_STRATEGIES,
        NO_BACKTEST,
        sources,
        calendar=calendar,
        now=SAMPLE_NOW,
        git_sha=SAMPLE_SHA,
    )
