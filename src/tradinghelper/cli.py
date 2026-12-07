"""CLI `th` : une commande par étape du pipeline."""

from __future__ import annotations

import os
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Literal

import typer

# Typer embarque sa copie de Click ; son Context de base n'a pas d'alias public.
from typer._click import Context as _ClickContext
from typer.core import TyperGroup

from tradinghelper import __version__
from tradinghelper.backtest.reference import ReferenceError, default_period, run_reference
from tradinghelper.backtest.state import PortfolioState
from tradinghelper.backtest.walk_forward import WalkForwardError
from tradinghelper.config import (
    AppConfig,
    ConfigError,
    StrategyEntry,
    find_repo_root,
    load_config,
    universe_targets,
)
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.data.ingest import IngestOutcome, IngestRequest
from tradinghelper.data.ingest import ingest as run_ingest
from tradinghelper.data.market import MarketData, MarketDataError
from tradinghelper.data.source import PriceSource, YFinanceSource
from tradinghelper.data.storage import (
    PortfolioFileError,
    RunReportError,
    SignalsFileError,
    append_run_report_entry,
    atomic_write_json,
    baselines_path,
    data_dir,
    dated_files,
    dumps_portfolio,
    dumps_signals,
    latest_signals_path,
    load_market_data,
    portfolio_path,
    prices_data_hash,
    read_portfolio,
    read_run_reports,
    read_signals,
    run_report_path,
    signals_dir,
    signals_path,
    update_run_report,
    write_text_if_changed,
)
from tradinghelper.data.validate import ValidateOutcome, ValidateRequest
from tradinghelper.data.validate import validate as run_validate
from tradinghelper.export.dashboard import (
    ExportOutcome,
    ExportSourceError,
    ExportTargetError,
    resolve_git_sha,
)
from tradinghelper.export.dashboard import export as run_export
from tradinghelper.features.builder import build_arrays
from tradinghelper.models.dataset import FeatureCache
from tradinghelper.models.errors import ModelLoadError, TrainingError
from tradinghelper.models.promote import (
    Candidate,
    apply_promotion,
    evaluate_candidate,
    mark_deleted,
    select_deletions,
)
from tradinghelper.models.registry import (
    REGISTRY_FILE,
    RegistryError,
    delete_models,
    models_dir,
    read_model,
    read_registry,
    write_model,
    write_registry,
)
from tradinghelper.models.train import TrainingResult, train_family
from tradinghelper.orchestration.commit_message import PREFIX, CommitKind, build_commit_message
from tradinghelper.portfolio.paper import StrategyRun, advance, check_inception, held_symbols
from tradinghelper.portfolio.signals import latest_source, merge_signals, signals_for
from tradinghelper.schemas import (
    BaselinesFile,
    ModelCard,
    PaperRun,
    PaperStrategyResult,
    PromotionResult,
    Registry,
    SignalsFile,
    ValidateViolation,
    write_json_schemas,
)
from tradinghelper.strategies import StrategyConfigError
from tradinghelper.strategies import build as build_strategy
from tradinghelper.strategies.base import Strategy
from tradinghelper.strategies.registry import BuildContext, resolve_ml_entry

# Commandes qui n'ont pas besoin d'une config valide.
CONFIG_EXEMPT_COMMANDS: frozenset[str] = frozenset({"schemas", "commit-message"})

HELP_FLAGS = frozenset({"--help", "-h"})

CONFIG_ERROR_EXIT_CODE = 2
USAGE_ERROR_EXIT_CODE = 2  # arguments invalides (F01 R13, R14)

_RAW_ARGS_KEY = "tradinghelper.raw_args"


class _Group(TyperGroup):
    """Conserve les arguments bruts : Click les consomme avant d'appeler le callback racine,
    qui doit pourtant savoir si `th <commande> --help` a été demandé."""

    def parse_args(self, ctx: _ClickContext, args: list[str]) -> list[str]:
        ctx.meta[_RAW_ARGS_KEY] = tuple(args)
        return super().parse_args(ctx, args)


app = typer.Typer(cls=_Group, no_args_is_help=True)


def _help_requested(ctx: typer.Context) -> bool:
    raw_args: tuple[str, ...] = ctx.meta.get(_RAW_ARGS_KEY, ())
    return not HELP_FLAGS.isdisjoint(raw_args)


@app.callback()
def main(ctx: typer.Context) -> None:
    """TradingHelper — pipeline de données et de stratégies."""
    if ctx.resilient_parsing or _help_requested(ctx):
        return
    if ctx.invoked_subcommand in CONFIG_EXEMPT_COMMANDS:
        return
    try:
        ctx.obj = load_config()
    except ConfigError as err:
        typer.echo(f"Erreur de configuration : {err}", err=True)
        raise typer.Exit(code=CONFIG_ERROR_EXIT_CODE) from None


@app.command()
def version() -> None:
    """Affiche la version du package."""
    typer.echo(f"tradinghelper {__version__}")


@app.command()
def schemas(
    out_dir: Annotated[
        Path | None,
        typer.Option(help="Dossier de sortie (défaut : schemas/ à la racine du dépôt)."),
    ] = None,
) -> None:
    """Génère les JSON Schemas des contrats de données depuis `schemas.py`."""
    target = out_dir if out_dir is not None else find_repo_root() / "schemas"
    for path in write_json_schemas(target):
        typer.echo(f"écrit : {path.as_posix()}")


