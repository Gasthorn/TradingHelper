"""Construction pure des fichiers d'export du dashboard (F08, contrat §7).

Aucune E/S ici : les données sont reçues déjà chargées et les fichiers sont rendus en octets,
écrits ensuite par `export/dashboard.py`. Chaque fichier passe par son modèle pydantic (R1).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel

from tradinghelper.backtest.metrics import compute, drawdown_series
from tradinghelper.backtest.ranking import (
    DEFAULT_RANKING_METRIC,
    HIGHER_IS_BETTER,
    random_percentile,
)
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import StrategyEntry, UniverseConfig, universe_targets
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.quality import STALE_SESSIONS
from tradinghelper.features.indicators import bollinger, rsi_wilder, sma
from tradinghelper.schemas import (
    HEALTH_RUNS,
    MANIFEST_NAME,
    MAX_EXPORT_EVENTS,
    MAX_EXPORT_TRADES,
    MAX_QUALITY_WARNINGS,
    SPARK_LENGTH,
    BaselinesFile,
    EquityColumns,
    EquityPoint,
    ExportBaseline,
    ExportFamily,
    ExportMarker,
    ExportModel,
    ExportPosition,
    ExportSignal,
    HealthFile,
    HealthIngest,
    HealthPaper,
    HealthRun,
    HealthTicker,
    HealthValidate,
    IngestRun,
    Kpis,
    LeaderboardRow,
    ManifestEntry,
    ManifestFile,
    ManifestStrategy,
    ManifestTicker,
    Metrics,
    ModelCard,
    ModelsFile,
    OverviewFile,
    OverviewTicker,
    PaperRun,
    PercentileSummary,
    PortfolioEvent,
    PortfolioExportFile,
    PortfolioFile,
    PortfolioTrade,
    PricesFile,
    PromotionResult,
    RandomSummary,
    ReferenceSummary,
    Registry,
    RunReport,
    SignalsFile,
    StrategyKind,
    TickerFile,
    TickerSeries,
    ValidateRun,
)

# Grille d'arrondi (spec F08, Définitions ; R14).
PRICE_DECIMALS: Final = 4  # prix et indicateurs de prix (cours anciens ajustés < 1 $)
RSI_DECIMALS: Final = 2
RATIO_DECIMALS: Final = 4  # ratios, rendements, poids, confiances, métriques
MONEY_DECIMALS: Final = 2  # equity, cash (M3)

#: Longueur des empreintes du manifest (préfixe du SHA-256 hexadécimal, R11).
DIGEST_LENGTH: Final = 16


def rounded(values: npt.NDArray[np.float64], decimals: int) -> list[float | None]:
    """Valeurs arrondies à `decimals` décimales, en flottants Python ; `NaN` → `None`
    (warm-up, R8). Un infini est une erreur de calcul : `ValueError`."""
    if np.isinf(values).any():
        raise ValueError("valeur infinie dans une série à exporter")
    result: list[float | None] = []
    for value in np.round(values, decimals).tolist():
        result.append(None if math.isnan(value) else value)
    return result


def render(model: BaseModel) -> bytes:
    """JSON minifié UTF-8 du modèle (R14) : séparateurs sans espace, accents non échappés,
    clés JSON (alias), et `allow_nan=False` comme seconde barrière contre `NaN` (R8)."""
    payload = model.model_dump(mode="json", by_alias=True)
    try:
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except ValueError as exc:
        raise ValueError(f"valeur non représentable en JSON ({exc})") from exc
    return text.encode("utf-8")


def digest(content: bytes) -> str:
    """Empreinte d'un fichier pour le manifest : 16 premiers caractères hex du SHA-256 (R11)."""
    return hashlib.sha256(content).hexdigest()[:DIGEST_LENGTH]


# --- Fiche ticker (R6, R8, R9) -----------------------------------------------------------------


