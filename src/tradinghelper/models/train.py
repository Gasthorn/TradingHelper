"""Entraînement d'une famille (F06 R1, R4, R6, R16) : module sans E/S.

Horloge, `git_sha` et `data_hash` sont reçus en paramètres (comme `backtest/reference.py`).

- T20 : identité d'un modèle — `recipe_hash` (empreinte de la recette) et `model_id` ;
- T21 : `evaluate_walk_forward` — walk-forward F04 sur la période de référence F05, prédictions
  out-of-sample du modèle de chaque segment et métriques OOS (R1, R4) ;
- T22 : `train_family` — walk-forward évalué, puis modèle final sur les `train_years` dernières
  années et model card (R1, R3, R6).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

import numpy as np
import numpy.typing as npt

from tradinghelper.backtest import engine, walk_forward
from tradinghelper.backtest.metrics import compute
from tradinghelper.backtest.periods import add_years
from tradinghelper.backtest.reference import REFERENCE_ENTRY, benchmark_series, default_period
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import BacktestConfig, StrategyEntry
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.market import MarketData
from tradinghelper.features.builder import FEATURE_COLUMNS, FEATURE_SET_VERSION
from tradinghelper.features.labels import DirectionArrays, direction_arrays
from tradinghelper.models.dataset import FeatureCache, training_rows
from tradinghelper.models.evaluate import calibration, ml_metrics
from tradinghelper.models.family import FittedModel
from tradinghelper.schemas import (
    ModelCard,
    ModelParams,
    OosEquityFile,
    OosMetrics,
    SegmentInfo,
    SimulationConfig,
)
from tradinghelper.strategies import build
from tradinghelper.strategies.ml_classifier import LabelFn, MlClassifier, MlClassifierParams
from tradinghelper.strategies.registry import resolve_ml_entry

SHA256_PREFIX: Final = "sha256:"
MODEL_ID_HASH_LENGTH: Final = 6


def recipe_hash(entry: StrategyEntry, params: MlClassifierParams, config: BacktestConfig) -> str:
    """`"sha256:"` + SHA-256 du JSON canonique (clés triées, séparateurs `,` `:`) de la recette :
    type, `params` validés (valeurs par défaut comprises ; `active` exclu), `FEATURE_SET_VERSION`
    et `BacktestConfig`. Le code (`git_sha`) n'en fait pas partie (spec, Définitions)."""
    recipe = {
        "type": entry.type,
        "params": params.model_dump(mode="json"),
        "feature_set_version": FEATURE_SET_VERSION,
        "backtest_config": config.model_dump(mode="json"),
    }
    text = json.dumps(
        recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return SHA256_PREFIX + hashlib.sha256(text.encode("utf-8")).hexdigest()


def model_id(family: str, session: date, data_hash: str, recipe: str, git_sha: str | None) -> str:
    """`{family}_{S:%Y%m%d}_{h6}` (R6) : `h6` = 6 premiers caractères hexadécimaux du SHA-256 de
    `data_hash + recipe_hash + git_sha` ; sans `git_sha` (hors dépôt git), la chaîne vide."""
    key = data_hash + recipe + (git_sha or "")
    h6 = hashlib.sha256(key.encode("utf-8")).hexdigest()[:MODEL_ID_HASH_LENGTH]
    return f"{family}_{session:%Y%m%d}_{h6}"


@dataclass(frozen=True)
class OosPredictions:
    """Prédictions out-of-sample : une par ligne `(date, symbole)` d'une séance de test ayant
    un label défini, triées par segment puis comme le cache (date, symbole)."""

    dates: npt.NDArray[np.datetime64]
    symbols: npt.NDArray[np.str_]
    p: npt.NDArray[np.float64]
    y: npt.NDArray[np.float64]


@dataclass(frozen=True)
class WalkForwardEvaluation:
    """Résultat du walk-forward d'une famille : segments (avec le `n_iter` de leur modèle),
    modèles dans l'ordre des segments, état final (courbe OOS continue), période OOS
    `[première séance de test, S]`, prédictions et métriques OOS (R4)."""

    segments: tuple[SegmentInfo, ...]
    models: tuple[FittedModel, ...]
    state: PortfolioState
    oos_period: tuple[date, date]
    predictions: OosPredictions
    metrics: OosMetrics


def evaluate_walk_forward(
    entry: StrategyEntry,
    market_data: MarketData,
    cache: FeatureCache,
    config: BacktestConfig,
    *,
    calendar: NyseCalendar,
    label_fn: LabelFn | None = None,
) -> WalkForwardEvaluation:
    """Étapes 2 et 3 de R1 : walk-forward (F04 R20) sur la période de référence F05
    (`default_period` : `train_years` de `config`, jusqu'à `S = last_date`) avec
    `test_months = step_months = params.test_months`, puis métriques OOS (R4).

    - une stratégie neuve par segment, partageant `cache` ; chacune s'enregistre à son `fit` ;
    - le modèle de chaque segment prédit les lignes de ses séances de test dont le label
      (`label_fn(market_data, S, cache)`, sinon `direction(market_data, S, h, threshold)`) est
      défini ;
    - métriques financières : `metrics.compute` sur l'état final, `reference` = `buy_hold`
      simulé par le moteur sur la période OOS et la même config.

    `StrategyConfigError` si l'entrée est invalide ; `TrainingError` (segment nommé) si un
    ensemble d'apprentissage ou de validation est vide ou n'a qu'une classe ;
    `ReferenceError` si les données ne couvrent pas `train_years`.
    """
    setup = resolve_ml_entry(entry)
    params = setup.params
    start, end = default_period(market_data, config, calendar)
    recorder: list[MlClassifier] = []

    def factory() -> MlClassifier:
        return MlClassifier(
            id=entry.id, params=params, cache=cache, family=setup.family,
            hyperparams=setup.hyperparams, label_fn=label_fn, recorder=recorder,
        )  # fmt: skip

    result = walk_forward.run(
        factory, market_data, start, end, config, config.train_years, params.test_months,
        params.test_months, calendar=calendar,
    )  # fmt: skip
    models = tuple(_fitted(strategy) for strategy in recorder)
    if len(models) != len(result.segments):
        raise AssertionError("walk-forward : un modèle attendu par segment")
    labels = _oos_labels(market_data, end, cache, params, label_fn)
    predictions = _predict_segments(cache, labels, result.segments, models)
    reference = engine.run(
        build(REFERENCE_ENTRY), market_data, start, end, config, calendar=calendar
    )
    state = result.state
    financial = compute(
        state.equity_curve, state.trades, benchmark_series(market_data),
        reference=reference.equity_curve, rf=config.risk_free_rate,
    )  # fmt: skip
    metrics = OosMetrics(
        financial=financial,
        ml=ml_metrics(predictions.y, predictions.p),
        calibration=calibration(
            predictions.y, predictions.p, predictions.dates, predictions.symbols
        ),
    )
    segments = tuple(
        SegmentInfo(
            train_start=s.train_start, train_end=s.train_end, test_start=s.test_start,
            test_end=s.test_end, n_iter=model.n_iter,
        )
        for s, model in zip(result.segments, models, strict=True)
    )  # fmt: skip
    return WalkForwardEvaluation(
        segments=segments,
        models=models,
        state=state,
        oos_period=(start, end),
        predictions=predictions,
        metrics=metrics,
    )


def _fitted(strategy: MlClassifier) -> FittedModel:
    model = strategy.model
    if model is None:  # enregistrée par `fit`, donc entraînée
        raise AssertionError(f"{strategy.id} : stratégie enregistrée sans modèle")
    return model


def _oos_labels(
    market_data: MarketData,
    session: date,
    cache: FeatureCache,
    params: MlClassifierParams,
    label_fn: LabelFn | None,
) -> DirectionArrays:
    """Labels des prédictions OOS : connus à `S` (les `h + 1` dernières séances n'en ont pas)."""
    if label_fn is not None:
        return label_fn(market_data, session, cache)
    return direction_arrays(market_data, session, params.h, params.threshold)


def _predict_segments(
    cache: FeatureCache,
    labels: DirectionArrays,
    segments: tuple[walk_forward.Segment, ...],
    models: tuple[FittedModel, ...],
) -> OosPredictions:
    """Lignes de test labellisées de chaque segment, prédites par le modèle du segment."""
    parts = [
        (rows, model.predict(rows.x))
        for segment, model in zip(segments, models, strict=True)
        if len(rows := training_rows(cache, labels, segment.test_start, segment.test_end))
    ]
    if not parts:
        raise AssertionError("walk-forward : aucune ligne de test labellisée")
    return OosPredictions(
        dates=np.concatenate([rows.dates for rows, _ in parts]),
        symbols=np.concatenate([rows.symbols for rows, _ in parts]),
        p=np.concatenate([p for _, p in parts]).astype(np.float64),
        y=np.concatenate([rows.y for rows, _ in parts]),
    )


@dataclass(frozen=True)
class TrainingResult:
    """Contenu du dossier `{model_id}/` (R6) : model card, texte `model.txt`, courbe OOS."""

    card: ModelCard
    model_text: str
    oos_equity: OosEquityFile


def final_window(session: date, train_years: int, calendar: NyseCalendar) -> tuple[date, date]:
    """Fenêtre du modèle final (spec, Définitions) : `[première séance >= S⁺ - train_years ans,
    S]`, `S⁺` étant la séance suivant `S` (même règle que les segments F04 R20)."""
    since = add_years(calendar.shift(session, 1), -train_years)
    return calendar.sessions(since, session)[0], session


def train_family(
    entry: StrategyEntry,
    market_data: MarketData,
    cache: FeatureCache,
    config: BacktestConfig,
    *,
    calendar: NyseCalendar,
    created_at: datetime,
    git_sha: str | None,
    data_hash: str,
    label_fn: LabelFn | None = None,
) -> TrainingResult:
    """Étapes 2 à 4 de R1 pour une entrée `ml_classifier` : walk-forward évalué
    (`evaluate_walk_forward`), modèle final entraîné par la même méthode `fit` (R3) sur
    `final_window(S)`, puis model card (contrat §5) et courbe OOS. L'écriture est faite par
    l'appelant (`registry.write_model`).

    La card recopie les `params` (sans `family` ni `seed`, champs à part) avec les
    hyperparamètres **validés par la famille**, valeurs par défaut comprises. Mêmes erreurs que
    `evaluate_walk_forward`.
    """
    setup = resolve_ml_entry(entry)
    params = setup.params
    evaluation = evaluate_walk_forward(
        entry, market_data, cache, config, calendar=calendar, label_fn=label_fn
    )
    session = evaluation.oos_period[1]
    window = final_window(session, config.train_years, calendar)
    final = MlClassifier(
        id=entry.id, params=params, cache=cache, family=setup.family,
        hyperparams=setup.hyperparams, label_fn=label_fn,
    )  # fmt: skip
    final.fit(market_data.view(session, window[0]), session)
    model = _fitted(final)
    recipe = recipe_hash(entry, params, config)
    identifier = model_id(params.family, session, data_hash, recipe, git_sha)
    card_params = params.model_dump(mode="json", exclude={"family", "seed", "hyperparams"})
    card = ModelCard(
        schema_version=1,
        model_id=identifier,
        family=params.family,
        created_at=created_at,
        session=session,
        git_sha=git_sha,
        data_hash=data_hash,
        recipe_hash=recipe,
        feature_set_version=FEATURE_SET_VERSION,
        features=list(FEATURE_COLUMNS),
        seed=params.seed,
        params=ModelParams(**card_params, hyperparams=setup.hyperparams.model_dump(mode="json")),
        backtest_config=SimulationConfig(**config.model_dump()),
        train_period=window,
        n_iter=model.n_iter,
        oos_period=evaluation.oos_period,
        segments=list(evaluation.segments),
        metrics_oos=evaluation.metrics,
    )
    equity = OosEquityFile(
        schema_version=1, model_id=identifier, equity_curve=list(evaluation.state.equity_curve)
    )
    return TrainingResult(card=card, model_text=model.to_text(), oos_equity=equity)
