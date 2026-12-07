"""Fixture des sources M3 de l'export (F08 T37), commitée dans `tests/fixtures/export/m3/`.

Sources figées d'un dépôt après quelques `th paper` et `th train` / `th promote` :

- `data/portfolios/` : `buy_hold`, `sma_cross`, `random_s42` (simulés par le moteur F04 sur les
  prix synthétiques AAPL, MSFT, SPY du 2026-10-01 au 2026-11-23, seed 1, ceux des tests
  d'export), `lgbm_dir5` (simulé comme un random trader, avec un `model_switch` le 2026-10-30),
  `buy_hold_spy` sans séance (`as_of: null`) et `old_strategy`, orphelin (hors config) ;
- `data/backtests/baselines.json` : les 4 baselines et 20 random traders ;
- `data/signals/2026-11-23.json` et `latest.json` (copie) : signaux de chaque stratégie, ceux de
  `lgbm_dir5` portant le `model_id` du champion ;
- `models/registry/` : famille `lgbm_dir5` avec un modèle supprimé (2026-10-02), le champion
  (2026-10-30) et un candidat non promu (2026-11-20), et la card de chaque modèle non supprimé.

Régénération : `uv run python tests/export_m3_fixture.py` (`--check` : code 1 si périmé).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np

from model_fixtures import baselines_data, card_data
from synthetic import synthetic_prices
from tradinghelper.backtest import engine
from tradinghelper.config import BacktestConfig, StrategiesConfig, StrategyEntry, UniverseConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.data.storage import dumps_portfolio, dumps_signals
from tradinghelper.export.dashboard import Sources, read_sources, render_files
from tradinghelper.schemas import (
    BaselinesFile,
    ModelCard,
    PortfolioFile,
    PricesFile,
    Registry,
    SignalsFile,
)
from tradinghelper.strategies.registry import build

FIXTURE_DIR: Final = Path(__file__).resolve().parent / "fixtures" / "export" / "m3"
REGENERATE: Final = "régénérer avec `uv run python tests/export_m3_fixture.py`"

CALENDAR: Final = NyseCalendar()
SESSIONS: Final = CALENDAR.sessions(date(2026, 10, 1), date(2026, 11, 23))
SYMBOLS: Final = ("AAPL", "MSFT", "SPY")  # ordre de tirage des prix (seed 1)
PRICE_SEED: Final = 1
SIGNAL_DATE: Final = date(2026, 11, 23)

BACKTEST: Final = BacktestConfig(
    initial_capital=10000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)
FAMILY: Final = "lgbm_dir5"
DELETED_ID: Final = "lgbm_dir5_20261002_000001"
CHAMPION_CARD: Final = card_data(session=date(2026, 10, 30), h6="ab12cd", sharpe=0.81234567)
CANDIDATE_CARD: Final = card_data(session=date(2026, 11, 20), h6="0f0f0f", sharpe=0.42)
CHAMPION_ID: Final[str] = CHAMPION_CARD["model_id"]
CANDIDATE_ID: Final[str] = CANDIDATE_CARD["model_id"]
SWITCH_DATE: Final = date(2026, 10, 30)

#: Stratégies de `config/strategies.yaml` du scénario (ordre de la config) ; `old_strategy` n'y
#: est pas (orphelin).
STRATEGIES: Final = StrategiesConfig.model_validate(
    {
        "strategies": [
            {"id": "buy_hold", "type": "buy_hold"},
            {"id": "buy_hold_spy", "type": "buy_hold_spy", "active": False},
            {"id": "random_s42", "type": "random_trader", "params": {"seed": 42, "p_trade": 0.3}},
            {"id": "sma_cross", "type": "sma_cross"},
            {"id": "lgbm_dir5", "type": "ml_classifier", "params": {"family": FAMILY, "seed": 42}},
        ]
    }
)


def fixture_prices() -> dict[str, PricesFile]:
    """Prix synthétiques du scénario, identiques à ceux des tests d'export (seed 1)."""
    rng = np.random.default_rng(PRICE_SEED)
    return {symbol: synthetic_prices(symbol, SESSIONS, rng) for symbol in SYMBOLS}


def _market() -> MarketData:
    prices = fixture_prices()
    return MarketData.from_prices(
        {symbol: file.bars for symbol, file in prices.items()},
        benchmark="SPY",
        universe=["AAPL", "MSFT"],
    )


