"""F06 R1, R4, R6, R16 : entraînement d'une famille (`models.train`)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from market_fixtures import CALENDAR, sessions, synthetic_market
from support.dummy_family import DummyFamily
from synthetic import write_synthetic_prices
from tradinghelper import cli
from tradinghelper.backtest import engine
from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.periods import add_years
from tradinghelper.backtest.reference import REFERENCE_ENTRY, benchmark_series, default_period
from tradinghelper.backtest.walk_forward import first_data_date, split_segments
from tradinghelper.config import BacktestConfig, StrategyEntry, find_repo_root, load_config
from tradinghelper.data.market import MarketData, PriceHistory
from tradinghelper.data.storage import load_market_data
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION, build_arrays
from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models import family as model_families
from tradinghelper.models import registry as model_registry
from tradinghelper.models import train
from tradinghelper.models.dataset import FeatureCache, training_rows
from tradinghelper.models.errors import TrainingError
from tradinghelper.models.evaluate import calibration, ml_metrics
from tradinghelper.models.family import FAMILIES
from tradinghelper.models.registry import read_model, read_registry
from tradinghelper.models.train import (
    TrainingResult,
    WalkForwardEvaluation,
    evaluate_walk_forward,
    model_id,
    recipe_hash,
    train_family,
)
from tradinghelper.schemas import ModelCard, Registry, SimulationConfig
from tradinghelper.strategies import build
from tradinghelper.strategies.ml_classifier import MlClassifier, MlClassifierParams
from tradinghelper.strategies.registry import BuildContext, resolve_ml_entry

CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0
)
PARAMS: dict[str, object] = {
    "family": "lgbm_dir5",
    "seed": 42,
    "hyperparams": {"num_leaves": 15, "learning_rate": 0.1},
}
DATA_HASH = "sha256:" + "ab" * 32
RECIPE = "sha256:" + "9c" * 32
SHA = "430115d4c1f0e2b3a49587c6d1e0f2a3b4c5d6e7"
SESSION = date(2026, 12, 4)


def _recipe(params: dict[str, object] = PARAMS, *, active: bool = True,
            config: BacktestConfig = CONFIG) -> str:  # fmt: skip
    entry = StrategyEntry(id="lgbm_dir5", type="ml_classifier", active=active, params=params)
    return recipe_hash(entry, MlClassifierParams.model_validate(params), config)


# --- recipe_hash ---------------------------------------------------------------------------------


def test_recipe_hash_canonical() -> None:
    """JSON canonique (clés triées, séparateurs `,` `:`) : l'ordre des clés est indifférent."""
    reordered = {"hyperparams": {"learning_rate": 0.1, "num_leaves": 15}, "seed": 42,
                 "family": "lgbm_dir5"}  # fmt: skip

    value = _recipe()

    assert re.fullmatch(r"sha256:[0-9a-f]{64}", value)
    assert _recipe(reordered) == value
    expected = {
        "type": "ml_classifier",
        "params": MlClassifierParams.model_validate(PARAMS).model_dump(mode="json"),
        "feature_set_version": FEATURE_SET_VERSION,
        "backtest_config": CONFIG.model_dump(mode="json"),
    }
    text = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert value == "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_recipe_hash_changes_with_params_fsv_and_config(monkeypatch: pytest.MonkeyPatch) -> None:
    base = _recipe()
    changed = {
        _recipe({**PARAMS, "seed": 43}),
        _recipe({**PARAMS, "buy_threshold": 0.6}),
        _recipe({**PARAMS, "hyperparams": {"num_leaves": 16, "learning_rate": 0.1}}),
        _recipe(config=CONFIG.model_copy(update={"slippage_bps": 6.0})),
        _recipe(config=CONFIG.model_copy(update={"train_years": 4})),
    }
    monkeypatch.setattr(train, "FEATURE_SET_VERSION", FEATURE_SET_VERSION + 1)
    changed.add(_recipe())

    assert base not in changed
    assert len(changed) == 6


def test_recipe_hash_ignores_active_and_git_sha() -> None:
    """`active` n'est pas dans la recette ; le code (`git_sha`) non plus (seul `model_id` le
    prend en compte). Une valeur par défaut explicite ou omise donne la même recette."""
    assert _recipe(active=False) == _recipe()
    assert _recipe({**PARAMS, "h": 5, "max_weight": 0.15}) == _recipe()


