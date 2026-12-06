"""Stockage des données sur disque : effets de bord fichiers isolés ici (CLAUDE.md).

- Écriture atomique : fichier temporaire dans le même dossier puis `os.replace` (F01 R8, P7).
- Sérialisation canonique des prix (contrat §2) : une barre par ligne, déterministe octet pour
  octet, pour l'idempotence et des diffs git lisibles (P5) ; de même pour la courbe OOS d'un
  modèle (contrat §5, une séance par ligne).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, JsonValue, ValidationError

from tradinghelper.backtest.state import PortfolioState
from tradinghelper.config import UniverseConfig, find_repo_root
from tradinghelper.data.market import MarketData, MarketDataError
from tradinghelper.data.quality import check_file
from tradinghelper.schemas import (
    PRICE_COLUMNS,
    Bar,
    IngestRun,
    OosEquityFile,
    PaperRun,
    PortfolioFile,
    PricesFile,
    RunReport,
    SignalsFile,
    ValidateRun,
    ValidateViolation,
)

if TYPE_CHECKING:
    from tradinghelper.data.calendar import NyseCalendar

ENCODING = "utf-8"

DATA_DIR_ENV = "TH_DATA_DIR"

_DATED_FILE: Final = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")


# --- Emplacements ------------------------------------------------------------------------------


def data_dir() -> Path:
    """Dossier des données : `$TH_DATA_DIR` (si non vide) > `<racine du dépôt>/data`."""
    from_env = os.environ.get(DATA_DIR_ENV, "").strip()
    if from_env:
        return Path(from_env)
    return find_repo_root() / "data"


def prices_dir(root: Path) -> Path:
    """`{root}/raw/prices` : dossier des fichiers de prix bruts."""
    return root / "raw" / "prices"


def prices_path(root: Path, symbol: str) -> Path:
    """`{root}/raw/prices/{SYMBOL}.json` — nom de fichier = symbole de config (F01 R12)."""
    return prices_dir(root) / f"{symbol}.json"


def run_report_path(root: Path, session: date) -> Path:
    """`{root}/runs/{YYYY-MM-DD}.json`, nommé d'après la séance `S` (contrat §6)."""
    return root / "runs" / f"{session.isoformat()}.json"


def baselines_path(root: Path) -> Path:
    """`{root}/backtests/baselines.json` : backtest de référence des baselines (contrat §8)."""
    return root / "backtests" / "baselines.json"


def portfolios_dir(root: Path) -> Path:
    """`{root}/portfolios` : portefeuilles fictifs de `th paper` (contrat §3, F07)."""
    return root / "portfolios"


def portfolio_path(root: Path, strategy_id: str) -> Path:
    """`{root}/portfolios/{strategy_id}.json` (contrat §3)."""
    return portfolios_dir(root) / f"{strategy_id}.json"


def signals_dir(root: Path) -> Path:
    """`{root}/signals` : signaux quotidiens de `th paper` (contrat §4, F07)."""
    return root / "signals"


def signals_path(root: Path, day: date) -> Path:
    """`{root}/signals/{YYYY-MM-DD}.json`, nommé d'après la séance des signaux `D` (R11)."""
    return signals_dir(root) / f"{day.isoformat()}.json"


def latest_signals_path(root: Path) -> Path:
    """`{root}/signals/latest.json` : copie du fichier de la date la plus récente (R12) ; exclu
    de `dated_files`."""
    return signals_dir(root) / "latest.json"


def prices_data_hash(root: Path, symbols: Iterable[str]) -> str:
    """Empreinte des fichiers de prix chargés (contrat §8, F05 R14) : `"sha256:"` + SHA-256
    hexadécimal de la concaténation, par symbole distinct trié, de `"{SYMBOL}\\n"` (UTF-8) suivi
    des octets du fichier. `FileNotFoundError` si un fichier manque."""
    digest = hashlib.sha256()
    for symbol in sorted(set(symbols)):
        digest.update(f"{symbol}\n".encode(ENCODING))
        digest.update(prices_path(root, symbol).read_bytes())
    return f"sha256:{digest.hexdigest()}"


# --- Écriture atomique -------------------------------------------------------------------------