def _simulate(entry: StrategyEntry, market: MarketData) -> PortfolioFile:
    state = engine.run(build(entry), market, SESSIONS[0], SESSIONS[-1], BACKTEST, calendar=CALENDAR)
    return state.to_file()


def _with_switch(file: PortfolioFile) -> PortfolioFile:
    """Portefeuille ML (simulé par un random trader, renommé `lgbm_dir5`, sans seed) : événement
    `model_switch` (modèle supprimé → champion) au changement de champion du registre."""
    data = file.model_dump(mode="json")
    data["strategy_id"], data["seed"] = FAMILY, None
    switch = {"date": SWITCH_DATE.isoformat(), "type": "model_switch", "symbol": None,
              "value": None, "from_model_id": DELETED_ID, "to_model_id": CHAMPION_ID}  # fmt: skip
    data["events"] = sorted([*data["events"], switch], key=lambda event: event["date"])
    return PortfolioFile.model_validate(data)


def _empty_portfolio(strategy_id: str) -> PortfolioFile:
    return PortfolioFile.model_validate(
        {"schema_version": 1, "strategy_id": strategy_id, "inception": "2026-11-24",
         "initial_capital": 10000.0, "seed": None, "as_of": None, "cash": 10000.0,
         "positions": [], "equity_curve": [], "trades": [], "pending_orders": [], "events": []}
    )  # fmt: skip


def portfolios() -> dict[str, PortfolioFile]:
    market = _market()
    entries = {entry.id: entry for entry in STRATEGIES.strategies}
    params = {"seed": 7, "p_trade": 0.2}
    ml_like = StrategyEntry(id="random_s7", type="random_trader", params=params)
    orphan = StrategyEntry(id="old_strategy", type="buy_hold")
    return {
        "buy_hold": _simulate(entries["buy_hold"], market),
        "buy_hold_spy": _empty_portfolio("buy_hold_spy"),
        "random_s42": _simulate(entries["random_s42"], market),
        "sma_cross": _simulate(entries["sma_cross"], market),
        FAMILY: _with_switch(_simulate(ml_like, market)),
        "old_strategy": _simulate(orphan, market),
    }


def baselines() -> BaselinesFile:
    sharpes = [round(-0.5 + 0.075 * i, 4) for i in range(20)]
    data = baselines_data(sharpes)
    reference = {  # strategy_id → (type, seed, Sharpe de référence)
        "buy_hold": ("buy_hold", None, 0.91),
        "buy_hold_spy": ("buy_hold_spy", None, 0.79),
        "random_s42": ("random_trader", 42, 0.12),
        "sma_cross": ("sma_cross", None, 1.17),
    }
    template = data["baselines"][0]
    data["baselines"] = [
        {**template, "strategy_id": strategy_id, "type": kind, "seed": seed,
         "metrics": {**template["metrics"], "sharpe": sharpe}}
        for strategy_id, (kind, seed, sharpe) in reference.items()
    ]  # fmt: skip
    return BaselinesFile.model_validate(data)


def _promotion(evaluated_on: date, *, promoted: bool, percentile: float) -> dict[str, Any]:
    return {"evaluated_on": evaluated_on.isoformat(), "promoted": promoted,
            "random_percentile": percentile, "common_period": None, "sharpe_common": None,
            "champion_sharpe_common": None, "refresh": False,
            "failed": [] if promoted else ["beats_champion"]}  # fmt: skip


def registry() -> Registry:
    return Registry.model_validate(
        {
            "schema_version": 1,
            "families": {
                FAMILY: {
                    "champion": CHAMPION_ID,
                    "models": [
                        {"model_id": DELETED_ID, "session": "2026-10-02", "status": "retired",
                         "deleted": True, "promotion": _promotion(date(2026, 10, 2),
                                                                  promoted=True, percentile=0.8)},
                        {"model_id": CHAMPION_ID, "session": "2026-10-30", "status": "champion",
                         "deleted": False, "promotion": _promotion(SWITCH_DATE, promoted=True,
                                                                   percentile=0.93)},
                        {"model_id": CANDIDATE_ID, "session": "2026-11-20",
                         "status": "candidate", "deleted": False,
                         "promotion": _promotion(date(2026, 11, 20), promoted=False,
                                                 percentile=0.61)},
                    ],
                }
            },
            "history": [
                {"session": "2026-10-02", "family": FAMILY, "from_model_id": None,
                 "to_model_id": DELETED_ID},
                {"session": "2026-10-30", "family": FAMILY, "from_model_id": DELETED_ID,
                 "to_model_id": CHAMPION_ID},
            ],
        }
    )  # fmt: skip