# --- th ingest (F01) ---------------------------------------------------------------------------
# Points d'injection, remplacés dans les tests (R16) : aucun réseau, aucune attente réelle.


def _make_source() -> PriceSource:
    return YFinanceSource()


def _now() -> datetime:
    return datetime.now(UTC)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _usage_error(message: str) -> typer.Exit:
    typer.echo(f"Erreur : {message}", err=True)
    return typer.Exit(code=USAGE_ERROR_EXIT_CODE)


def _parse_symbols(config: AppConfig, symbols: str | None) -> tuple[str, ...] | None:
    """`--symbols A,B` : symboles de l'univers ou benchmark (F01 R13, F02 R5) ; sinon code 2."""
    if symbols is None:
        return None
    known = [symbol for symbol, _ in universe_targets(config.universe)]
    parts = [part.strip().upper() for part in symbols.split(",") if part.strip()]
    if not parts:
        raise _usage_error("--symbols ne contient aucun symbole")
    unknown = [part for part in parts if part not in known]
    if unknown:
        raise _usage_error(
            f"symbole(s) hors univers et hors benchmark : {', '.join(unknown)} "
            f"(connus : {', '.join(known)})"
        )
    return tuple(dict.fromkeys(parts))


def _parse_request(
    config: AppConfig, symbols: str | None, full: bool, start: str | None, today: date
) -> IngestRequest:
    """Valide les options de `th ingest` avant tout appel réseau (R13) ; sinon code 2."""
    selected = _parse_symbols(config, symbols)
    start_date: date | None = None
    if start is not None:
        if not full:
            raise _usage_error("--start n'a de sens qu'avec --full")
        try:
            start_date = date.fromisoformat(start)
        except ValueError:
            raise _usage_error(f"date --start invalide : {start!r} (attendu AAAA-MM-JJ)") from None
        if start_date > today:
            raise _usage_error(f"date --start {start_date.isoformat()} dans le futur")
    return IngestRequest(symbols=selected, full=full, start=start_date)


def _summary(outcome: IngestOutcome) -> list[str]:
    counts = {"ok": 0, "unchanged": 0, "failed": 0}
    for ticker in outcome.run.tickers:
        counts[ticker.status] += 1
    lines = [
        f"Séance {outcome.session.isoformat()} : {counts['ok']} mis à jour, "
        f"{counts['unchanged']} inchangés, {counts['failed']} en échec."
    ]
    lines += [f"  - {t.symbol} : {t.error}" for t in outcome.run.tickers if t.status == "failed"]
    rewritten = [t.symbol for t in outcome.run.tickers if t.history_rewritten]
    if rewritten:
        lines.append(f"Historique réécrit : {', '.join(rewritten)}")
    if outcome.run.warnings:
        lines.append(f"{len(outcome.run.warnings)} barre(s) écartée(s) ou signalée(s).")
    return lines


@app.command()
def ingest(
    ctx: typer.Context,
    symbols: Annotated[
        str | None,
        typer.Option(
            help="Symboles à traiter, séparés par des virgules (défaut : tout l'univers)."
        ),
    ] = None,
    full: Annotated[
        bool,
        typer.Option(
            "--full",
            help="Re-télécharge tout l'historique et REMPLACE le fichier depuis --start "
            "(un --start postérieur au début actuel tronque l'historique).",
        ),
    ] = False,
    start: Annotated[
        str | None,
        typer.Option(
            help="Début du backfill AAAA-MM-JJ (avec --full ; défaut : start de l'univers)."
        ),
    ] = None,
) -> None:
    """Télécharge les cours journaliers (yfinance) dans data/raw/prices/ et écrit le rapport."""
    config: AppConfig = ctx.obj
    started = _now()
    request = _parse_request(config, symbols, full, start, started.date())
    data_root = data_dir()
    outcome = run_ingest(
        config.universe,
        request,
        source=_make_source(),
        calendar=NyseCalendar(),
        now=_now,
        sleep=_sleep,
        data_root=data_root,
    )
    for line in _summary(outcome):
        typer.echo(line)
    if outcome.should_report:
        report = run_report_path(data_root, outcome.session)
        try:
            update_run_report(report, outcome.session, outcome.run)
        except RunReportError as err:
            # Les prix sont déjà écrits ; le rapport existant n'est jamais écrasé (P7).
            typer.echo(f"Erreur : rapport de run non écrit : {err}", err=True)
        else:
            typer.echo(f"Rapport : {report.as_posix()}")
    else:
        typer.echo("Rien à signaler : aucun rapport écrit.")
    raise typer.Exit(code=outcome.run.exit_code)


# --- th validate (F02) -------------------------------------------------------------------------


def _validate_summary(outcome: ValidateOutcome) -> list[str]:
    run = outcome.run
    lines = [
        f"Séance {outcome.session.isoformat()} : {run.files_checked} fichier(s) vérifié(s), "
        f"{len(run.violations)} violation(s), {len(run.warnings)} avertissement(s)."
    ]
    counts = Counter(w.rule for w in run.warnings)
    if counts:
        lines.append(
            "Avertissements : " + ", ".join(f"{rule}: {n}" for rule, n in sorted(counts.items()))
        )
    return lines