# --- model_id ------------------------------------------------------------------------------------


def test_model_id_format() -> None:
    value = model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, SHA)

    assert re.fullmatch(r"lgbm_dir5_20261204_[0-9a-f]{6}", value)
    h6 = hashlib.sha256((DATA_HASH + RECIPE + SHA).encode("utf-8")).hexdigest()[:6]
    assert value == f"lgbm_dir5_20261204_{h6}"


def test_model_id_changes_with_data_recipe_or_sha() -> None:
    base = model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, SHA)
    others = {
        model_id("lgbm_dir5", SESSION, "sha256:" + "cd" * 32, RECIPE, SHA),
        model_id("lgbm_dir5", SESSION, DATA_HASH, "sha256:" + "9d" * 32, SHA),
        model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, "0" * 40),
        model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, None),
    }

    assert base not in others
    assert len(others) == 4
    # Sans `git_sha` (hors dépôt git), la chaîne vide le remplace : identifiant stable.
    h6 = hashlib.sha256((DATA_HASH + RECIPE).encode("utf-8")).hexdigest()[:6]
    assert model_id("lgbm_dir5", SESSION, DATA_HASH, RECIPE, None).endswith(h6)
    assert model_id("lgbm_dir5", date(2026, 12, 7), DATA_HASH, RECIPE, SHA) != base


# --- walk-forward, prédictions OOS et métriques (T21) --------------------------------------------

WF_SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "EEE")
WF_DAYS = sessions(date(2016, 1, 4), 6 * 252)
WF_CONFIG = BacktestConfig(
    initial_capital=10_000.0, commission_fixed=1.0, commission_pct=0.0, slippage_bps=5.0,
    train_years=3,
)  # fmt: skip
WF_PARAMS: dict[str, object] = {
    "family": "lgbm_dir5",
    "seed": 3,
    "test_months": 6,
    "val_months": 3,
    "hyperparams": {"min_data_in_leaf": 20, "num_leaves": 7, "num_boost_round": 40,
                    "num_threads": 1},
}  # fmt: skip
WF_ENTRY = StrategyEntry(id="lgbm_dir5", type="ml_classifier", params=WF_PARAMS)


@pytest.fixture(scope="module")
def wf_market() -> MarketData:
    return synthetic_market(list(WF_SYMBOLS), WF_DAYS, seed=11)


@pytest.fixture(scope="module")
def wf_cache(wf_market: MarketData) -> FeatureCache:
    last = wf_market.last_date
    assert last is not None
    return FeatureCache.from_arrays(build_arrays(wf_market, last), last)


@pytest.fixture(scope="module")
def evaluation(wf_market: MarketData, wf_cache: FeatureCache) -> WalkForwardEvaluation:
    return evaluate_walk_forward(WF_ENTRY, wf_market, wf_cache, WF_CONFIG, calendar=CALENDAR)


def test_walk_forward_uses_train_years_and_test_months(
    wf_market: MarketData, evaluation: WalkForwardEvaluation
) -> None:
    """Segments de `walk_forward.split_segments` (`train_years` de la config, `test_months` =
    `step_months` des params), un modèle par segment, `n_iter` du modèle du segment."""
    start, end = default_period(wf_market, WF_CONFIG, CALENDAR)
    expected = list(
        split_segments(first_data_date(wf_market), start, end, CALENDAR, train_years=3,
                       test_months=6, step_months=6)
    )  # fmt: skip

    assert len(expected) >= 5
    assert [
        (s.train_start, s.train_end, s.test_start, s.test_end) for s in evaluation.segments
    ] == [(s.train_start, s.train_end, s.test_start, s.test_end) for s in expected]
    assert len(evaluation.models) == len(expected)
    assert [s.n_iter for s in evaluation.segments] == [m.n_iter for m in evaluation.models]


def test_oos_start_equals_reference_period(
    wf_market: MarketData, evaluation: WalkForwardEvaluation
) -> None:
    start, end = default_period(wf_market, WF_CONFIG, CALENDAR)

    assert evaluation.oos_period == (start, end)
    assert end == wf_market.last_date
    curve = evaluation.state.equity_curve
    assert (curve[0][0], curve[-1][0]) == (start, end)