def build_ticker(prices: PricesFile, markers: Sequence[ExportMarker]) -> TickerFile:
    """`tickers/{SYMBOL}.json` : colonnes OHLCV recopiées des barres (déjà arrondies par F01),
    indicateurs calculés sur `close` et arrondis selon la grille (R14)."""
    bars = prices.bars
    close = np.array([bar[4] for bar in bars], dtype=np.float64)
    _middle, bb_upper, bb_lower = bollinger(close, n=20, k=2.0)
    series = TickerSeries(
        date=[bar[0] for bar in bars],
        open=[bar[1] for bar in bars],
        high=[bar[2] for bar in bars],
        low=[bar[3] for bar in bars],
        close=[bar[4] for bar in bars],
        volume=[bar[6] for bar in bars],
        sma20=rounded(sma(close, 20), PRICE_DECIMALS),
        sma50=rounded(sma(close, 50), PRICE_DECIMALS),
        sma200=rounded(sma(close, 200), PRICE_DECIMALS),
        bb_upper=rounded(bb_upper, PRICE_DECIMALS),
        bb_lower=rounded(bb_lower, PRICE_DECIMALS),
        rsi14=rounded(rsi_wilder(close, 14), RSI_DECIMALS),
    )
    return TickerFile(schema_version=1, symbol=prices.symbol, series=series, markers=list(markers))


def collect_markers(
    signals: Iterable[SignalsFile], symbols: AbstractSet[str]
) -> dict[str, list[ExportMarker]]:
    """Marqueurs BUY/SELL par symbole exporté (R9), datés par le fichier de signaux, triés par
    date puis `strategy_id`. Les HOLD et les symboles non exportés sont ignorés."""
    markers: dict[str, list[ExportMarker]] = {symbol: [] for symbol in sorted(symbols)}
    for file in signals:
        for signal in file.signals:
            if signal.symbol not in markers or signal.action == "HOLD":
                continue
            markers[signal.symbol].append(
                ExportMarker(
                    date=file.date,
                    strategy_id=signal.strategy_id,
                    action=signal.action,
                    confidence=(
                        None
                        if signal.confidence is None
                        else round(signal.confidence, RATIO_DECIMALS)
                    ),
                )
            )
    for found in markers.values():
        found.sort(key=lambda marker: (marker.date, marker.strategy_id))
    return markers


# --- Accueil et `data_as_of` (R10, R11) --------------------------------------------------------


def compute_data_as_of(last_dates: Mapping[str, date]) -> date | None:
    """Plus petite dernière date des symboles exportés (Définitions) : toutes les séries sont à
    jour au moins jusqu'à cette date. `None` sans symbole exporté."""
    return min(last_dates.values(), default=None)


def _overview_ticker(prices: PricesFile) -> OverviewTicker:
    closes = [bar[4] for bar in prices.bars]
    if not closes:
        raise ValueError(f"{prices.symbol} : aucune barre à exporter")
    change = round(closes[-1] / closes[-2] - 1.0, RATIO_DECIMALS) if len(closes) > 1 else None
    return OverviewTicker(
        symbol=prices.symbol,
        last_close=closes[-1],
        change_1d=change,
        spark=closes[-SPARK_LENGTH:],
    )


def build_overview(
    prices: Mapping[str, PricesFile],
    data_as_of: date | None,
    *,
    infos: Sequence[StrategyInfo] = (),
    portfolios: Mapping[str, PortfolioFile] | None = None,
    signals: Sequence[ExportSignal] = (),
) -> OverviewFile:
    """`overview.json` (R10, R16) : dernier cours, variation du jour et sparkline par symbole,
    dans l'ordre reçu, pour que l'accueil ne charge aucun `tickers/*` ; leaderboard des
    stratégies exportées (`infos`, baselines comprises, P3), KPI `best_strategy_30d` et signaux
    de `latest.json` enrichis (`enrich_signals`, P8). Sections M3 vides sans source (R13)."""
    rows = _leaderboard(infos, portfolios or {})
    return OverviewFile(
        schema_version=1,
        data_as_of=data_as_of,
        tickers=[_overview_ticker(file) for file in prices.values()],
        leaderboard=[row for row, _raw in rows],
        latest_signals=list(signals),
        kpis=Kpis(best_strategy_30d=_best_strategy_30d(rows)),
    )


# --- Santé (R12) -------------------------------------------------------------------------------