def atomic_write_text(path: Path, text: str) -> None:
    """Écrit `text` (UTF-8, fins de ligne conservées telles quelles) de manière atomique.

    Le dossier parent est créé si besoin. En cas d'échec, le fichier existant est intact et
    le fichier temporaire est supprimé ; l'exception est propagée.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode(ENCODING))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name)
        raise


def atomic_write_json(path: Path, data: JsonValue) -> None:
    """JSON indenté de 2 espaces, UTF-8 non échappé, saut de ligne final, écrit atomiquement."""
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def write_text_if_changed(path: Path, text: str) -> bool:
    """Écrit `text` atomiquement sauf si le fichier contient déjà exactement ces octets
    (F07 R7 : relance idempotente, `mtime` inchangé). Renvoie `True` si le fichier a été écrit.
    Un fichier existant illisible est remplacé."""
    data = text.encode(ENCODING)
    with contextlib.suppress(OSError):
        if path.read_bytes() == data:
            return False
    atomic_write_text(path, text)
    return True


def _dumps_bar(bar: Bar) -> str:
    day, *prices, volume = bar
    # json.dumps(float) donne la représentation la plus courte (228.1, 231.0).
    values = [json.dumps(day.isoformat()), *(json.dumps(p) for p in prices), str(volume)]
    return "[" + ", ".join(values) + "]"


def dumps_prices(prices: PricesFile) -> str:
    """Sérialisation canonique d'un fichier de prix (contrat §2).

    Clés dans l'ordre du contrat, indentation 2, `columns` sur une ligne, une barre par ligne,
    `last_updated` en UTC à la seconde avec suffixe `Z`, LF, saut de ligne final.
    """
    last_updated = prices.last_updated.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = [
        f'  "schema_version": {prices.schema_version},',
        f'  "symbol": {json.dumps(prices.symbol)},',
        f'  "currency": {json.dumps(prices.currency)},',
        f'  "source": {json.dumps(prices.source)},',
        f'  "columns": [{", ".join(json.dumps(c) for c in prices.columns)}],',
        f'  "last_updated": {json.dumps(last_updated)},',
    ]
    if prices.bars:
        bars = ",\n".join(f"    {_dumps_bar(bar)}" for bar in prices.bars)
        body = f'  "bars": [\n{bars}\n  ]'
    else:
        body = '  "bars": []'
    return "{\n" + "\n".join(header) + "\n" + body + "\n}\n"


def dumps_oos_equity(curve: OosEquityFile) -> str:
    """Sérialisation canonique de `{model_id}/oos_equity.json` (contrat §5, F06 R16).

    Clés dans l'ordre du contrat, indentation 2, une ligne `[date, equity, cash]` par séance,
    flottants en représentation la plus courte, LF, saut de ligne final (≈ 100 Ko pour 12 ans,
    au lieu de ≈ 400 Ko avec `atomic_write_json`).
    """
    rows = ",\n".join(
        f"    [{json.dumps(day.isoformat())}, {json.dumps(equity)}, {json.dumps(cash)}]"
        for day, equity, cash in curve.equity_curve
    )
    return (
        "{\n"
        f'  "schema_version": {curve.schema_version},\n'
        f'  "model_id": {json.dumps(curve.model_id)},\n'
        f'  "equity_curve": [\n{rows}\n  ]\n'
        "}\n"
    )


def _json_list(key: str, items: Sequence[JsonValue], *, last: bool = False) -> str:
    """`"key": [...]` : un élément JSON par ligne (indentation 4), `[]` si vide."""
    end = "" if last else ","
    if not items:
        return f'  "{key}": []{end}'
    lines = ",\n".join(f"    {json.dumps(item, ensure_ascii=False)}" for item in items)
    return f'  "{key}": [\n{lines}\n  ]{end}'


def dumps_portfolio(file: PortfolioFile) -> str:
    """Sérialisation canonique d'un portefeuille fictif (contrat §3, F07 R7).

    Clés dans l'ordre du contrat, indentation 2, chaque élément de `positions`, `equity_curve`,
    `trades`, `pending_orders` et `events` sur une ligne (clés dans l'ordre du contrat),
    flottants en représentation la plus courte (`repr`, aller-retour exact), LF, saut de ligne
    final. Deux sérialisations d'un même état sont identiques octet pour octet.
    """
    data = file.model_dump(mode="json")
    header = [
        f'  "{key}": {json.dumps(data[key], ensure_ascii=False)},'
        for key in ("schema_version", "strategy_id", "inception", "initial_capital", "seed",
                    "as_of", "cash")
    ]  # fmt: skip
    lists = [
        _json_list(key, data[key], last=key == "events")
        for key in ("positions", "equity_curve", "trades", "pending_orders", "events")
    ]
    return "{\n" + "\n".join(header + lists) + "\n}\n"


def dumps_signals(file: SignalsFile) -> str:
    """Sérialisation canonique d'un fichier de signaux (contrat §4, F07 R11).

    Clés dans l'ordre du contrat, indentation 2, un signal par ligne (explication comprise),
    `generated_at` en UTC à la seconde avec suffixe `Z`, flottants en représentation la plus
    courte, LF, saut de ligne final.
    """
    generated_at = file.generated_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = [
        f'  "schema_version": {file.schema_version},',
        f'  "date": {json.dumps(file.date.isoformat())},',
        f'  "generated_at": {json.dumps(generated_at)},',
    ]
    signals = [signal.model_dump(mode="json") for signal in file.signals]
    return "{\n" + "\n".join([*header, _json_list("signals", signals, last=True)]) + "\n}\n"


# --- Portefeuilles fictifs et signaux (F07) ----------------------------------------------------


class ContractFileError(Exception):
    """Fichier de données illisible ou non conforme à son contrat (F07)."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"{path.as_posix()}: {reason}")


class PortfolioFileError(ContractFileError):
    """Portefeuille illisible ou non conforme au contrat §3 (F07 R13 : seule sa stratégie
    échoue)."""


class SignalsFileError(ContractFileError):
    """Fichier de signaux illisible ou non conforme au contrat §4 (F07 R11)."""


def _read_contract[M: BaseModel](
    path: Path, model: type[M], error: type[ContractFileError]
) -> M | None:
    """Fichier JSON UTF-8 validé par `model` ; `None` s'il n'existe pas. `error` s'il est
    illisible, n'est pas du JSON UTF-8 valide ou viole le contrat (premier motif cité)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise error(path, f"fichier illisible ({exc.strerror})") from exc
    try:
        data = json.loads(raw.decode(ENCODING))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise error(path, f"JSON invalide ({exc})") from exc
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors(include_url=False)[0]
        location = ".".join(str(part) for part in first["loc"])
        message = str(first["msg"]).removeprefix("Value error, ")
        where = f"{location}: " if location else ""
        raise error(path, f"non conforme au contrat : {where}{message}") from exc


def read_portfolio(path: Path) -> PortfolioState | None:
    """État du portefeuille de `path` ; `None` s'il n'existe pas. `PortfolioFileError` s'il est
    illisible, n'est pas du JSON UTF-8 valide ou viole le contrat §3 (invariants compris)."""
    file = _read_contract(path, PortfolioFile, PortfolioFileError)
    return None if file is None else PortfolioState.from_file(file)


def read_signals(path: Path) -> SignalsFile | None:
    """Fichier de signaux de `path` (daté ou `latest.json`) ; `None` s'il n'existe pas.
    `SignalsFileError` s'il est illisible, n'est pas du JSON UTF-8 valide ou viole le contrat §4
    (tri et unicité de `(strategy_id, symbol)` compris)."""
    return _read_contract(path, SignalsFile, SignalsFileError)


# --- Lecture et écriture des fichiers de prix --------------------------------------------------


class PricesFileError(Exception):
    """Fichier de prix illisible ou non conforme au contrat §2 (F01 R9)."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"{path.as_posix()}: {reason}")


def price_files(prices_dir: Path) -> dict[str, Path]:
    """Fichiers de prix de `prices_dir`, par symbole (nom sans `.json`), triés (F02 R1).

    Seuls les fichiers `*.json` non cachés comptent : les temporaires d'écriture atomique
    (`.X.json.….tmp`) et tout autre fichier sont ignorés. Dossier absent : `{}`.
    """
    if not prices_dir.is_dir():
        return {}
    files = {
        path.name.removesuffix(".json"): path
        for path in prices_dir.iterdir()
        if path.suffix == ".json" and not path.name.startswith(".") and path.is_file()
    }
    return dict(sorted(files.items()))


def read_json(path: Path) -> JsonValue:
    """Contenu JSON (UTF-8) de `path`, sans validation de contrat. `FileNotFoundError` si le
    fichier n'existe pas ; `PricesFileError` s'il est illisible ou n'est pas du JSON valide.
    Les littéraux `NaN` / `Infinity` sont acceptés : les règles de contenu les refusent."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise PricesFileError(path, f"fichier illisible ({exc.strerror})") from exc
    try:
        value: JsonValue = json.loads(raw.decode(ENCODING))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PricesFileError(path, f"JSON invalide ({exc})") from exc
    return value


def read_prices(path: Path) -> PricesFile | None:
    """Lit et valide un fichier de prix. `None` s'il n'existe pas ; `PricesFileError` s'il est
    illisible, n'est pas du JSON UTF-8 valide ou viole le contrat."""
    try:
        data = read_json(path)
    except FileNotFoundError:
        return None
    try:
        return PricesFile.model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_url=False)[0]
        location = ".".join(str(part) for part in error["loc"])
        message = str(error["msg"]).removeprefix("Value error, ")
        raise PricesFileError(path, f"non conforme au contrat : {location}: {message}") from exc