def test_oos_predictions_cover_test_segments_with_labels(
    wf_market: MarketData, wf_cache: FeatureCache, evaluation: WalkForwardEvaluation
) -> None:
    """Chaque ligne `(t, s)` d'une séance de test avec un label défini (`direction` jusqu'à `S`)
    est prédite une fois, par le modèle de son segment."""
    predictions = evaluation.predictions
    last = wf_market.last_date
    assert last is not None
    labels = direction_arrays(wf_market, last, 5, 0.0)
    expected_dates: list[np.datetime64] = []
    for segment, model in zip(evaluation.segments, evaluation.models, strict=True):
        rows = training_rows(wf_cache, labels, segment.test_start, segment.test_end)
        assert len(rows) > 0
        inside = (predictions.dates >= np.datetime64(segment.test_start)) & (
            predictions.dates <= np.datetime64(segment.test_end)
        )
        np.testing.assert_array_equal(predictions.dates[inside], rows.dates)
        np.testing.assert_array_equal(predictions.symbols[inside], rows.symbols)
        np.testing.assert_array_equal(predictions.y[inside], rows.y)
        np.testing.assert_array_equal(predictions.p[inside], model.predict(rows.x))
        expected_dates.extend(rows.dates.tolist())

    assert len(predictions.dates) == len(expected_dates)
    keys = set(zip(predictions.dates.tolist(), predictions.symbols.tolist(), strict=True))
    assert len(keys) == len(predictions.dates)  # une seule prédiction par ligne
    assert np.isfinite(predictions.y).all()


def test_financial_metrics_equal_metrics_compute(
    wf_market: MarketData, evaluation: WalkForwardEvaluation
) -> None:
    """`metrics.compute` sur l'état du walk-forward ; `reference` = `buy_hold` simulé par le
    moteur sur la même période et la même config."""
    start, end = evaluation.oos_period
    reference = engine.run(build(REFERENCE_ENTRY), wf_market, start, end, WF_CONFIG,
                           calendar=CALENDAR)  # fmt: skip
    state = evaluation.state

    expected = compute(
        state.equity_curve, state.trades, benchmark_series(wf_market),
        reference=reference.equity_curve, rf=WF_CONFIG.risk_free_rate,
    )  # fmt: skip

    assert evaluation.metrics.financial == expected
    assert state.trades  # la stratégie a réellement traité


def test_ml_metrics_and_calibration_present(evaluation: WalkForwardEvaluation) -> None:
    predictions = evaluation.predictions
    metrics = evaluation.metrics

    assert metrics.ml == ml_metrics(predictions.y, predictions.p)
    assert metrics.calibration == calibration(
        predictions.y, predictions.p, predictions.dates, predictions.symbols
    )
    assert metrics.ml.n_predictions == len(predictions.dates) > 1000
    assert len(metrics.calibration) == 10


def test_training_error_names_segment(wf_market: MarketData, wf_cache: FeatureCache) -> None:
    """Labels à une seule classe : `TrainingError` nommant le premier segment."""

    def ones(history: PriceHistory, until: date, cache: FeatureCache) -> DirectionArrays:
        labels = direction_arrays(history, until, 5, 0.0)
        values = np.where(np.isfinite(labels.values), 1.0, np.nan)
        return DirectionArrays(labels.dates, labels.symbols, values, labels.horizon_end)

    start, end = default_period(wf_market, WF_CONFIG, CALENDAR)
    first = next(
        split_segments(first_data_date(wf_market), start, end, CALENDAR, train_years=3,
                       test_months=6, step_months=6)
    )  # fmt: skip

    with pytest.raises(TrainingError, match=f"segment {first.train_start}..{first.train_end}"):
        evaluate_walk_forward(
            WF_ENTRY, wf_market, wf_cache, WF_CONFIG, calendar=CALENDAR, label_fn=ones
        )


# --- modèle final et model card (T22) ------------------------------------------------------------

CREATED_AT = datetime(2026, 12, 5, 3, 10, tzinfo=UTC)