def _violation_line(violation: ValidateViolation) -> str:
    day = violation.date.isoformat() if violation.date is not None else "-"
    return f"{violation.symbol} {day} {violation.rule}: {violation.detail}"


@app.command()
def validate(
    ctx: typer.Context,
    symbols: Annotated[
        str | None,
        typer.Option(
            help="Symboles à valider, séparés par des virgules (défaut : tous les fichiers, "
            "y compris hors univers ; avec cette option, les fichiers non listés sont ignorés)."
        ),
    ] = None,
    all_history: Annotated[
        bool,
        typer.Option(
            "--all-history",
            help="Avertissements sur tout l'historique (défaut : les 10 dernières séances).",
        ),
    ] = False,
) -> None:
    """Valide les fichiers de prix de data/raw/prices/ (lecture seule).

    Code 1 si une règle bloquante est violée, 0 sinon (avertissements compris), 2 en cas
    d'erreur de configuration ou d'arguments.
    """
    config: AppConfig = ctx.obj
    request = ValidateRequest(symbols=_parse_symbols(config, symbols), all_history=all_history)
    data_root = data_dir()
    outcome = run_validate(
        config.universe, request, calendar=NyseCalendar(), now=_now, data_root=data_root
    )
    for violation in outcome.run.violations:
        typer.echo(_violation_line(violation), err=True)
    for line in _validate_summary(outcome):
        typer.echo(line)
    # R7 : rapport écrit s'il existe déjà pour S (le daily l'a ouvert) ou s'il y a une violation ;
    # sinon (jour férié, 2e run) rien n'est écrit, pour ne pas créer de commit. Toujours avant
    # la sortie, y compris en code 1 (téléversé par F10 R4).
    report = run_report_path(data_root, outcome.session)
    if report.exists() or outcome.has_violations:
        try:
            append_run_report_entry(report, outcome.session, "validate", outcome.run)
        except RunReportError as err:
            # Rapport existant jamais écrasé (P7) ; code de sortie de la validation inchangé.
            typer.echo(f"Erreur : rapport de run non écrit : {err}", err=True)
        else:
            typer.echo(f"Rapport : {report.as_posix()}")
    else:
        typer.echo("Rien à signaler : aucun rapport écrit.")
    raise typer.Exit(code=outcome.run.exit_code)


# --- th export (F08) ---------------------------------------------------------------------------

DEFAULT_EXPORT_DIR = Path("dashboard") / "public" / "data"


def _git_sha() -> str | None:
    """Point d'injection (tests) : SHA git journalisé dans le manifest (R11)."""
    return resolve_git_sha(os.environ, find_repo_root())


def _kilobytes(size: int) -> str:
    return f"{size / 1024:.1f} Ko"


def _export_summary(outcome: ExportOutcome) -> list[str]:
    total = sum(outcome.sizes.values())
    biggest = max(outcome.sizes, key=lambda path: outcome.sizes[path])
    as_of = outcome.data_as_of.isoformat() if outcome.data_as_of else "aucune donnée de prix"
    return [
        f"Export : {len(outcome.sizes)} fichier(s), {_kilobytes(total)} dans "
        f"{outcome.out.as_posix()}",
        f"Plus gros fichier : {biggest} ({_kilobytes(outcome.sizes[biggest])})",
        f"Données à jour au : {as_of}",
    ]


@app.command()
def export(
    ctx: typer.Context,
    out: Annotated[
        Path | None,
        typer.Option(
            help="Dossier de sortie, reconstruit entièrement "
            "(défaut : dashboard/public/data à la racine du dépôt)."
        ),
    ] = None,
) -> None:
    """Exporte les données pour le dashboard (JSON minifiés, contrat §7).

    Lecture seule sur data/ (prix, rapports de run, signaux, portefeuilles, baselines) et sur
    le registre de modèles (TH_MODELS_DIR). Code 1 si un fichier source est illisible ou hors
    contrat (rien n'est écrit), 2 en cas d'erreur de configuration ou d'un dossier de sortie
    refusé.
    """
    config: AppConfig = ctx.obj
    repo_root = find_repo_root()
    target = out if out is not None else repo_root / DEFAULT_EXPORT_DIR
    try:
        outcome = run_export(
            config.universe,
            config.strategies,
            config.backtest,
            data_root=data_dir(),
            models_root=models_dir(),
            out=target,
            repo_root=repo_root,
            calendar=NyseCalendar(),
            now=_now,
            git_sha=_git_sha(),
        )
    except ExportTargetError as err:
        raise _usage_error(f"dossier de sortie refusé : {err}") from None
    except ExportSourceError as err:
        for problem in err.problems:
            typer.echo(str(problem), err=True)
        typer.echo(
            f"Export annulé : {len(err.problems)} source(s) invalide(s), aucun fichier écrit.",
            err=True,
        )
        raise typer.Exit(code=1) from None
    for line in _export_summary(outcome):
        typer.echo(line)


# --- th commit-message (F10) -------------------------------------------------------------------