def _health_ticker(
    symbol: str, last_date: date | None, *, session: date, calendar: NyseCalendar
) -> HealthTicker:
    if last_date is None:
        return HealthTicker(symbol=symbol, last_date=None, sessions_behind=None, stale=True)
    # Comme F02 (`validate`) : séances après `last_date` jusqu'à `S` incluse ; seuil S - 3 séances.
    behind = len(calendar.sessions(last_date + timedelta(days=1), session))
    threshold = calendar.shift(session, -STALE_SESSIONS)
    return HealthTicker(
        symbol=symbol, last_date=last_date, sessions_behind=behind, stale=last_date < threshold
    )


def _ingest_summary(run: IngestRun) -> HealthIngest:
    statuses = Counter(result.status for result in run.tickers)
    return HealthIngest(
        exit_code=run.exit_code,
        ok=statuses["ok"],
        unchanged=statuses["unchanged"],
        failed=statuses["failed"],
        history_rewritten=[result.symbol for result in run.tickers if result.history_rewritten],
    )


def _validate_summary(run: ValidateRun) -> HealthValidate:
    return HealthValidate(
        exit_code=run.exit_code, violations=len(run.violations), warnings=len(run.warnings)
    )


def _paper_summary(run: PaperRun) -> HealthPaper:
    """Résumé d'une exécution `paper` (R12 `[M3]`) : stratégies comptées par statut, échecs."""
    statuses = Counter(result.status for result in run.strategies)
    return HealthPaper(
        exit_code=run.exit_code,
        signal_date=run.signal_date,
        signals_written=run.signals_written,
        created=statuses["created"],
        advanced=statuses["advanced"],
        unchanged=statuses["unchanged"],
        pending_inception=statuses["pending_inception"],
        failed=sorted(r.strategy_id for r in run.strategies if r.status == "failed"),
    )


def build_health(
    targets: Sequence[str],
    last_dates: Mapping[str, date],
    reports: Sequence[RunReport],
    *,
    session: date,
    calendar: NyseCalendar,
) -> HealthFile:
    """`health.json` (R12) : fraîcheur de chaque cible (univers + benchmark, dans l'ordre reçu),
    résumé des `HEALTH_RUNS` rapports les plus récents (dernière exécution de chaque section,
    `paper` compris) et
    avertissements de la dernière exécution `validate` du rapport le plus récent qui en a une."""
    recent = sorted(reports, key=lambda report: report.session_date, reverse=True)[:HEALTH_RUNS]
    runs = [
        HealthRun(
            session_date=report.session_date,
            ingest=_ingest_summary(report.ingest[-1]) if report.ingest else None,
            validate_=_validate_summary(report.validate_[-1]) if report.validate_ else None,
            paper=_paper_summary(report.paper[-1]) if report.paper else None,
        )
        for report in recent
    ]
    warnings = next((report.validate_[-1].warnings for report in recent if report.validate_), [])
    return HealthFile(
        schema_version=1,
        last_session=session,
        tickers=[
            _health_ticker(symbol, last_dates.get(symbol), session=session, calendar=calendar)
            for symbol in targets
        ],
        runs=runs,
        quality_warnings=warnings[:MAX_QUALITY_WARNINGS],
        quality_warnings_truncated=max(0, len(warnings) - MAX_QUALITY_WARNINGS),
    )


# --- Manifest (R11) ----------------------------------------------------------------------------


@dataclass(frozen=True)
class SymbolMeta:
    """Métadonnées d'affichage d'une cible.

    Benchmark hors univers : nom = symbole, secteur `None`.
    """

    symbol: str
    name: str
    sector: str | None
    benchmark: bool


def symbol_metas(universe: UniverseConfig) -> list[SymbolMeta]:
    """Métadonnées des cibles, dans l'ordre de `universe_targets` (tickers puis benchmark)."""
    by_symbol = {ticker.symbol: ticker for ticker in universe.tickers}
    metas: list[SymbolMeta] = []
    for symbol, _start in universe_targets(universe):
        ticker = by_symbol.get(symbol)
        metas.append(
            SymbolMeta(
                symbol=symbol,
                name=ticker.name if ticker is not None else symbol,
                sector=ticker.sector if ticker is not None else None,
                benchmark=symbol == universe.benchmark,
            )
        )
    return metas