def write_prices_if_changed(path: Path, symbol: str, bars: Sequence[Bar], now: datetime) -> bool:
    """Écrit `bars` (format canonique, atomique) sauf si le fichier contient déjà ces barres.

    `last_updated = now` seulement en cas d'écriture (F01 R8). Renvoie `True` si le fichier a
    été écrit. Un fichier existant illisible est remplacé : refuser de l'écraser (R9) est une
    décision de l'ingestion, prise avant d'appeler cette fonction. Lève `ValidationError`
    (une `ValueError`) si les barres violent le contrat ; rien n'est alors écrit.
    """
    with contextlib.suppress(PricesFileError):
        existing = read_prices(path)
        if existing is not None and existing.bars == list(bars):
            return False
    prices = PricesFile(
        schema_version=1,
        symbol=symbol,
        currency="USD",
        source="yfinance",
        columns=PRICE_COLUMNS,
        last_updated=now,
        bars=list(bars),
    )
    atomic_write_text(path, dumps_prices(prices))
    return True


# --- Données de marché (F04 R2) ---------------------------------------------------------------


def load_market_data(
    root: Path,
    universe: UniverseConfig,
    *,
    calendar: NyseCalendar,
    last_session: date,
    extra_symbols: Sequence[str] = (),
) -> MarketData:
    """Charge les prix de l'univers, du benchmark et de `extra_symbols` (positions détenues hors
    univers, F07) en `MarketData`, en lecture seule.

    Chaque fichier passe les règles bloquantes de F02 (`quality.check_file`, `last_session` = `S`
    pour `after_last_session`). Toute violation, y compris un fichier illisible ou un benchmark
    absent, lève `MarketDataError` listant tous les problèmes, sans données partielles. Un fichier
    absent pour un symbole de l'univers ou de `extra_symbols` est listé dans `missing`.
    """
    targets = [t.symbol for t in universe.tickers]
    wanted = sorted({*targets, universe.benchmark, *extra_symbols})
    prices: dict[str, list[Bar]] = {}
    missing: list[str] = []
    problems: list[ValidateViolation] = []
    for symbol in wanted:
        try:
            data = read_json(prices_path(root, symbol))
        except FileNotFoundError:
            if symbol == universe.benchmark:
                problems.append(
                    ValidateViolation(
                        symbol=symbol, date=None, rule="unreadable",
                        detail="fichier introuvable (benchmark obligatoire)",
                    )
                )  # fmt: skip
            else:
                missing.append(symbol)
            continue
        except PricesFileError as exc:
            problems.append(
                ValidateViolation(symbol=symbol, date=None, rule="unreadable", detail=exc.reason)
            )
            continue
        checked = check_file(
            symbol, data, last_session=last_session, is_session=calendar.is_session
        )
        problems += checked.violations
        prices[symbol] = checked.bars
    if problems:
        raise MarketDataError(problems)
    return MarketData.from_prices(
        prices, benchmark=universe.benchmark, universe=targets, missing=missing
    )