def _train(
    market: MarketData, cache: FeatureCache, *, label_fn: train.LabelFn | None = None
) -> TrainingResult:
    return train_family(
        WF_ENTRY, market, cache, WF_CONFIG, calendar=CALENDAR, created_at=CREATED_AT,
        git_sha=SHA, data_hash=DATA_HASH, label_fn=label_fn,
    )  # fmt: skip


@pytest.fixture(scope="module")
def result(wf_market: MarketData, wf_cache: FeatureCache) -> TrainingResult:
    return _train(wf_market, wf_cache)


def _final_window(market: MarketData) -> tuple[date, date]:
    last = market.last_date
    assert last is not None
    since = add_years(CALENDAR.shift(last, 1), -WF_CONFIG.train_years)
    return CALENDAR.sessions(since, last)[0], last


def test_final_model_window_is_last_train_years(
    wf_market: MarketData, wf_cache: FeatureCache, result: TrainingResult
) -> None:
    """`train_period = [première séance >= S⁺ - train_years ans, S]` ; le modèle final est
    entraîné par `fit` sur cette fenêtre (dernier appel des labels)."""
    calls: list[tuple[date | None, date]] = []

    def spy(history: PriceHistory, until: date, cache: FeatureCache) -> DirectionArrays:
        calls.append((getattr(history, "since", None), until))
        return direction_arrays(history, until, 5, 0.0)

    spied = _train(wf_market, wf_cache, label_fn=spy)
    window = _final_window(wf_market)

    assert result.card.train_period == window
    assert window[0] > date(2018, 12, 1)  # 3 ans avant S (fin 2021), pas tout l'historique
    assert calls[-1] == window
    assert spied.model_text == result.model_text  # spy = labels par défaut


def test_card_fields(wf_market: MarketData, result: TrainingResult) -> None:
    card = result.card
    setup = resolve_ml_entry(WF_ENTRY)
    session = wf_market.last_date
    assert session is not None
    recipe = recipe_hash(WF_ENTRY, setup.params, WF_CONFIG)
    params = setup.params.model_dump(mode="json")

    assert card.schema_version == 1
    assert card.model_id == model_id("lgbm_dir5", session, DATA_HASH, recipe, SHA)
    assert card.family == "lgbm_dir5"
    assert card.created_at == CREATED_AT
    assert (card.session, card.git_sha, card.data_hash) == (session, SHA, DATA_HASH)
    assert card.recipe_hash == recipe
    assert card.feature_set_version == FEATURE_SET_VERSION
    assert card.features == list(FEATURE_COLUMNS)
    assert card.seed == 3
    dumped = card.params.model_dump(mode="json")
    assert {k: v for k, v in dumped.items() if k != "hyperparams"} == {
        k: v for k, v in params.items() if k not in ("family", "seed", "hyperparams")
    }
    # Hyperparamètres validés par la famille, valeurs par défaut comprises (reproductibilité).
    assert dumped["hyperparams"] == setup.hyperparams.model_dump(mode="json")
    assert dumped["hyperparams"]["early_stopping_rounds"] == 50
    assert card.backtest_config == SimulationConfig(**WF_CONFIG.model_dump())
    assert card.n_iter == FAMILIES["lgbm_dir5"].load(result.model_text).n_iter
    assert len(card.segments) >= 5
    assert all(s.n_iter >= 1 for s in card.segments)
    assert card.oos_period == (card.segments[0].test_start, session)
    assert card.metrics_oos.ml.n_predictions > 1000
    assert "status" not in card.model_dump()


def test_card_validates_schema(result: TrainingResult) -> None:
    schema_path = find_repo_root() / "schemas" / "model_card.schema.json"
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    data = json.loads(result.card.model_dump_json())

    assert list(Draft202012Validator(schema).iter_errors(data)) == []
    assert ModelCard.model_validate(data) == result.card


def test_oos_equity_is_walk_forward_curve(
    wf_market: MarketData, wf_cache: FeatureCache, result: TrainingResult
) -> None:
    evaluation = evaluate_walk_forward(WF_ENTRY, wf_market, wf_cache, WF_CONFIG, calendar=CALENDAR)

    assert result.oos_equity.schema_version == 1
    assert result.oos_equity.model_id == result.card.model_id
    assert [tuple(point) for point in result.oos_equity.equity_curve] == list(
        evaluation.state.equity_curve
    )
    assert result.card.metrics_oos == evaluation.metrics
    assert [s.model_dump() for s in result.card.segments] == [
        s.model_dump() for s in evaluation.segments
    ]