def build_manifest(
    universe: UniverseConfig,
    prices: Mapping[str, PricesFile],
    files: Mapping[str, bytes],
    *,
    generated_at: datetime,
    git_sha: str | None,
    data_as_of: date | None,
    strategies: Sequence[StrategyInfo] = (),
) -> ManifestFile:
    """`manifest.json` (R11, R16) : symboles exportés (ordre des cibles, dates des barres),
    stratégies exportées (modèle et Sharpe OOS, comme le leaderboard) et empreinte de chaque
    autre fichier produit, triés par chemin. Stratégies vides sans portefeuille."""
    if MANIFEST_NAME in files:
        raise ValueError(f"`{MANIFEST_NAME}` ne peut pas figurer dans sa propre liste")
    tickers = []
    for meta in symbol_metas(universe):
        file = prices.get(meta.symbol)
        if file is None:
            continue
        if not file.bars:
            raise ValueError(f"{meta.symbol} : aucune barre à exporter")
        tickers.append(
            ManifestTicker(
                symbol=meta.symbol,
                name=meta.name,
                sector=meta.sector,
                benchmark=meta.benchmark,
                first_date=file.bars[0][0],
                last_date=file.bars[-1][0],
            )
        )
    return ManifestFile(
        schema_version=1,
        generated_at=generated_at,
        data_as_of=data_as_of,
        git_sha=git_sha,
        currency=universe.currency,
        benchmark=universe.benchmark,
        tickers=tickers,
        strategies=[
            ManifestStrategy(
                id=info.strategy_id,
                kind=info.kind,
                model_id=info.model_id,
                sharpe_oos=_round_optional(info.sharpe_oos),
            )
            for info in strategies
        ],
        files=[
            ManifestEntry(path=path, sha256=digest(content), bytes=len(content))
            for path, content in sorted(files.items())
        ],
    )


# --- Stratégies exportées (M3 : R16, Définitions) ----------------------------------------------

#: Fenêtre de `return_30d`, en jours calendaires (Définitions, Q10).
RETURN_WINDOW_DAYS: Final = 30

#: Type de `config/strategies.yaml` des stratégies ML (`kind = "model"`).
ML_STRATEGY_TYPE: Final = "ml_classifier"


@dataclass(frozen=True)
class StrategyInfo:
    """Stratégie exportée : modèle et performance, pour le leaderboard, le manifest et
    `portfolios/*` (R16, P8). `model_id` = champion courant (modèle), `None` sinon ;
    `sharpe_oos` et `random_percentile` non arrondis, `None` si la source manque."""

    strategy_id: str
    kind: StrategyKind
    model_id: str | None
    sharpe_oos: float | None
    random_percentile: float | None


def return_30d(curve: Sequence[EquityPoint]) -> float | None:
    """`equity(as_of) / equity(t0) - 1`, `t0` = dernière ligne datée au plus tard
    `as_of - 30 jours` ; `None` si le portefeuille a moins de 30 jours (Définitions)."""
    if not curve:
        return None
    as_of, last, _cash = curve[-1]
    limit = as_of - timedelta(days=RETURN_WINDOW_DAYS)
    start = next((row for row in reversed(curve) if row[0] <= limit), None)
    if start is None or start[1] <= 0:
        return None
    return last / start[1] - 1


def _family(entry: StrategyEntry) -> str:
    family = entry.params.get("family")
    return family if isinstance(family, str) else entry.id


def _model_info(
    entry: StrategyEntry, registry: Registry | None, cards: Mapping[str, ModelCard]
) -> StrategyInfo:
    family = registry.families.get(_family(entry)) if registry is not None else None
    champion = family.champion if family is not None else None
    if family is None or champion is None:
        return StrategyInfo(entry.id, "model", None, None, None)
    card = cards.get(champion)
    promotion = next((m.promotion for m in family.models if m.model_id == champion), None)
    return StrategyInfo(
        entry.id,
        "model",
        champion,
        card.metrics_oos.financial.sharpe if card is not None else None,
        promotion.random_percentile if promotion is not None else None,
    )