def _parse_since(value: str) -> datetime:
    """`--since` : horodatage ISO-8601 avec fuseau (`Z` accepté), converti en UTC ; sinon code 2."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _usage_error(f"--since invalide : {value!r} (ISO-8601 attendu)") from None
    if parsed.tzinfo is None:
        raise _usage_error(f"--since sans fuseau horaire : {value!r} (ex. 2026-11-24T22:30:00Z)")
    return parsed.astimezone(UTC)


def _parse_kind(value: str) -> CommitKind:
    for kind in PREFIX:
        if kind == value:
            return kind
    raise _usage_error(f"--kind inconnu : {value!r} (attendu : {', '.join(PREFIX)})")


@app.command("commit-message")
def commit_message(
    kind: Annotated[str, typer.Option(help="Type de commit : daily, backfill ou model.")],
    since: Annotated[
        str,
        typer.Option(help="Début du run (T0), ISO-8601 avec fuseau, ex. 2026-11-24T22:30:00Z."),
    ],
) -> None:
    """Affiche le message de commit des données du run démarré à --since (F10 R5).

    Journalise les réécritures d'historique des exécutions `th ingest` démarrées depuis T0
    (P5). Ligne vide pour daily et backfill si aucune ingestion n'a écrit depuis T0 (rien à
    publier). Lecture seule, sans réseau ni configuration. Code 1 si un rapport de run est
    illisible ou hors contrat, 2 si un argument est invalide.
    """
    commit_kind = _parse_kind(kind)
    started = _parse_since(since)
    try:
        reports = read_run_reports(data_dir() / "runs")
    except RunReportError as err:
        typer.echo(f"Rapport de run invalide : {err}", err=True)
        raise typer.Exit(code=1) from None
    session = NyseCalendar().last_closed_session(_now())
    typer.echo(build_commit_message(commit_kind, reports, since=started, fallback_session=session))


# --- th backtest random (F05) ------------------------------------------------------------------

backtest_app = typer.Typer(no_args_is_help=True, help="Backtests de référence des baselines (F05).")
app.add_typer(backtest_app, name="backtest")


def _parse_date(option: str, value: str | None) -> date | None:
    """Date ISO `YYYY-MM-DD` d'une option, `None` si absente ; sinon code 2."""
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _usage_error(f"{option} invalide : {value!r} (YYYY-MM-DD attendu)") from None


def _percent(value: float | None) -> str:
    return "n/d" if value is None else f"{value * 100:.2f} %"


def _ratio(value: float | None) -> str:
    return "n/d" if value is None else f"{value:.2f}"


def _reference_summary(file: BaselinesFile, path: Path) -> list[str]:
    start, end = file.period
    lines = [f"Période : {start.isoformat()} -> {end.isoformat()}"]
    for run in file.baselines:
        lines.append(
            f"{run.strategy_id} : CAGR {_percent(run.metrics.cagr)}, "
            f"Sharpe {_ratio(run.metrics.sharpe)}"
        )
    cagr = file.random.percentiles["cagr"]
    sharpe = file.random.percentiles["sharpe"]
    lines += [
        f"Random traders ({len(file.random.seeds)} seeds, p_trade {file.random.p_trade}) : "
        f"CAGR médian {_percent(cagr.p50)} [P5 {_percent(cagr.p5)}, P95 {_percent(cagr.p95)}], "
        f"Sharpe médian {_ratio(sharpe.p50)}",
        f"Écrit : {path.as_posix()}",
    ]
    return lines


@backtest_app.command("random")
def backtest_random(
    ctx: typer.Context,
    n: Annotated[int, typer.Option("--n", help="Nombre de random traders (seeds 0..N-1).")] = 100,
    p_trade: Annotated[
        float, typer.Option("--p-trade", help="Probabilité de tirage par ticker et par séance.")
    ] = 0.1,
    start: Annotated[
        str | None,
        typer.Option(help="Début (YYYY-MM-DD) ; défaut : première séance de test du walk-forward."),
    ] = None,
    end: Annotated[
        str | None, typer.Option(help="Fin (YYYY-MM-DD) ; défaut : dernière date des données.")
    ] = None,
) -> None:
    """Simule les baselines et N random traders ; écrit data/backtests/baselines.json.

    Période par défaut : `train_years` ans après le début des données jusqu'à la dernière date
    (même période que le walk-forward de F06). Lecture seule sur les prix ; n'écrit que ce
    fichier, une fois tous les runs terminés. Code 1 si les données sont inutilisables ou si un
    run échoue (fichier existant inchangé), 2 si un argument ou la config est invalide.
    """
    config: AppConfig = ctx.obj
    if n < 1:
        raise _usage_error(f"--n doit valoir au moins 1 (reçu {n})")
    if not 0 < p_trade <= 1:
        raise _usage_error(f"--p-trade doit être dans ]0, 1] (reçu {p_trade})")
    first, last = _parse_date("--start", start), _parse_date("--end", end)
    if first is not None and last is not None and first > last:
        raise _usage_error(f"--start {first.isoformat()} postérieur à --end {last.isoformat()}")
    calendar = NyseCalendar()
    root = data_dir()
    try:
        market = load_market_data(
            root, config.universe, calendar=calendar,
            last_session=calendar.last_closed_session(_now()),
        )  # fmt: skip
    except MarketDataError as err:
        for problem in err.problems:
            typer.echo(_violation_line(problem), err=True)
        typer.echo("Backtest annulé : données de marché inutilisables, rien n'est écrit.", err=True)
        raise typer.Exit(code=1) from None
    try:
        if first is None:
            first, default_end = default_period(market, config.backtest, calendar)
        else:
            default_end = market.last_date or first
        file = run_reference(
            market, config.strategies.strategies, config.backtest,
            start=first, end=last if last is not None else default_end, n=n, p_trade=p_trade,
            calendar=calendar, generated_at=_now().replace(microsecond=0), git_sha=_git_sha(),
            data_hash=prices_data_hash(root, market.symbols),
        )  # fmt: skip
    except (ReferenceError, StrategyConfigError) as err:
        raise _usage_error(str(err)) from None
    except Exception as err:  # tout échec de run : code 1, aucune écriture (R15)
        typer.echo(f"Backtest annulé : un run a échoué : {err}", err=True)
        raise typer.Exit(code=1) from None
    path = baselines_path(root)
    atomic_write_json(path, file.model_dump(mode="json"))
    for line in _reference_summary(file, path):
        typer.echo(line)