# --- Rapport de run ----------------------------------------------------------------------------


class RunReportError(Exception):
    """Rapport de run existant illisible, non conforme ou d'une autre séance (contrat §6)."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"{path.as_posix()}: {reason}")


type ReportSection = Literal["ingest", "validate", "paper"]
type ReportEntry = IngestRun | ValidateRun | PaperRun

# Type d'entrée attendu par section : une entrée n'est jamais rangée dans la mauvaise section.
_SECTION_ENTRY: Final[dict[str, type[ReportEntry]]] = {
    "ingest": IngestRun,
    "validate": ValidateRun,
    "paper": PaperRun,  # F07 R14
}


def update_run_report(path: Path, session: date, run: IngestRun) -> None:
    """Ajoute `run` à la section `ingest` du rapport de la séance `session` (F01 R15)."""
    append_run_report_entry(path, session, "ingest", run)


def append_run_report_entry(
    path: Path, session: date, section: ReportSection, entry: ReportEntry
) -> None:
    """Ajoute `entry` à la liste `section` du rapport de la séance `session` (F01 R15, F02 R7,
    F07 R14).

    Le fichier est créé s'il n'existe pas, avec la seule section concernée. Les autres sections
    sont conservées telles quelles ; une section absente du fichier n'y est pas ajoutée vide.
    Un rapport existant illisible, non conforme ou d'une autre séance n'est jamais écrasé (P7) :
    `RunReportError`. Écriture atomique.
    """
    expected = _SECTION_ENTRY[section]
    if not isinstance(entry, expected):
        raise TypeError(f"section `{section}` : {expected.__name__} attendu")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = None
    except OSError as exc:
        raise RunReportError(path, f"fichier illisible ({exc.strerror})") from exc

    if raw is None:
        current: dict[str, JsonValue] = {
            "schema_version": 1,
            "session_date": session.isoformat(),
        }
    else:
        try:
            existing = RunReport.model_validate_json(raw)
        except ValidationError as exc:
            raise RunReportError(path, f"rapport invalide : {exc.errors()[0]['msg']}") from exc
        if existing.session_date != session:
            raise RunReportError(
                path,
                f"séance {existing.session_date.isoformat()} dans le fichier, "
                f"{session.isoformat()} attendue",
            )
        # Clé JSON `validate` (alias) ; une section absente du fichier n'y est pas ajoutée.
        current = existing.model_dump(mode="json", by_alias=True, exclude_unset=True)

    previous = current.get(section)
    entries = list(previous) if isinstance(previous, list) else []
    entries.append(entry.model_dump(mode="json"))
    current[section] = entries
    # Validation du résultat avant écriture : on n'écrit jamais un rapport hors contrat.
    RunReport.model_validate(current)
    atomic_write_json(path, current)


def dated_files(directory: Path) -> list[tuple[date, Path]]:
    """Fichiers `YYYY-MM-DD.json` (date valide) de `directory`, par date croissante ; les autres
    noms (dont `latest.json`, temporaires, sauvegardes) sont ignorés. Dossier absent : []."""
    if not directory.is_dir():
        return []
    found: list[tuple[date, Path]] = []
    for path in directory.iterdir():
        match = _DATED_FILE.match(path.name)
        if match is None or not path.is_file():
            continue
        try:
            day = date.fromisoformat(match.group(1))
        except ValueError:
            continue
        found.append((day, path))
    return sorted(found)


def read_run_reports(runs_dir: Path) -> list[RunReport]:
    """Tous les rapports `YYYY-MM-DD.json` de `runs_dir`, validés, par séance croissante
    (F10 R5). Dossier absent : []. Le premier rapport illisible, hors contrat ou dont la séance
    ne correspond pas au nom du fichier lève `RunReportError`."""
    reports: list[RunReport] = []
    for day, path in dated_files(runs_dir):
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise RunReportError(path, f"fichier illisible ({exc.strerror})") from exc
        try:
            report = RunReport.model_validate_json(raw)
        except ValidationError as exc:
            raise RunReportError(path, f"rapport invalide : {exc.errors()[0]['msg']}") from exc
        if report.session_date != day:
            raise RunReportError(
                path,
                f"séance {report.session_date.isoformat()} dans le fichier, "
                f"{day.isoformat()} attendue",
            )
        reports.append(report)
    return reports