def _baseline_info(entry: StrategyEntry, baselines: BaselinesFile | None) -> StrategyInfo:
    if baselines is None:
        return StrategyInfo(entry.id, "baseline", None, None, None)
    run = next((b for b in baselines.baselines if b.strategy_id == entry.id), None)
    if run is None:
        return StrategyInfo(entry.id, "baseline", None, None, None)
    metric = DEFAULT_RANKING_METRIC
    value = getattr(run.metrics, metric)
    percentile = random_percentile(
        value, baselines.random.metrics.get(metric, []), higher_is_better=HIGHER_IS_BETTER[metric]
    )
    return StrategyInfo(entry.id, "baseline", None, value, percentile)


def strategy_infos(
    entries: Sequence[StrategyEntry],
    portfolios: Mapping[str, PortfolioFile],
    registry: Registry | None,
    cards: Mapping[str, ModelCard],
    baselines: BaselinesFile | None,
) -> list[StrategyInfo]:
    """Stratégies exportées, triées par `strategy_id` : entrées de la config (actives ou non)
    ayant un portefeuille ; un portefeuille orphelin est ignoré (Q15). Modèle : champion du
    registre, Sharpe OOS de sa card, percentile de sa promotion. Baseline : Sharpe de
    `baselines.json`, percentile dans la distribution random (`backtest.ranking`)."""
    infos = [
        _model_info(entry, registry, cards)
        if entry.type == ML_STRATEGY_TYPE
        else _baseline_info(entry, baselines)
        for entry in entries
        if entry.id in portfolios
    ]
    return sorted(infos, key=lambda info: info.strategy_id)


# --- `portfolios/{strategy_id}.json` (M3 : R17) ------------------------------------------------


def _round(value: float, decimals: int) -> float:
    """Arrondi de la grille, sans `-0.0` dans le JSON (R14)."""
    return round(value, decimals) + 0.0


def _rounded_metrics(metrics: Metrics) -> Metrics:
    values = metrics.model_dump()
    return Metrics.model_validate(
        {
            name: value
            if value is None or name == "max_drawdown_duration"
            else _round(value, RATIO_DECIMALS)
            for name, value in values.items()
        }
    )


def _export_trade(trade: PortfolioTrade) -> PortfolioTrade:
    return trade.model_copy(
        update={
            "price": _round(trade.price, PRICE_DECIMALS),
            "fees": _round(trade.fees, MONEY_DECIMALS),
            "realized_pnl": (
                None if trade.realized_pnl is None else _round(trade.realized_pnl, MONEY_DECIMALS)
            ),
        }
    )


def _recent_events(events: Sequence[PortfolioEvent]) -> list[PortfolioEvent]:
    """Tous les `model_switch` et les `MAX_EXPORT_EVENTS` autres événements les plus récents,
    dans l'ordre du fichier (Q12)."""
    others = [i for i, event in enumerate(events) if event.type != "model_switch"]
    dropped = set(others[: max(0, len(others) - MAX_EXPORT_EVENTS)])
    return [event for i, event in enumerate(events) if i not in dropped]


def build_portfolio(
    file: PortfolioFile,
    info: StrategyInfo,
    *,
    benchmark: Mapping[date, float],
    reference: Sequence[EquityPoint] | None,
    rf: float,
) -> PortfolioExportFile:
    """`portfolios/{strategy_id}.json` (R17) : courbe d'equity et de drawdown en colonnes
    (`metrics.drawdown_series`), positions avec valeur et poids, trades, ordres en attente,
    événements et métriques live de `metrics.compute` sur le portefeuille complet (P2).
    Seuls les `MAX_EXPORT_TRADES` trades les plus récents sont exportés, et les événements de
    `_recent_events` ; `trades_total` et `events_total` gardent les nombres complets.

    `benchmark` : `adj_close` du benchmark par date ; `reference` : courbe de `buy_hold` (ou
    `None`) ; `rf` : `risk_free_rate`. Arrondis de la grille (R14)."""
    curve = file.equity_curve
    equity = np.array([row[1] for row in curve], dtype=np.float64)
    last_equity = curve[-1][1] if curve else file.cash
    positions = []
    for position in file.positions:
        value = position.qty * position.last_close
        positions.append(
            ExportPosition(
                symbol=position.symbol,
                qty=position.qty,
                avg_cost=_round(position.avg_cost, PRICE_DECIMALS),
                last_close=_round(position.last_close, PRICE_DECIMALS),
                value=_round(value, MONEY_DECIMALS),
                weight=_round(value / last_equity, RATIO_DECIMALS) if last_equity > 0 else 0.0,
            )
        )
    metrics = compute(curve, PortfolioState.from_file(file).trades, benchmark, reference, rf)
    return PortfolioExportFile(
        schema_version=1,
        strategy_id=file.strategy_id,
        kind=info.kind,
        model_id=info.model_id,
        inception=file.inception,
        initial_capital=_round(file.initial_capital, MONEY_DECIMALS),
        as_of=file.as_of,
        cash=_round(file.cash, MONEY_DECIMALS),
        equity=EquityColumns(
            date=[row[0] for row in curve],
            equity=[_round(row[1], MONEY_DECIMALS) for row in curve],
            drawdown=[_round(x, RATIO_DECIMALS) for x in drawdown_series(equity).tolist()],
        ),
        positions=positions,
        trades=[_export_trade(trade) for trade in file.trades[-MAX_EXPORT_TRADES:]],
        trades_total=len(file.trades),
        pending_orders=list(file.pending_orders),
        events=_recent_events(file.events),
        events_total=len(file.events),
        metrics=_rounded_metrics(metrics),
    )