# --- th train (F06) ----------------------------------------------------------------------------

ML_TYPE = "ml_classifier"


def _ml_entries(config: AppConfig, family: str | None) -> list[StrategyEntry]:
    """Entrées actives de type `ml_classifier`, triées par `id` (= famille, R11) ; avec
    `--family`, la seule entrée de cette famille. Code 2 si aucune ne convient ; les `params`
    de toutes les entrées retenues sont validés avant tout chargement (R15)."""
    active = sorted(
        (e for e in config.strategies.strategies if e.active and e.type == ML_TYPE),
        key=lambda e: e.id,
    )
    if family is not None:
        active = [e for e in active if e.id == family]
        if not active:
            raise _usage_error(
                f"--family {family} : famille inconnue ou inactive (aucune entrée active de "
                f"type {ML_TYPE} d'id {family!r} dans config/strategies.yaml)"
            )
    elif not active:
        raise _usage_error(f"aucune entrée active de type {ML_TYPE} dans config/strategies.yaml")
    try:
        for entry in active:
            resolve_ml_entry(entry)
    except StrategyConfigError as err:
        raise _usage_error(str(err)) from None
    return active


def _train_summary(result: TrainingResult, outcome: str) -> list[str]:
    card = result.card
    start, end = card.oos_period
    metrics = card.metrics_oos
    state = "écrit (candidate)" if outcome == "written" else "inchangé"
    auc = "n/d" if metrics.ml.auc is None else f"{metrics.ml.auc:.4f}"
    return [
        f"{card.family} : {card.model_id} {state}",
        f"  OOS {start.isoformat()} -> {end.isoformat()} ({len(card.segments)} segments) : "
        f"CAGR {_percent(metrics.financial.cagr)}, Sharpe {_ratio(metrics.financial.sharpe)}, "
        f"AUC {auc}, {metrics.ml.n_predictions} prédictions",
        f"  Modèle final : {card.train_period[0].isoformat()} -> "
        f"{card.train_period[1].isoformat()}, {card.n_iter} itérations",
    ]


@app.command()
def train(
    ctx: typer.Context,
    family: Annotated[
        str | None,
        typer.Option(help="Famille à entraîner (id de l'entrée) ; défaut : toutes les actives."),
    ] = None,
) -> None:
    """Entraîne les familles ML (walk-forward, métriques OOS, modèle final) ; écrit chaque
    modèle dans models/registry/ (ou $TH_MODELS_DIR) en statut candidate.

    Lecture seule sur les prix ; n'écrit que le registre de modèles. Code 1 si les données sont
    inutilisables, si un entraînement échoue, si un modèle dépasse 2 Mo ou si son identifiant
    existe avec un autre contenu (familles précédentes déjà écrites) ; 2 si la famille est
    inconnue ou inactive, ou si la config est invalide.
    """
    config: AppConfig = ctx.obj
    entries = _ml_entries(config, family)
    calendar = NyseCalendar()
    root = data_dir()
    try:
        market = load_market_data(
            root, config.universe, calendar=calendar,
            last_session=calendar.last_closed_session(_now()),
        )  # fmt: skip
    except MarketDataError as err:
        for problem in err.problems:
            typer.echo(_violation_line(problem), err=True)
        typer.echo("Entraînement annulé : données de marché inutilisables, rien n'est écrit.",
                   err=True)  # fmt: skip
        raise typer.Exit(code=1) from None
    last = market.last_date
    if last is None:
        typer.echo("Entraînement annulé : aucune donnée de marché.", err=True)
        raise typer.Exit(code=1)
    cache = FeatureCache.from_arrays(build_arrays(market, last), last)
    created_at = _now().replace(microsecond=0)
    git_sha = _git_sha()
    data_hash = prices_data_hash(root, market.symbols)
    registry_root = models_dir()
    for entry in entries:
        try:
            result = train_family(
                entry, market, cache, config.backtest, calendar=calendar,
                created_at=created_at, git_sha=git_sha, data_hash=data_hash,
            )  # fmt: skip
            outcome = write_model(registry_root, result)
        except (TrainingError, RegistryError, ReferenceError, WalkForwardError) as err:
            typer.echo(f"Entraînement de {entry.id} annulé : {err}", err=True)
            raise typer.Exit(code=1) from None
        for line in _train_summary(result, outcome):
            typer.echo(line)
    typer.echo(f"Registre : {registry_root.as_posix()}")


