"""F06 critères 1 et 2 : le pipeline sait apprendre et ne s'illusionne pas (R1, R3, R4, R5).

1. Avec un label déterministe tiré d'une feature passée de la même ligne (`y = 1[ret_5 > 0]`),
   injecté par le point d'injection des labels de `models.train`, l'AUC OOS dépasse 0,95.
2. Sur une marche aléatoire seedée figée (5 tickers + benchmark sur 12 ans, seed 7), l'AUC OOS de
   `lgbm_dir5` reste dans [0,45 ; 0,55] sur au moins 10 000 prédictions, et la chaîne
   `th train` → `th backtest random --n 20` → `th promote` ne promeut pas le candidat.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from typer.testing import CliRunner

from market_fixtures import CALENDAR, sessions, synthetic_market
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.market import PriceHistory
from tradinghelper.features.builder import FEATURE_COLUMNS, build_arrays
from tradinghelper.features.labels import DirectionArrays
from tradinghelper.models import registry as model_registry
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.models.registry import read_model, read_registry
from tradinghelper.models.train import evaluate_walk_forward

from conftest import WriteConfig

FAST = {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 60, "num_threads": 1}
RET_5 = FEATURE_COLUMNS.index("ret_5")


def _ret5_labels(history: PriceHistory, until: date, cache: FeatureCache) -> DirectionArrays:
    """`y = 1[ret_5 > 0]` de la même ligne : connu à `t` (aucune purge nécessaire,
    `horizon_end = t`) ; seules les lignes du cache `<= until` sont lues (P1)."""
    window = cache.rows_between(None, until)
    dates = cache.dates[window]
    values = (cache.matrix[window][:, RET_5] > 0).astype(np.float64)
    return DirectionArrays(dates, cache.symbols[window], values, dates.copy())


def test_pipeline_learns_deterministic_label() -> None:
    symbols = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    market = synthetic_market(symbols, sessions(date(2016, 1, 4), 6 * 252), seed=21)
    last = market.last_date
    assert last is not None
    cache = FeatureCache.from_arrays(build_arrays(market, last), last)
    config = BacktestConfig(initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0,
                            slippage_bps=5.0, train_years=3)  # fmt: skip
    entry = StrategyEntry(
        id="lgbm_dir5", type="ml_classifier",
        params={"family": "lgbm_dir5", "seed": 1, "test_months": 6, "val_months": 3,
                "hyperparams": FAST},
    )  # fmt: skip

    evaluation = evaluate_walk_forward(
        entry, market, cache, config, calendar=CALENDAR, label_fn=_ret5_labels
    )

    ml = evaluation.metrics.ml
    assert ml.n_predictions > 3000
    assert ml.auc is not None
    assert ml.auc > 0.95, ml


# --- marche aléatoire figée, chaîne complète des commandes -------------------------------------

RW_SYMBOLS = ["AAPL", "MSFT", "NVDA", "JPM", "XOM"]
RW_SESSIONS = sessions(date(2013, 1, 2), 12 * 252)
RW_SEED = 7


@pytest.fixture
def random_walk_repo(
    tmp_path: Path, write_config: WriteConfig, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Dépôt temporaire : marche aléatoire seedée figée (5 tickers + SPY, 12 ans, seed 7) ;
    `train_years = 3` pour couvrir au moins 10 000 prédictions OOS ; registre dans
    `TH_MODELS_DIR`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    write_synthetic_prices(repo / "data" / "raw" / "prices", [*RW_SYMBOLS, "SPY"], RW_SESSIONS,
                           np.random.default_rng(RW_SEED))  # fmt: skip
    universe = {
        "currency": "USD", "benchmark": "SPY",
        "tickers": [{"symbol": s, "name": s, "sector": "Tech", "start": RW_SESSIONS[0]}
                    for s in RW_SYMBOLS],
    }  # fmt: skip
    backtest = {"initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
                "slippage_bps": 5, "train_years": 3}  # fmt: skip
    strategies = {"strategies": [
        {"id": "buy_hold", "type": "buy_hold", "active": True},
        {"id": "lgbm_dir5", "type": "ml_classifier", "active": True,
         "params": {"family": "lgbm_dir5", "seed": 42, "test_months": 6,
                    "hyperparams": {"num_leaves": 15, "num_boost_round": 200,
                                    "num_threads": 2}}},
    ]}  # fmt: skip
    config_dir = write_config(universe=universe, backtest=backtest, strategies=strategies)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TH_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(tmp_path / "registry"))
    after_close = datetime.combine(RW_SESSIONS[-1] + timedelta(days=1), time(12), tzinfo=UTC)
    monkeypatch.setattr(cli, "_now", lambda: after_close)
    monkeypatch.setattr(cli, "_git_sha", lambda: "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7")
    return tmp_path / "registry"


def test_random_walk_auc_near_half_and_not_promoted(random_walk_repo: Path) -> None:
    runner = CliRunner()

    trained = runner.invoke(cli.app, ["train"])
    assert trained.exit_code == 0, trained.output
    baselines = runner.invoke(cli.app, ["backtest", "random", "--n", "20"])
    assert baselines.exit_code == 0, baselines.output
    promoted = runner.invoke(cli.app, ["promote"])
    assert promoted.exit_code == 0, promoted.output

    (entry,) = read_registry(random_walk_repo).families["lgbm_dir5"].models
    card, _equity, _text = read_model(random_walk_repo, entry.model_id)
    ml = card.metrics_oos.ml
    result = entry.promotion
    assert result is not None
    details: dict[str, Any] = {
        "auc": ml.auc, "n_predictions": ml.n_predictions,
        "random_percentile": result.random_percentile,
        "excess_vs_buy_hold": card.metrics_oos.financial.excess_vs_buy_hold,
        "sharpe": card.metrics_oos.financial.sharpe, "failed": result.failed,
    }  # fmt: skip
    assert ml.n_predictions >= 10_000, details
    assert ml.auc is not None
    assert 0.45 <= ml.auc <= 0.55, details
    assert not result.promoted, details
    assert entry.status == "candidate"
    assert f"non promu (conditions non remplies : {', '.join(result.failed)})" in promoted.output