# --- `models.json` (M3 : R18) ------------------------------------------------------------------


def _round_optional(value: float | None) -> float | None:
    return None if value is None else _round(value, RATIO_DECIMALS)


def _rounded_summary(summary: PercentileSummary) -> PercentileSummary:
    return PercentileSummary.model_validate(
        {name: _round_optional(value) for name, value in summary.model_dump().items()}
    )


def _reference(baselines: BaselinesFile) -> ReferenceSummary:
    metric = DEFAULT_RANKING_METRIC
    distribution = baselines.random.metrics.get(metric, [])
    return ReferenceSummary(
        period=baselines.period,
        generated_at=baselines.generated_at,
        baselines=[
            ExportBaseline(
                strategy_id=run.strategy_id,
                type=run.type,
                seed=run.seed,
                metrics=_rounded_metrics(run.metrics),
                random_percentile=_round_optional(
                    random_percentile(
                        getattr(run.metrics, metric),
                        distribution,
                        higher_is_better=HIGHER_IS_BETTER[metric],
                    )
                ),
            )
            for run in baselines.baselines
        ],
        random=RandomSummary(
            p_trade=baselines.random.p_trade,
            n_seeds=len(baselines.random.seeds),
            percentiles={
                name: _rounded_summary(summary)
                for name, summary in baselines.random.percentiles.items()
            },
        ),
    )


def _rounded_card(card: ModelCard) -> ModelCard:
    """Card du §5 avec métriques financières, ML et calibration à 4 décimales (R14)."""
    oos = card.metrics_oos
    ml = oos.ml.model_copy(
        update={
            "auc": _round_optional(oos.ml.auc),
            "log_loss": _round(oos.ml.log_loss, RATIO_DECIMALS),
            "accuracy": _round(oos.ml.accuracy, RATIO_DECIMALS),
            "positive_rate": _round(oos.ml.positive_rate, RATIO_DECIMALS),
        }
    )
    calibration = [
        bin_.model_copy(
            update={
                "p_mean": _round(bin_.p_mean, RATIO_DECIMALS),
                "observed": _round(bin_.observed, RATIO_DECIMALS),
            }
        )
        for bin_ in oos.calibration
    ]
    metrics = oos.model_copy(
        update={"financial": _rounded_metrics(oos.financial), "ml": ml, "calibration": calibration}
    )
    return card.model_copy(update={"metrics_oos": metrics})


def _rounded_promotion(promotion: PromotionResult | None) -> PromotionResult | None:
    if promotion is None:
        return None
    return promotion.model_copy(
        update={
            "random_percentile": _round_optional(promotion.random_percentile),
            "sharpe_common": _round_optional(promotion.sharpe_common),
            "champion_sharpe_common": _round_optional(promotion.champion_sharpe_common),
        }
    )