# --- th promote (F06) --------------------------------------------------------------------------


class _PromoteError(Exception):
    """Échec de `th promote` (code 1) : registre, `baselines.json` ou modèle inutilisable."""


def _read_baselines(path: Path) -> BaselinesFile:
    try:
        return BaselinesFile.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        raise _PromoteError(
            f"{path.as_posix()} absent : lancer `th backtest random` avant `th promote` (R7)"
        ) from None
    except (OSError, ValueError) as err:
        raise _PromoteError(f"{path.as_posix()} illisible ou non conforme : {err}") from None


def _check_baselines(baselines: BaselinesFile, card: ModelCard) -> None:
    """R7 : `baselines.json` et la card du candidat portent la même période, les mêmes
    données et la même config (ADR 0003)."""
    mismatches = [
        name
        for name, ours, theirs in (
            ("period", baselines.period, card.oos_period),
            ("data_hash", baselines.data_hash, card.data_hash),
            ("config", baselines.config, card.backtest_config),
        )
        if ours != theirs
    ]
    if mismatches:
        raise _PromoteError(
            f"{card.model_id} : baselines.json incohérent avec la model card "
            f"({', '.join(mismatches)} différent(s)) : relancer `th backtest random` sur les "
            "mêmes données (R7)"
        )


def _promotion_summary(
    family: str, model_id: str, previous: str | None, result: PromotionResult
) -> list[str]:
    if result.promoted:
        origin = "premier champion" if previous is None else f"remplace {previous}"
        head = f"{family} : {model_id} promu champion ({origin})"
    else:
        head = (
            f"{family} : {model_id} non promu "
            f"(conditions non remplies : {', '.join(result.failed)})"
        )
    percentile = "n/d" if result.random_percentile is None else f"{result.random_percentile:.3f}"
    return [
        head,
        f"  random percentile {percentile} ; Sharpe sur la période commune "
        f"{_ratio(result.sharpe_common)} vs champion {_ratio(result.champion_sharpe_common)}"
        + (" (rafraîchissement)" if result.refresh else ""),
    ]


def _promote_family(
    root: Path, registry: Registry, family: str, baselines: BaselinesFile
) -> tuple[Registry, list[str]]:
    """Évalue le dernier modèle de `family` s'il est un candidat non évalué (R5, R7) et applique
    les transitions (R8) puis la rétention (R10) au registre en mémoire."""
    entry = registry.families.get(family)
    alive = [] if entry is None else [m for m in entry.models if not m.deleted]
    if entry is None or not alive:
        raise _PromoteError(f"{family} : aucun modèle dans le registre (lancer `th train`)")
    latest = max(alive, key=lambda m: (m.session, m.model_id))
    lines: list[str]
    if latest.status != "candidate" or latest.promotion is not None:
        lines = [f"{family} : rien à évaluer (dernier modèle {latest.model_id} déjà évalué)"]
    else:
        try:
            card, equity, _ = read_model(root, latest.model_id)
            champion = None
            if entry.champion is not None:
                champion_card, champion_equity, _ = read_model(root, entry.champion)
                champion = Candidate(champion_card, champion_equity)
        except RegistryError as err:
            raise _PromoteError(str(err)) from None
        _check_baselines(baselines, card)
        # Seul le Sharpe sert à la comparaison : pas de benchmark (bêta, alpha inutiles).
        result = evaluate_candidate(
            Candidate(card, equity), champion, baselines, {},
            rf=card.backtest_config.risk_free_rate,
        )  # fmt: skip
        registry = apply_promotion(registry, family, latest.model_id, result)
        lines = _promotion_summary(family, latest.model_id, entry.champion, result)
    deletions = select_deletions(registry, family)
    if deletions:
        registry = mark_deleted(registry, family, deletions)
    return registry, lines


@app.command()
def promote(
    ctx: typer.Context,
    family: Annotated[
        str | None,
        typer.Option(help="Famille à évaluer (id de l'entrée) ; défaut : toutes les actives."),
    ] = None,
) -> None:
    """Évalue le dernier candidat de chaque famille ML et le promeut champion s'il bat le
    champion, les random traders (percentile >= 0,75) et buy & hold.

    Lit models/registry/ (ou $TH_MODELS_DIR) et data/backtests/baselines.json (même période,
    mêmes données et même config que le candidat) ; réécrit registry.json puis supprime les
    dossiers au-delà des 5 modèles les plus récents (champion conservé). Code 0 promu ou non ;
    1 si le registre ou baselines.json est absent, illisible ou incohérent, ou si une famille
    n'a aucun modèle (rien n'est écrit) ; 2 si la famille est inconnue ou inactive.
    """
    config: AppConfig = ctx.obj
    entries = _ml_entries(config, family)
    root = models_dir()
    try:
        if not (root / REGISTRY_FILE).exists():
            raise _PromoteError(
                f"{(root / REGISTRY_FILE).as_posix()} absent : lancer `th train` avant `th promote`"
            )
        try:
            registry = read_registry(root)
        except RegistryError as err:
            raise _PromoteError(str(err)) from None
        baselines = _read_baselines(baselines_path(data_dir()))
        original = registry
        lines: list[str] = []
        for entry in entries:
            registry, family_lines = _promote_family(root, registry, entry.id, baselines)
            lines += family_lines
    except _PromoteError as err:
        typer.echo(f"Promotion annulée : {err} ; registre inchangé.", err=True)
        raise typer.Exit(code=1) from None
    if registry != original:
        write_registry(root, registry)  # avant toute suppression de dossier (R10)
    pending = [
        model.model_id
        for name in sorted(registry.families)
        for model in registry.families[name].models
        if model.deleted and (root / model.model_id).exists()
    ]
    try:
        delete_models(root, pending)
    except OSError as err:
        typer.echo(f"Suppression des anciens modèles interrompue : {err} (reprise à la relance).",
                   err=True)  # fmt: skip
        raise typer.Exit(code=1) from None
    for line in lines:
        typer.echo(line)
    if pending:
        typer.echo(f"Rétention : {len(pending)} dossier(s) supprimé(s)")
    typer.echo(f"Registre : {root.as_posix()}")