def test_train_family_deterministic(
    wf_market: MarketData, wf_cache: FeatureCache, result: TrainingResult
) -> None:
    again = _train(wf_market, wf_cache)

    assert again == result
    assert again.model_text.endswith("\n")
    assert "\r" not in again.model_text


# --- extensibilité : famille factice de bout en bout (T29, R14) ---------------------------------


def test_dummy_family_trains_and_promotes(
    tmp_path: Path, write_config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R14 : une classe `ModelFamily` enregistrée dans `FAMILIES` et une entrée de config
    suffisent : `th train`, `th backtest random` et `th promote` réussissent sans modification
    du moteur, de `ml_classifier.py` ni de la CLI ; le modèle écrit se recharge en production."""
    symbols = ["AAPL", "MSFT", "NVDA"]
    days = CALENDAR.sessions(date(2023, 1, 3), date(2026, 11, 23))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'tmp'\n", encoding="utf-8")
    write_synthetic_prices(repo / "data" / "raw" / "prices", [*symbols, "SPY"], days,
                           np.random.default_rng(5))  # fmt: skip
    universe = {
        "currency": "USD", "benchmark": "SPY",
        "tickers": [{"symbol": s, "name": s, "sector": "Tech", "start": days[0]} for s in symbols],
    }  # fmt: skip
    backtest = {"initial_capital": 10000.0, "commission_fixed": 1.0, "commission_pct": 0.0,
                "slippage_bps": 5, "train_years": 2}  # fmt: skip
    entry = {"id": "dummy_dir5", "type": "ml_classifier", "active": True,
             "params": {"family": "dummy_dir5", "seed": 0, "test_months": 6,
                        "buy_threshold": 0.5, "sell_threshold": 0.5,
                        "hyperparams": {"n_iter": 3}}}  # fmt: skip
    strategies = {"strategies": [{"id": "buy_hold", "type": "buy_hold", "active": True}, entry]}
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TH_CONFIG_DIR", str(write_config(universe=universe, backtest=backtest,
                                                         strategies=strategies)))  # fmt: skip
    monkeypatch.delenv("TH_DATA_DIR", raising=False)
    root = tmp_path / "registry"
    monkeypatch.setenv(model_registry.MODELS_DIR_ENV, str(root))
    monkeypatch.setattr(model_families, "FAMILIES", {**FAMILIES, "dummy_dir5": DummyFamily()})
    now = datetime(2026, 11, 24, 12, tzinfo=UTC)
    monkeypatch.setattr(cli, "_now", lambda: now)
    monkeypatch.setattr(cli, "_git_sha", lambda: SHA)
    runner = CliRunner()

    for command in (["train"], ["backtest", "random", "--n", "5"], ["promote"]):
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 0, (command, result.output)

    family = read_registry(root).families["dummy_dir5"]
    (model,) = family.models
    assert model.promotion is not None
    card, _equity, text = read_model(root, model.model_id)
    assert card.family == "dummy_dir5"
    assert card.params.hyperparams == {"n_iter": 3, "scale": 1.0}
    assert card.n_iter == 3

    # Le modèle de la famille factice, promu ou désigné champion ici (le résultat de la
    # promotion dépend des données), se recharge en mode production par `family.load`.
    if family.champion is None:
        champion = model.model_copy(update={"status": "champion"})
        model_registry.write_registry(root, Registry.model_validate({
            "schema_version": 1,
            "families": {"dummy_dir5": {"champion": model.model_id,
                                        "models": [champion.model_dump()]}},
            "history": [{"session": model.session, "family": "dummy_dir5",
                         "from_model_id": None, "to_model_id": model.model_id}],
        }))  # fmt: skip
    market = load_market_data(repo / "data", load_config().universe, calendar=CALENDAR,
                              last_session=CALENDAR.last_closed_session(now))  # fmt: skip
    strategy = build(StrategyEntry.model_validate(entry), BuildContext.for_data(market, root))
    assert isinstance(strategy, MlClassifier)
    assert strategy.model is not None
    assert strategy.model.to_text() == text