def build_models(
    registry: Registry | None,
    cards: Mapping[str, ModelCard],
    baselines: BaselinesFile | None,
) -> ModelsFile:
    """`models.json` (R18) : backtests de référence (toutes les baselines avec leur percentile
    random, percentiles de chaque métrique) et, par famille triée, les modèles non supprimés par
    séance décroissante avec statut, promotion et card complète. Toujours produit (Q13).

    `cards` doit contenir la card de chaque modèle non supprimé (`ValueError` sinon : la
    lecture des sources le garantit, R13)."""
    families = []
    for name, family in sorted(registry.families.items()) if registry is not None else []:
        live = sorted(
            (m for m in family.models if not m.deleted),
            key=lambda m: (m.session, m.model_id),
            reverse=True,
        )
        missing = [m.model_id for m in live if m.model_id not in cards]
        if missing:
            raise ValueError(f"model card absente pour {missing}")
        families.append(
            ExportFamily(
                family=name,
                champion=family.champion,
                models=[
                    ExportModel(
                        status=m.status,
                        promotion=_rounded_promotion(m.promotion),
                        card=_rounded_card(cards[m.model_id]),
                    )
                    for m in live
                ],
            )
        )
    return ModelsFile(
        schema_version=1,
        ranking_metric=DEFAULT_RANKING_METRIC,
        reference=_reference(baselines) if baselines is not None else None,
        families=families,
    )


# --- Leaderboard, KPI et signaux enrichis (M3 : R16) -------------------------------------------


def _leaderboard(
    infos: Sequence[StrategyInfo], portfolios: Mapping[str, PortfolioFile]
) -> list[tuple[LeaderboardRow, float | None]]:
    """Une ligne par stratégie exportée, dans l'ordre de `infos` (par `strategy_id`), avec son
    `return_30d` non arrondi (départage du KPI)."""
    rows = []
    for info in infos:
        curve = portfolios[info.strategy_id].equity_curve
        raw = return_30d(curve)
        rows.append(
            (
                LeaderboardRow(
                    strategy_id=info.strategy_id,
                    kind=info.kind,
                    equity=_round(curve[-1][1], MONEY_DECIMALS) if curve else None,
                    return_30d=_round_optional(raw),
                    sharpe_oos=_round_optional(info.sharpe_oos),
                    random_percentile=_round_optional(info.random_percentile),
                ),
                raw,
            )
        )
    return rows


def _best_strategy_30d(rows: Sequence[tuple[LeaderboardRow, float | None]]) -> str | None:
    """Plus grand `return_30d`, baselines comprises ; égalité : plus petit `strategy_id`."""
    known = [(raw, row.strategy_id) for row, raw in rows if raw is not None]
    if not known:
        return None
    return min(known, key=lambda item: (-item[0], item[1]))[1]


def enrich_signals(
    latest: SignalsFile | None,
    cards: Mapping[str, ModelCard],
    baselines: BaselinesFile | None,
) -> list[ExportSignal]:
    """Signaux de `latest.json` dans leur ordre, enrichis du Sharpe OOS de leur auteur (P8) :
    card de `model_id` pour un signal de modèle (`None` si la card a été supprimée), Sharpe de
    référence de `baselines.json` pour une baseline (Q14). Ratios arrondis à 4 décimales."""
    if latest is None:
        return []
    reference = (
        {run.strategy_id: run.metrics.sharpe for run in baselines.baselines} if baselines else {}
    )
    enriched = []
    for signal in latest.signals:
        if signal.model_id is not None:
            card = cards.get(signal.model_id)
            sharpe = card.metrics_oos.financial.sharpe if card is not None else None
        else:
            sharpe = reference.get(signal.strategy_id)
        explanation = (
            None
            if signal.explanation is None
            else [
                item.model_copy(update={"contribution": _round(item.contribution, RATIO_DECIMALS)})
                for item in signal.explanation
            ]
        )
        enriched.append(
            ExportSignal(
                strategy_id=signal.strategy_id,
                symbol=signal.symbol,
                action=signal.action,
                confidence=_round_optional(signal.confidence),
                target_weight=_round(signal.target_weight, RATIO_DECIMALS),
                horizon_days=signal.horizon_days,
                model_id=signal.model_id,
                explanation=explanation,
                sharpe_oos=_round_optional(sharpe),
            )
        )
    return enriched