# --- th paper (F07) ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _PaperInputs:
    """Ce que `th paper` a chargé et construit avant toute avancée (étapes 1 à 4 du plan)."""

    signal_date: date
    market: MarketData
    entries: list[StrategyEntry]
    states: dict[str, PortfolioState | None]
    strategies: dict[str, Strategy]
    failures: dict[str, str]


def _paper_config_error(err: StrategyConfigError) -> typer.Exit:
    typer.echo(f"Erreur de configuration : {err} ; rien n'est écrit.", err=True)
    return typer.Exit(code=CONFIG_ERROR_EXIT_CODE)


def _paper_inputs(
    config: AppConfig, root: Path, calendar: NyseCalendar, session: date
) -> _PaperInputs:
    """Étapes 1 à 4 (R1 à R3, R8) : portefeuilles des entrées actives (triées par `id`), données
    de marché (symboles détenus hors univers compris), `D`, `inception` des nouvelles entrées,
    stratégies construites. Code 2 sans écriture si la config est invalide ; un portefeuille
    illisible ou un champion inchargeable met seulement sa stratégie en échec (R13)."""
    entries = sorted((e for e in config.strategies.strategies if e.active), key=lambda e: e.id)
    states: dict[str, PortfolioState | None] = {}
    failures: dict[str, str] = {}
    for entry in entries:
        try:
            states[entry.id] = read_portfolio(portfolio_path(root, entry.id))
        except PortfolioFileError as err:
            failures[entry.id] = f"{type(err).__name__}: {err}"
    known = {t.symbol for t in config.universe.tickers} | {config.universe.benchmark}
    extra = held_symbols(s for s in states.values() if s is not None) - known
    market = load_market_data(
        root, config.universe, calendar=calendar,
        last_session=session, extra_symbols=tuple(sorted(extra)),
    )  # fmt: skip
    signal_date = market.last_date
    if signal_date is None:
        raise MarketDataError([])
    pending = [e for e in entries if e.id not in failures and states.get(e.id) is None]
    ml = [e for e in entries if e.type == ML_TYPE]
    try:
        for entry in pending:
            check_inception(entry, signal_date, calendar)
        for entry in ml:
            resolve_ml_entry(entry)  # paramètres validés avant de construire le cache
    except StrategyConfigError as err:
        raise _paper_config_error(err) from None
    context = BuildContext.for_data(market, models_dir()) if ml else None
    strategies: dict[str, Strategy] = {}
    for entry in entries:
        if entry.id in failures:
            continue
        try:
            strategies[entry.id] = build_strategy(entry, context)
        except StrategyConfigError as err:
            raise _paper_config_error(err) from None
        except ModelLoadError as err:
            failures[entry.id] = f"{type(err).__name__}: {err}"
    return _PaperInputs(signal_date, market, entries, states, strategies, failures)


def _failed_run(entry: StrategyEntry, error: str) -> StrategyRun:
    return StrategyRun(entry.id, "failed", None, False, 0, None, None, error)


def _write_paper(
    root: Path,
    signal_date: date,
    runs: list[StrategyRun],
    existing: SignalsFile | None,
    now: datetime,
) -> tuple[bool, bool]:
    """Étapes 6 et 7 (R1, R7, R11, R12) : signaux de `D` fusionnés par stratégie, puis
    `latest.json` (copie du fichier le plus récent), puis chaque portefeuille modifié ; chaque
    fichier n'est écrit que si son contenu change. Les signaux précèdent les portefeuilles :
    après un arrêt entre les deux, la relance refait `D` et retrouve les mêmes signaux.
    Renvoie `(signaux de D écrits, au moins un fichier écrit)`."""
    new = {run.strategy_id: signals_for(run.snapshot) for run in runs if run.snapshot is not None}
    signals_written = False
    if new:
        merged = merge_signals(existing, new, signal_date, now.replace(microsecond=0))
        if merged is not None:
            path = signals_path(root, signal_date)
            signals_written = write_text_if_changed(path, dumps_signals(merged))
    written = signals_written
    source = latest_source(dated_files(signals_dir(root)))
    if source is not None:
        text = source.read_bytes().decode("utf-8")
        written = write_text_if_changed(latest_signals_path(root), text) or written
    for run in runs:
        if run.changed and run.state is not None:
            path = portfolio_path(root, run.strategy_id)
            written = write_text_if_changed(path, dumps_portfolio(run.state.to_file())) or written
    return signals_written, written