def signals() -> SignalsFile:
    rows = [
        ("buy_hold", "AAPL", "HOLD", None, 0.5, None, None),
        ("buy_hold", "MSFT", "HOLD", None, 0.5, None, None),
        (FAMILY, "AAPL", "BUY", 0.64, 0.15, 5, CHAMPION_ID),
        (FAMILY, "MSFT", "SELL", 0.38, 0.0, 5, CHAMPION_ID),
        ("random_s42", "MSFT", "BUY", None, 0.5, None, None),
        ("sma_cross", "AAPL", "HOLD", None, 0.0, None, None),
    ]
    return SignalsFile.model_validate(
        {
            "schema_version": 1,
            "date": SIGNAL_DATE.isoformat(),
            "generated_at": "2026-11-23T22:45:00Z",
            "signals": [
                {"strategy_id": s, "symbol": sym, "action": a, "confidence": c,
                 "target_weight": w, "horizon_days": h, "model_id": m}
                for s, sym, a, c, w, h, m in rows
            ],
        }
    )  # fmt: skip


def _json(model: Any) -> str:
    return json.dumps(model.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def render_fixture() -> dict[str, str]:
    """Fichiers de la fixture (chemins relatifs à `m3/`, séparateur `/`)."""
    files: dict[str, str] = {
        f"data/portfolios/{strategy_id}.json": dumps_portfolio(file)
        for strategy_id, file in portfolios().items()
    }
    files["data/backtests/baselines.json"] = _json(baselines())
    signals_text = dumps_signals(signals())
    files[f"data/signals/{SIGNAL_DATE.isoformat()}.json"] = signals_text
    files["data/signals/latest.json"] = signals_text
    files["models/registry/registry.json"] = _json(registry())
    for card in (CHAMPION_CARD, CANDIDATE_CARD):
        files[f"models/registry/{card['model_id']}/model_card.json"] = _json(
            ModelCard.model_validate(card)
        )
    return dict(sorted(files.items()))


# --- Export du scénario M3, en mémoire ----------------------------------------------------------

FROZEN_NOW: Final = datetime(2026, 11, 23, 22, 50, tzinfo=UTC)
FROZEN_SHA: Final = "0" * 40


def fixture_universe() -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": "SPY",
            "tickers": [
                {"symbol": s, "name": s, "sector": "Tech", "start": "2026-10-01"}
                for s in ("AAPL", "MSFT")
            ],
        }
    )


def fixture_sources() -> Sources:
    """Sources du scénario lues dans la fixture commitée, prix synthétiques en mémoire."""
    sources = read_sources(
        fixture_universe(), STRATEGIES, FIXTURE_DIR / "data", FIXTURE_DIR / "models" / "registry"
    )
    return dataclasses.replace(sources, prices=fixture_prices())


def sample_m3_export_files() -> dict[str, bytes]:
    """Tous les fichiers de l'export du scénario M3, rendus en mémoire (horloge et sha figés)."""
    return render_files(
        fixture_universe(), STRATEGIES, BACKTEST, fixture_sources(),
        calendar=CALENDAR, now=FROZEN_NOW, git_sha=FROZEN_SHA,
    )  # fmt: skip


def _snapshot(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixture des sources M3 de l'export (F08 T37).")
    parser.add_argument("--check", action="store_true", help="vérifier sans écrire")
    args = parser.parse_args(argv)
    files = render_fixture()
    if args.check:
        if _snapshot(FIXTURE_DIR) != files:
            print(f"fixture M3 périmée : {REGENERATE}", file=sys.stderr)
            return 1
        return 0
    for relative, text in files.items():
        path = FIXTURE_DIR.joinpath(*relative.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    stale = set(_snapshot(FIXTURE_DIR)) - set(files)
    for relative in stale:
        FIXTURE_DIR.joinpath(*relative.split("/")).unlink()
    print(f"m3 : {len(files)} fichiers dans {FIXTURE_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