def _previous_as_of(root: Path, strategy_id: str) -> date | None:
    """`as_of` du portefeuille existant (inchangé par une stratégie en échec), `None` sinon."""
    try:
        state = read_portfolio(portfolio_path(root, strategy_id))
    except PortfolioFileError:
        return None
    return None if state is None else state.as_of


def _strategy_result(root: Path, run: StrategyRun) -> PaperStrategyResult:
    as_of = run.state.as_of if run.state is not None else _previous_as_of(root, run.strategy_id)
    return PaperStrategyResult(
        strategy_id=run.strategy_id, status=run.status, sessions=run.sessions, as_of=as_of,
        model_id=run.model_id, error=run.error,
    )  # fmt: skip


def _report_paper(
    root: Path,
    session: date,
    started_at: datetime,
    signal_date: date | None,
    signals_written: bool,
    results: list[PaperStrategyResult],
) -> int:
    """Étape 8 (R14) : ajoute l'exécution à la section `paper` du rapport de `S` ; renvoie le
    code de sortie (1 si le rapport existant est illisible : il n'est jamais écrasé)."""
    exit_code: Literal[0, 1] = (
        1 if signal_date is None or any(r.status == "failed" for r in results) else 0
    )
    finished_at = _now()
    entry = PaperRun(
        started_at=started_at, finished_at=finished_at,
        duration_s=max((finished_at - started_at).total_seconds(), 0.0), exit_code=exit_code,
        signal_date=signal_date, signals_written=signals_written, strategies=results,
    )  # fmt: skip
    try:
        append_run_report_entry(run_report_path(root, session), session, "paper", entry)
    except RunReportError as err:
        typer.echo(f"Rapport de run non écrit : {err}", err=True)
        return 1
    return exit_code


@app.command()
def paper(ctx: typer.Context) -> None:
    """Avance le portefeuille fictif de chaque stratégie active jusqu'à la dernière séance des
    données (D) et publie les signaux de la décision prise à D.

    Lit config/, data/raw/prices/, data/portfolios/ et le registre de modèles ($TH_MODELS_DIR) ;
    écrit data/signals/, data/portfolios/ et la section paper du rapport de run. Code 2 si la
    config est invalide (rien n'est écrit) ; 1 si les données de marché sont inutilisables ou
    si une stratégie est en échec (les autres sont traitées) ; 0 sinon.
    """
    config: AppConfig = ctx.obj
    calendar = NyseCalendar()
    root = data_dir()
    started_at = _now()
    session = calendar.last_closed_session(started_at)
    try:
        inputs = _paper_inputs(config, root, calendar, session)
    except MarketDataError as err:
        for problem in err.problems:
            typer.echo(_violation_line(problem), err=True)
        typer.echo("th paper : données de marché inutilisables, aucun portefeuille ni signal "
                   "écrit.", err=True)  # fmt: skip
        error = (
            f"MarketDataError: données de marché inutilisables ({len(err.problems)} problème(s))"
        )
        results = [
            PaperStrategyResult(
                strategy_id=entry.id,
                status="failed",
                sessions=0,
                as_of=_previous_as_of(root, entry.id),
                model_id=None,
                error=error,
            )
            for entry in sorted(
                (e for e in config.strategies.strategies if e.active), key=lambda e: e.id
            )
        ]
        _report_paper(root, session, started_at, None, False, results)
        raise typer.Exit(code=1) from None
    runs: list[StrategyRun] = []
    for entry in inputs.entries:
        failure = inputs.failures.get(entry.id)
        if failure is not None:
            runs.append(_failed_run(entry, failure))
            continue
        runs.append(
            advance(
                entry, inputs.strategies[entry.id], inputs.states[entry.id], inputs.market,
                config.backtest, calendar=calendar, signal_date=inputs.signal_date,
            )
        )  # fmt: skip
    try:
        existing = read_signals(signals_path(root, inputs.signal_date))
    except SignalsFileError as err:
        # Fusion impossible : rien n'est écrit, chaque stratégie est en échec (R13).
        typer.echo(f"th paper : {err} ; aucun portefeuille ni signal écrit.", err=True)
        runs = [_failed_run(entry, f"{type(err).__name__}: {err}") for entry in inputs.entries]
        signals_written = written = False
    else:
        signals_written, written = _write_paper(
            root, inputs.signal_date, runs, existing, started_at
        )
    for run in runs:
        as_of = run.state.as_of if run.state is not None else None
        typer.echo(
            f"{run.strategy_id} : {run.status}, {run.sessions} séance(s), "
            f"as_of {as_of.isoformat() if as_of else '—'}"
        )
        if run.status == "failed":
            typer.echo(f"{run.strategy_id} : en échec : {run.error}", err=True)
    state = "écrits" if signals_written else "inchangés"
    typer.echo(f"Signaux du {inputs.signal_date.isoformat()} : {state}")
    exit_code = 1 if any(run.status == "failed" for run in runs) else 0
    if written or exit_code:
        results = [_strategy_result(root, run) for run in runs]
        exit_code = _report_paper(
            root, session, started_at, inputs.signal_date, signals_written, results
        )
    if exit_code:
        raise typer.Exit(code=exit_code)
