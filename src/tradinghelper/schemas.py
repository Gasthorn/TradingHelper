"""Contrats de données (source de vérité de `specs/03-data-contracts.md`).

`th schemas` génère les JSON Schemas de `schemas/` depuis ces modèles. Toute modification
de contrat incrémente `schema_version`, sauf l'ajout d'une section ou d'un champ optionnel qui
laisse valides les fichiers existants (contrats, en-tête).
"""

from __future__ import annotations

import json
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveInt,
    field_validator,
    model_validator,
)

from tradinghelper.config import Symbol

PRICE_DECIMALS: Final = 4

PRICE_COLUMNS: Final = ("date", "open", "high", "low", "close", "adj_close", "volume")


def _require_utc(value: datetime) -> datetime:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("horodatage attendu en UTC (suffixe Z)")
    return value


# Horodatage UTC ISO-8601 (CLAUDE.md : « UTC ISO-8601 pour les timestamps »).
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_require_utc)]

# Prix strictement positif et fini (NaN et infinis refusés).
Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]

# Une barre = une ligne de `bars`, dans l'ordre de `PRICE_COLUMNS`.
Bar = tuple[date, Price, Price, Price, Price, Price, NonNegativeInt]

PriceColumns = tuple[
    Literal["date"],
    Literal["open"],
    Literal["high"],
    Literal["low"],
    Literal["close"],
    Literal["adj_close"],
    Literal["volume"],
]


class _Contract(BaseModel):
    """Base des contrats : clés inconnues refusées, objets immuables."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class PricesFile(_Contract):
    """Prix bruts d'un symbole — `data/raw/prices/{SYMBOL}.json` (contrat §2)."""

    # Pas de valeur par défaut : chaque clé du contrat est obligatoire dans le fichier
    # (et marquée `required` dans le JSON Schema généré).
    schema_version: Literal[1]
    symbol: Symbol
    currency: Literal["USD"]
    source: Literal["yfinance"]
    columns: PriceColumns
    last_updated: UtcDatetime
    bars: list[Bar]

    @field_validator("bars")
    @classmethod
    def _bar_rules(cls, bars: list[Bar]) -> list[Bar]:
        previous: date | None = None
        for day, open_, high, low, close, adj_close, _volume in bars:
            where = day.isoformat()
            if previous is not None and day <= previous:
                raise ValueError(
                    f"{where} : dates non strictement croissantes (après {previous.isoformat()})"
                )
            previous = day
            for price in (open_, high, low, close, adj_close):
                if round(price, PRICE_DECIMALS) != price:
                    raise ValueError(f"{where} : prix {price!r} non arrondi à 4 décimales")
            if low > min(open_, close):
                raise ValueError(f"{where} : low {low} > min(open, close)")
            if high < max(open_, close):
                raise ValueError(f"{where} : high {high} < max(open, close)")
        return bars


# --- Portefeuille fictif — `data/portfolios/{strategy_id}.json` (contrat §3, F04 R15) -----------
# Écrit par le paper trading (F07) à partir de `backtest.state.PortfolioState` (F04).
# Prix ajustés des splits (§2) ; montants au centime ; invariants vérifiés à 1e-6 près.

#: Tolérance des invariants du portefeuille (contrat §3).
PORTFOLIO_TOLERANCE: Final = 1e-6

Side = Literal["BUY", "SELL"]
PortfolioEventType = Literal["dividend", "split", "order_cancelled", "model_switch"]

#: Flottant fini (montant, PnL) ; jamais NaN ni infini.
Finite = Annotated[float, Field(allow_inf_nan=False)]
#: Montant fini et positif ou nul (cash, frais, equity).
NonNegativeFinite = Annotated[float, Field(ge=0, allow_inf_nan=False)]

#: Ligne de courbe d'equity : (séance, equity, cash) à la clôture.
EquityPoint = tuple[date, NonNegativeFinite, NonNegativeFinite]


class PortfolioPosition(_Contract):
    """Position détenue à `as_of` ; `last_close` = clôture de référence (détection des splits)."""

    symbol: Symbol
    qty: PositiveInt
    avg_cost: Price
    last_close: Price


class PortfolioTrade(_Contract):
    """Exécution à l'ouverture (slippage inclus dans `price`) ; `realized_pnl` pour une vente."""

    date: date
    symbol: Symbol
    side: Side
    qty: PositiveInt
    price: Price
    fees: NonNegativeFinite
    reason: str
    realized_pnl: Finite | None

    @model_validator(mode="after")
    def _pnl_only_on_sell(self) -> Self:
        if self.side == "BUY" and self.realized_pnl is not None:
            raise ValueError("`realized_pnl` doit être null pour un achat")
        if self.side == "SELL" and self.realized_pnl is None:
            raise ValueError("`realized_pnl` est obligatoire pour une vente")
        return self


class PendingOrderModel(_Contract):
    """Ordre décidé à `as_of`, exécuté à l'ouverture de la séance suivante (P1)."""

    decided_on: date
    symbol: Symbol
    side: Side
    qty: PositiveInt
    reason: str


class PortfolioEvent(_Contract):
    """Événement du portefeuille. `value` : montant (`dividend`) ou ratio (`split`)."""

    date: date
    type: PortfolioEventType
    symbol: Symbol | None
    value: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None
    from_model_id: str | None
    to_model_id: str | None

    @model_validator(mode="after")
    def _fields_match_type(self) -> Self:
        is_switch = self.type == "model_switch"
        if not is_switch and (self.from_model_id is not None or self.to_model_id is not None):
            raise ValueError("`from_model_id` / `to_model_id` réservés à `model_switch`")
        if is_switch and self.to_model_id is None:
            raise ValueError("`model_switch` exige `to_model_id`")
        if (self.symbol is None) != is_switch:
            raise ValueError("`symbol` obligatoire sauf pour `model_switch` (alors null)")
        if (self.value is None) != (self.type in ("order_cancelled", "model_switch")):
            raise ValueError("`value` obligatoire pour `dividend` et `split`, null sinon")
        return self


class PortfolioFile(_Contract):
    """Portefeuille fictif d'une stratégie — `data/portfolios/{strategy_id}.json` (contrat §3)."""

    schema_version: Literal[1]
    strategy_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\-]+$")]  # nom de fichier
    inception: date
    initial_capital: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    seed: int | None
    as_of: date | None  # None tant qu'aucune séance n'a été simulée
    cash: NonNegativeFinite
    positions: list[PortfolioPosition]
    equity_curve: list[EquityPoint]
    trades: list[PortfolioTrade]
    pending_orders: list[PendingOrderModel]
    events: list[PortfolioEvent]

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        symbols = [p.symbol for p in self.positions]
        if symbols != sorted(set(symbols)):
            raise ValueError("`positions` : symboles uniques, triés")
        days = [point[0] for point in self.equity_curve]
        if any(later <= earlier for earlier, later in pairwise(days)):
            raise ValueError("`equity_curve` : dates strictement croissantes")
        if days and days[0] < self.inception:
            raise ValueError("`equity_curve` commence avant `inception`")
        last = days[-1] if days else None
        if self.as_of != last:
            raise ValueError("`as_of` doit être la date de la dernière ligne d'`equity_curve`")
        dated = [t.date for t in self.trades] + [e.date for e in self.events]
        if any(last is None or day > last for day in dated):
            raise ValueError("trade ou événement postérieur à `as_of`")
        if any(order.decided_on != self.as_of for order in self.pending_orders):
            raise ValueError("`pending_orders` : ordres décidés à `as_of` uniquement")
        if self.equity_curve:
            _, equity, cash = self.equity_curve[-1]
            invested = sum(p.qty * p.last_close for p in self.positions)
            if abs(cash - self.cash) > PORTFOLIO_TOLERANCE:
                raise ValueError("`cash` différent du cash de la dernière ligne d'`equity_curve`")
            if abs(self.cash + invested - equity) > PORTFOLIO_TOLERANCE:
                raise ValueError("invariant : cash + somme(qty * last_close) != equity")
        elif self.positions:
            raise ValueError("positions sans séance simulée")
        return self


# --- Métriques de performance (F04 R18, R19 ; contrat §8) --------------------------------------

type OptionalFinite = Annotated[float | None, Field(allow_inf_nan=False)]


class Metrics(BaseModel):
    """Métriques d'une courbe d'equity (F04 R18) ; `None` si indéfinie (R19), jamais `NaN`.

    Calculées par `backtest.metrics.compute` (qui ré-exporte ce modèle) ; partie du contrat §8
    (F05) et de l'export des portefeuilles (F08 R17).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_return: OptionalFinite = None
    cagr: OptionalFinite = None
    volatility: OptionalFinite = None
    sharpe: OptionalFinite = None
    sortino: OptionalFinite = None
    max_drawdown: OptionalFinite = None
    max_drawdown_duration: Annotated[int | None, Field(ge=0)] = None
    calmar: OptionalFinite = None
    hit_rate: OptionalFinite = None
    turnover: OptionalFinite = None
    exposure: OptionalFinite = None
    beta: OptionalFinite = None
    alpha: OptionalFinite = None
    excess_vs_buy_hold: OptionalFinite = None


# --- Rapport de run — `data/runs/{YYYY-MM-DD}.json` (contrat §6) --------------------------------

IngestStatus = Literal["ok", "unchanged", "failed"]
IngestMode = Literal["initial", "incremental", "full"]
RewriteReason = Literal["revision", "backfill"]
WarningRule = Literal[
    "nan",
    "non_session_date",
    "after_last_session",
    "non_positive_price",
    "negative_volume",
    "ohlc_inconsistent",
    "duplicate_date",
    "missing_overlap_bar",
]


class IngestTickerResult(_Contract):
    """Résultat de l'ingestion d'un symbole (F01 R15)."""

    symbol: Symbol
    status: IngestStatus
    mode: IngestMode | None  # None : aucun appel (ticker à jour, fichier corrompu)
    bars_added: NonNegativeInt
    bars_revised: NonNegativeInt
    history_rewritten: bool
    rewrite_reason: RewriteReason | None
    attempts: NonNegativeInt
    error: str | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.history_rewritten != (self.rewrite_reason is not None):
            raise ValueError(
                "rewrite_reason doit être renseignée si et seulement si history_rewritten"
            )
        if (self.status == "failed") != (self.error is not None):
            raise ValueError("error doit être renseignée si et seulement si status == 'failed'")
        return self


class IngestWarning(_Contract):
    """Barre écartée ou anomalie non bloquante (F01 R3, R6)."""

    symbol: Symbol
    date: date | None
    rule: WarningRule


class IngestArgs(_Contract):
    """Arguments de `th ingest` journalisés (P4)."""

    symbols: list[Symbol] | None
    full: bool
    start: date | None


class IngestRun(_Contract):
    """Une exécution de `th ingest` (F01 R15)."""

    started_at: UtcDatetime
    finished_at: UtcDatetime
    duration_s: NonNegativeFloat
    args: IngestArgs
    exit_code: Literal[0, 1]
    tickers: list[IngestTickerResult]
    warnings: list[IngestWarning]

    @model_validator(mode="after")
    def _chronological(self) -> Self:
        if self.finished_at < self.started_at:
            raise ValueError("finished_at antérieur à started_at")
        return self


# --- Section `validate` du rapport de run (F02 R8) ----------------------------------------------

# Violations bloquantes (F02 R1, R2) : `th validate` sort en code 1.
BlockingRule = Literal[
    "unreadable",
    "schema",
    "symbol_mismatch",
    "empty_bars",
    "dates_not_increasing",
    "non_session_date",
    "after_last_session",
    "non_positive_price",
    "negative_volume",
    "ohlc_inconsistent",
    "not_rounded",
]

# Avertissements (F02 R3) : sans effet sur le code de sortie.
QualityWarningRule = Literal[
    "missing_session", "large_move", "zero_volume", "stale", "missing_file"
]

# Avertissements portant sur le fichier entier : ni `start` ni `end`.
UNDATED_WARNING_RULES: Final[frozenset[str]] = frozenset({"stale", "missing_file"})


class ValidateArgs(_Contract):
    """Arguments de `th validate` journalisés (P4)."""

    symbols: list[Symbol] | None
    all_history: bool


class ValidateViolation(_Contract):
    """Violation bloquante (F02 R1, R2). `symbol` est le nom du fichier sans `.json` : il peut
    ne pas être un symbole valide (fichier orphelin quelconque)."""

    symbol: str
    date: date | None  # None : erreur de fichier ou d'en-tête
    rule: BlockingRule
    detail: str


class ValidateWarning(_Contract):
    """Anomalie non bloquante (F02 R3), sur une barre (`start == end`) ou une plage de séances.

    `value` : variation simple pour `large_move`, nombre de séances pour `missing_session`
    et `stale` ; absente sinon.
    """

    symbol: Symbol
    rule: QualityWarningRule
    start: date | None
    end: date | None
    value: float | None = None

    @model_validator(mode="after")
    def _dates(self) -> Self:
        undated = self.rule in UNDATED_WARNING_RULES
        if undated and (self.start is not None or self.end is not None):
            raise ValueError(f"`{self.rule}` ne porte ni `start` ni `end`")
        if not undated:
            if self.start is None or self.end is None:
                raise ValueError(f"`{self.rule}` exige `start` et `end`")
            if self.start > self.end:
                raise ValueError("start postérieur à end")
        return self


class ValidateRun(_Contract):
    """Une exécution de `th validate` (F02 R8)."""

    started_at: UtcDatetime
    finished_at: UtcDatetime
    duration_s: NonNegativeFloat
    args: ValidateArgs
    exit_code: Literal[0, 1]
    files_checked: NonNegativeInt
    violations: list[ValidateViolation]
    warnings: list[ValidateWarning]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.finished_at < self.started_at:
            raise ValueError("finished_at antérieur à started_at")
        if (self.exit_code == 1) != bool(self.violations):
            raise ValueError("exit_code doit valoir 1 si et seulement s'il y a des violations")
        return self


# --- Section `paper` du rapport de run (contrat §6, F07 R14) --------------------------------------

#: `{family}_{YYYYMMDD}_{6 hex}` (F06 R6) ; la famille peut contenir des `_`.
MODEL_ID_PATTERN: Final = r"^[a-z][a-z0-9_]*_[0-9]{8}_[0-9a-f]{6}$"

ModelId = Annotated[str, Field(pattern=MODEL_ID_PATTERN)]

PaperStatus = Literal["created", "advanced", "unchanged", "pending_inception", "failed"]


class PaperStrategyResult(_Contract):
    """Résultat d'une stratégie suivie dans une exécution de `th paper` (F07 R14).

    `sessions` : séances simulées dans l'exécution (≥ 1 pour `created` et `advanced`, 0 sinon) ;
    `as_of` après l'exécution (`null` si non démarré, toujours pour `pending_inception`) ;
    `model_id` : champion utilisé (stratégie ML) ; `error` renseigné si et seulement si `failed`.
    """

    strategy_id: str
    status: PaperStatus
    sessions: NonNegativeInt
    as_of: date | None
    model_id: ModelId | None
    error: str | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.status == "failed") != (self.error is not None):
            raise ValueError("`error` renseigné si et seulement si `status` vaut `failed`")
        if (self.status in ("created", "advanced")) != (self.sessions > 0):
            raise ValueError("`sessions` > 0 si et seulement si `status` vaut created / advanced")
        if self.status == "pending_inception" and self.as_of is not None:
            raise ValueError("`pending_inception` : `as_of` doit valoir null")
        return self


class PaperRun(_Contract):
    """Une exécution de `th paper` (F07 R14).

    `signal_date` (`D`) à `null` si les données sont inutilisables (`MarketDataError`) : code 1,
    aucun signal écrit. `exit_code` vaut 1 si et seulement si `signal_date` est nul ou qu'au
    moins une stratégie est en échec. `strategies` trié par `strategy_id`, sans doublon.
    """

    started_at: UtcDatetime
    finished_at: UtcDatetime
    duration_s: NonNegativeFloat
    exit_code: Literal[0, 1]
    signal_date: date | None
    signals_written: bool
    strategies: list[PaperStrategyResult]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.finished_at < self.started_at:
            raise ValueError("finished_at antérieur à started_at")
        failed = self.signal_date is None or any(s.status == "failed" for s in self.strategies)
        if (self.exit_code == 1) != failed:
            raise ValueError(
                "exit_code vaut 1 si et seulement si signal_date est nul ou une stratégie a échoué"
            )
        if self.signal_date is None and self.signals_written:
            raise ValueError("aucun signal écrit sans signal_date")
        ids = [s.strategy_id for s in self.strategies]
        if ids != sorted(set(ids)):
            raise ValueError("`strategies` : `strategy_id` uniques, triés")
        return self


class RunReport(BaseModel):
    """Rapport de run d'une séance. Chaque commande met à jour sa seule section ;
    les sections d'autres étapes éventuelles sont conservées telles quelles.

    Sérialiser avec `by_alias=True` (clé JSON `validate`) et `exclude_unset=True` (une section
    absente du fichier n'y est pas ajoutée vide).
    """

    # `validate_by_name` : construction possible par `validate_=` comme par `validate=`.
    model_config = ConfigDict(
        extra="allow", frozen=True, validate_by_name=True, validate_by_alias=True
    )

    schema_version: Literal[1]
    session_date: date
    ingest: list[IngestRun] = Field(default_factory=list)
    # `validate` masquerait la méthode `BaseModel.validate` : champ Python `validate_`,
    # clé JSON `validate` (F02 R8).
    validate_: list[ValidateRun] = Field(default_factory=list, alias="validate")
    paper: list[PaperRun] = Field(default_factory=list)


# --- Signaux — `data/signals/{YYYY-MM-DD}.json` + `latest.json` (contrat §4) --------------------
# Définis par F08 (lecture des marqueurs dès M1), écrits par F07.

Action = Literal["BUY", "HOLD", "SELL"]

#: Nombre maximal de contributions expliquant un signal (contrat §4 : « top 5 »).
MAX_EXPLANATION: Final = 5

# Fraction dans [0, 1], finie.
UnitFloat = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class FeatureContribution(_Contract):
    """Contribution d'une feature à la prédiction (SHAP / gain)."""

    feature: str
    contribution: Annotated[float, Field(allow_inf_nan=False)]


class Signal(_Contract):
    """Signal d'une stratégie pour un symbole à une séance (F07 R10).

    `confidence`, `horizon_days` et `explanation` valent `null` pour une baseline (ou un symbole
    sans prédiction) ; `model_id` = modèle qui a décidé (stratégie ML), `null` sinon (P8).
    `confidence` et `horizon_days` sont toujours présents ; `model_id` absent vaut `null`
    (fichiers antérieurs à F07).
    """

    strategy_id: str
    symbol: Symbol
    action: Action
    confidence: UnitFloat | None
    target_weight: UnitFloat
    horizon_days: PositiveInt | None
    model_id: ModelId | None = None
    explanation: Annotated[list[FeatureContribution], Field(max_length=MAX_EXPLANATION)] | None = (
        None
    )


class SignalsFile(_Contract):
    """Signaux des stratégies avancées à la séance `date`, triés par `(strategy_id, symbol)`
    sans doublon (F07 R11)."""

    schema_version: Literal[1]
    date: date
    generated_at: UtcDatetime
    signals: list[Signal]

    @model_validator(mode="after")
    def _sorted_unique(self) -> Self:
        keys = [(signal.strategy_id, signal.symbol) for signal in self.signals]
        if keys != sorted(set(keys)):
            raise ValueError("`signals` : `(strategy_id, symbol)` uniques, triés")
        return self


# --- Export dashboard — `dashboard/public/data/` (contrat §7, F08) ------------------------------
# Fichiers produits par `th export`, minifiés, jamais commités.
# Aucun flottant NaN ou infini (R8, R14).

#: Flottant d'export : fini, jamais NaN (une valeur indisponible est `null`).
Num = Annotated[float, Field(allow_inf_nan=False)]

#: Nombre maximal de clôtures de la sparkline d'accueil (R10).
SPARK_LENGTH: Final = 60

StrategyKind = Literal["baseline", "model"]


class ExportMarker(_Contract):
    """Signal BUY/SELL affiché sur le graphique d'un ticker (R9) ; les HOLD ne sont pas exportés.

    `confidence` recopiée du signal, `null` pour une baseline (§7, F07 R17)."""

    date: date
    strategy_id: str
    action: Literal["BUY", "SELL"]
    confidence: UnitFloat | None


class TickerSeries(_Contract):
    """Colonnes de la fiche ticker (R6), toutes de même longueur ; `null` pendant le warm-up (R8).

    OHLC ajustés des splits (tels que stockés, §2) ; indicateurs calculés sur `close`.
    """

    date: list[date]
    open: list[Num]
    high: list[Num]
    low: list[Num]
    close: list[Num]
    volume: list[NonNegativeInt]
    sma20: list[Num | None]
    sma50: list[Num | None]
    sma200: list[Num | None]
    bb_upper: list[Num | None]
    bb_lower: list[Num | None]
    rsi14: list[Num | None]

    @model_validator(mode="after")
    def _same_length(self) -> Self:
        expected = len(self.date)
        for name in type(self).model_fields:
            length = len(getattr(self, name))
            if length != expected:
                raise ValueError(
                    f"colonne `{name}` de longueur {length}, "
                    f"attendu {expected} (longueur de `date`)"
                )
        return self


class TickerFile(_Contract):
    """`tickers/{SYMBOL}.json` (R6, R9)."""

    schema_version: Literal[1]
    symbol: Symbol
    series: TickerSeries
    markers: list[ExportMarker]


class OverviewTicker(_Contract):
    """Résumé d'un symbole pour la page d'accueil (R10)."""

    symbol: Symbol
    last_close: Num
    change_1d: Num | None  # None s'il n'y a qu'une barre
    spark: Annotated[list[Num], Field(max_length=SPARK_LENGTH)]


class LeaderboardRow(_Contract):
    """Ligne du classement des stratégies (M3, R16) ; baselines toujours présentes (P3)."""

    strategy_id: str
    kind: StrategyKind
    equity: Num | None  # None avant la première séance du portefeuille
    return_30d: Num | None
    sharpe_oos: Num | None
    random_percentile: Num | None


class ExportSignal(Signal):
    """Signal du §4 enrichi de la performance historique du modèle qui l'a produit (M3, P8).

    `model_id` vient du signal lui-même (§4, F07) ; il est ici obligatoire (présent, `null` pour
    une baseline)."""

    model_id: str | None
    sharpe_oos: Num | None


class Kpis(_Contract):
    """Indicateurs clés de l'accueil (M3, R16)."""

    best_strategy_30d: str | None


class OverviewFile(_Contract):
    """`overview.json` (R10, R16)."""

    schema_version: Literal[1]
    data_as_of: date | None
    tickers: list[OverviewTicker]
    leaderboard: list[LeaderboardRow]
    latest_signals: list[ExportSignal]
    kpis: Kpis


#: Nom du manifest, qui ne figure pas dans sa propre liste de fichiers (R11).
MANIFEST_NAME: Final = "manifest.json"

#: Chemin relatif au dossier d'export, séparateur `/` (ex. `tickers/BRK.B.json`).
ExportPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)*$")]

#: SHA git abrégé (7 caractères au moins) ou complet.
GitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")]


class ManifestTicker(_Contract):
    """Symbole exporté (R11) ; pour le benchmark hors univers, nom = symbole et secteur `null`."""

    symbol: Symbol
    name: str
    sector: str | None
    benchmark: bool
    first_date: date
    last_date: date


class ManifestStrategy(_Contract):
    """Stratégie exportée (M3, R16) : modèle champion et performance, pour l'affichage P8."""

    id: str
    kind: StrategyKind
    model_id: str | None  # None pour une baseline
    sharpe_oos: Num | None


class ManifestEntry(_Contract):
    """Fichier produit par l'export : empreinte pour le cache-busting du front (R11)."""

    path: ExportPath
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]  # 16 premiers caractères hex
    bytes: NonNegativeInt


class ManifestFile(_Contract):
    """`manifest.json` (R11)."""

    schema_version: Literal[1]
    generated_at: UtcDatetime
    data_as_of: date | None
    git_sha: GitSha | None
    currency: Literal["USD"]
    benchmark: Symbol
    tickers: list[ManifestTicker]
    strategies: list[ManifestStrategy]
    files: list[ManifestEntry]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        paths = [entry.path for entry in self.files]
        if paths != sorted(set(paths)):
            raise ValueError("`files` doit être trié par `path`, sans doublon")
        if MANIFEST_NAME in paths:
            raise ValueError(f"`files` ne liste pas `{MANIFEST_NAME}` lui-même")
        symbols = [ticker.symbol for ticker in self.tickers]
        if len(symbols) != len(set(symbols)):
            raise ValueError("symbole dupliqué dans `tickers`")
        return self


#: Nombre maximal de rapports de run résumés dans `health.json` (R12).
HEALTH_RUNS: Final = 10

#: Nombre maximal d'avertissements qualité exportés (R12).
MAX_QUALITY_WARNINGS: Final = 100


class HealthTicker(_Contract):
    """Fraîcheur d'un symbole de l'univers ou du benchmark (R12)."""

    symbol: Symbol
    last_date: date | None  # None : aucun fichier de prix
    sessions_behind: NonNegativeInt | None  # séances NYSE entre `last_date` et `S`
    stale: bool  # même définition que F02 : last_date < S - 3 séances

    @model_validator(mode="after")
    def _missing_file_is_stale(self) -> Self:
        if (self.last_date is None) != (self.sessions_behind is None):
            raise ValueError("`sessions_behind` est nul si et seulement si `last_date` est nul")
        if self.last_date is None and not self.stale:
            raise ValueError("un symbole sans fichier de prix est `stale`")
        return self


class HealthIngest(_Contract):
    """Résumé de la dernière exécution `ingest` d'un rapport de run."""

    exit_code: Literal[0, 1]
    ok: NonNegativeInt
    unchanged: NonNegativeInt
    failed: NonNegativeInt
    history_rewritten: list[Symbol]


class HealthValidate(_Contract):
    """Résumé de la dernière exécution `validate` d'un rapport de run."""

    exit_code: Literal[0, 1]
    violations: NonNegativeInt
    warnings: NonNegativeInt


class HealthPaper(_Contract):
    """Résumé de la dernière exécution `paper` d'un rapport (R12 `[M3]`, §6 F07 R14).

    Stratégies comptées par statut ; `failed` = identifiants en échec, triés. Même cohérence que
    `PaperRun` : code 1 si et seulement si `signal_date` est nul ou une stratégie a échoué.
    """

    exit_code: Literal[0, 1]
    signal_date: date | None
    signals_written: bool
    created: NonNegativeInt
    advanced: NonNegativeInt
    unchanged: NonNegativeInt
    pending_inception: NonNegativeInt
    failed: list[str]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.failed != sorted(set(self.failed)):
            raise ValueError("`failed` : identifiants uniques, triés")
        if (self.exit_code == 1) != (self.signal_date is None or bool(self.failed)):
            raise ValueError(
                "exit_code vaut 1 si et seulement si signal_date est nul ou une stratégie a échoué"
            )
        if self.signal_date is None and self.signals_written:
            raise ValueError("aucun signal écrit sans signal_date")
        return self


class HealthRun(_Contract):
    """Résumé d'un rapport de run ; section absente → `null`. Sérialiser avec `by_alias=True`."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, validate_by_name=True, validate_by_alias=True
    )

    session_date: date
    ingest: HealthIngest | None
    # Même contrainte que `RunReport` : champ Python `validate_`, clé JSON `validate`.
    validate_: HealthValidate | None = Field(alias="validate")
    paper: HealthPaper | None  # M3 ; rempli par l'export en F08 T34


class HealthFile(_Contract):
    """`health.json` (R12)."""

    schema_version: Literal[1]
    last_session: date  # `S` au moment de l'export
    tickers: list[HealthTicker]
    runs: Annotated[list[HealthRun], Field(max_length=HEALTH_RUNS)]
    quality_warnings: Annotated[list[ValidateWarning], Field(max_length=MAX_QUALITY_WARNINGS)]
    quality_warnings_truncated: NonNegativeInt

    @model_validator(mode="after")
    def _runs_most_recent_first(self) -> Self:
        sessions = [run.session_date for run in self.runs]
        if any(older >= newer for newer, older in pairwise(sessions)):
            raise ValueError("`runs` doit être trié par `session_date` strictement décroissant")
        return self


#: Trades exportés au plus par portefeuille : les plus récents (R17, décision Q12).
MAX_EXPORT_TRADES: Final = 250

#: Événements autres que `model_switch` exportés au plus (tous les `model_switch` le sont).
MAX_EXPORT_EVENTS: Final = 100


class EquityColumns(_Contract):
    """Courbe d'equity exportée en colonnes de même longueur (R17) : `drawdown` = `equity / plus
    haut cumulé - 1` (`backtest.metrics.drawdown_series`), donc toujours `<= 0`."""

    date: list[date]
    equity: list[Annotated[float, Field(ge=0, allow_inf_nan=False)]]
    drawdown: list[Annotated[float, Field(ge=-1, le=0, allow_inf_nan=False)]]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        expected = len(self.date)
        for name in ("equity", "drawdown"):
            if len(getattr(self, name)) != expected:
                raise ValueError(f"colonne `{name}` de longueur différente de `date`")
        if any(later <= earlier for earlier, later in pairwise(self.date)):
            raise ValueError("`date` : séances strictement croissantes")
        return self


class ExportPosition(PortfolioPosition):
    """Position du §3 avec sa valeur (`qty * last_close`) et son poids dans l'equity (R17)."""

    value: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    weight: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class PortfolioExportFile(_Contract):
    """`portfolios/{strategy_id}.json` (R17, contrat §7) : portefeuille fictif prêt à afficher.

    `trades` : les `MAX_EXPORT_TRADES` plus récents (`trades_total` = nombre total) ; `events` :
    tous les `model_switch` et les `MAX_EXPORT_EVENTS` autres plus récents (`events_total`) ;
    `metrics` calculées par `backtest.metrics.compute` sur le portefeuille complet.
    """

    schema_version: Literal[1]
    strategy_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\-]+$")]
    kind: StrategyKind
    model_id: ModelId | None  # champion courant (modèle) ; None pour une baseline
    inception: date
    initial_capital: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    as_of: date | None
    cash: NonNegativeFinite
    equity: EquityColumns
    positions: list[ExportPosition]
    trades: Annotated[list[PortfolioTrade], Field(max_length=MAX_EXPORT_TRADES)]
    trades_total: NonNegativeInt
    pending_orders: list[PendingOrderModel]
    events: list[PortfolioEvent]
    events_total: NonNegativeInt
    metrics: Metrics

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kind == "baseline" and self.model_id is not None:
            raise ValueError("`model_id` doit valoir null pour une baseline")
        last = self.equity.date[-1] if self.equity.date else None
        if self.as_of != last:
            raise ValueError("`as_of` doit être la dernière date de `equity` (null sans séance)")
        if self.as_of is None and self.positions:
            raise ValueError("positions sans séance simulée")
        symbols = [p.symbol for p in self.positions]
        if symbols != sorted(set(symbols)):
            raise ValueError("`positions` : symboles uniques, triés")
        if self.trades_total < len(self.trades):
            raise ValueError("`trades_total` inférieur au nombre de trades exportés")
        if self.events_total < len(self.events):
            raise ValueError("`events_total` inférieur au nombre d'événements exportés")
        others = sum(1 for event in self.events if event.type != "model_switch")
        if others > MAX_EXPORT_EVENTS:
            raise ValueError(f"plus de {MAX_EXPORT_EVENTS} événements exportés hors `model_switch`")
        return self


# --- Backtests de référence — `data/backtests/baselines.json` (contrat §8, F05) -----------------

MetricName = Literal[
    "total_return", "cagr", "volatility", "sharpe", "sortino", "max_drawdown",
    "max_drawdown_duration", "calmar", "hit_rate", "turnover", "exposure", "beta", "alpha",
    "excess_vs_buy_hold",
]  # fmt: skip

DataHash = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class PercentileSummary(_Contract):
    """P5, P25, P50, P75, P95 d'une métrique sur les seeds (valeurs non nulles) ; tous `None`
    s'il n'y a aucune valeur (F05 R14)."""

    p5: OptionalFinite
    p25: OptionalFinite
    p50: OptionalFinite
    p75: OptionalFinite
    p95: OptionalFinite

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        values = [self.p5, self.p25, self.p50, self.p75, self.p95]
        if all(v is None for v in values):
            return self
        if any(v is None for v in values):
            raise ValueError("percentiles : tous renseignés ou tous null")
        known = [v for v in values if v is not None]
        if any(later < earlier for earlier, later in pairwise(known)):
            raise ValueError("percentiles non croissants")
        return self


class SimulationConfig(_Contract):
    """Configuration de simulation utilisée (copie de `BacktestConfig`, F04 R17, F05 R4)."""

    initial_capital: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    commission_fixed: NonNegativeFinite
    commission_pct: NonNegativeFinite
    slippage_bps: NonNegativeFinite
    min_rebalance: Annotated[float, Field(ge=0, lt=1, allow_inf_nan=False)]
    risk_free_rate: Annotated[float, Field(allow_inf_nan=False)]
    train_years: Annotated[int, Field(ge=1)]


class BaselineRun(_Contract):
    """Métriques d'une baseline sur la période de référence."""

    strategy_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\-]+$")]
    type: str
    seed: Annotated[int, Field(ge=0)] | None
    metrics: Metrics


class RandomDistribution(_Contract):
    """Distribution des métriques des random traders, une valeur par seed (F05 R13, R14)."""

    p_trade: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
    seeds: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1)]
    metrics: dict[MetricName, list[OptionalFinite]]
    percentiles: dict[MetricName, PercentileSummary]

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if len(set(self.seeds)) != len(self.seeds):
            raise ValueError("`seeds` : valeurs uniques attendues")
        expected = set(Metrics.model_fields)
        for name, mapping in (("metrics", self.metrics), ("percentiles", self.percentiles)):
            missing = sorted(expected - set(mapping))
            if missing:
                raise ValueError(f"`random.{name}` : métriques manquantes {missing}")
        for metric, values in self.metrics.items():
            if len(values) != len(self.seeds):
                raise ValueError(f"`random.metrics.{metric}` : une valeur par seed attendue")
        return self


class BaselinesFile(_Contract):
    """Backtests de référence — `data/backtests/baselines.json` (contrat §8, ADR 0003)."""

    schema_version: Literal[1]
    generated_at: UtcDatetime
    git_sha: GitSha | None
    data_hash: DataHash
    period: tuple[date, date]
    config: SimulationConfig
    baselines: list[BaselineRun]
    random: RandomDistribution

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        start, end = self.period
        if start > end:
            raise ValueError("`period` : début postérieur à la fin")
        ids = [run.strategy_id for run in self.baselines]
        if ids != sorted(set(ids)):
            raise ValueError("`baselines` : `strategy_id` uniques, triés")
        if "buy_hold" not in ids:
            raise ValueError("`baselines` : `buy_hold` obligatoire (référence de P3)")
        return self


# --- Registre de modèles — `models/registry/` (contrat §5, F06) ---------------------------------

FamilyName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
FeatureName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Probability = Annotated[float, Field(gt=0, lt=1, allow_inf_nan=False)]

ModelStatus = Literal["candidate", "champion", "retired"]
PromotionCondition = Literal["beats_champion", "random_percentile", "excess_vs_buy_hold"]

#: Nombre maximal de classes de calibration (déciles, F06 R4).
CALIBRATION_BINS: Final = 10


def _model_id_matches(model_id: str, family: str, session: date) -> bool:
    """`model_id` appartient à `family` et porte la date de `session` (F06 R6)."""
    return model_id == f"{family}_{session:%Y%m%d}_{model_id[-6:]}"


def _check_period(name: str, period: tuple[date, date]) -> None:
    if period[0] > period[1]:
        raise ValueError(f"`{name}` : début postérieur à la fin")


class ModelParams(_Contract):
    """Paramètres de l'entrée `ml_classifier` recopiés dans la model card (sauf `family` et
    `seed`)."""

    h: Annotated[int, Field(ge=1)]
    threshold: Annotated[float, Field(allow_inf_nan=False)]
    buy_threshold: Probability
    sell_threshold: Probability
    max_weight: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
    test_months: Annotated[int, Field(ge=1)]
    val_months: Annotated[int, Field(ge=1)]
    hyperparams: dict[str, JsonValue]

    @model_validator(mode="after")
    def _thresholds(self) -> Self:
        if not self.sell_threshold <= 0.5 <= self.buy_threshold:
            raise ValueError("seuils : 0 < sell_threshold <= 0.5 <= buy_threshold < 1 attendu")
        return self


class SegmentInfo(_Contract):
    """Segment du walk-forward (F04 R20) et nombre d'itérations retenu pour son modèle (F06 R3)."""

    train_start: date
    train_end: date
    test_start: date
    test_end: date
    n_iter: PositiveInt

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.train_start <= self.train_end < self.test_start <= self.test_end:
            raise ValueError("segment : train_start <= train_end < test_start <= test_end attendu")
        return self


class MlMetrics(_Contract):
    """Métriques ML sur les prédictions out-of-sample (F06 R4) ; `auc` à `null` si une seule
    classe."""

    auc: Annotated[float | None, Field(ge=0, le=1, allow_inf_nan=False)]
    log_loss: NonNegativeFinite
    accuracy: UnitFloat
    n_predictions: PositiveInt
    positive_rate: UnitFloat


class CalibrationBin(_Contract):
    """Classe de calibration : `p` moyen prédit, fréquence observée du label, effectif."""

    p_mean: UnitFloat
    observed: UnitFloat
    n: PositiveInt


class OosMetrics(_Contract):
    """Métriques out-of-sample : financières (F04 R18), ML et calibration (F06 R4)."""

    financial: Metrics
    ml: MlMetrics
    calibration: Annotated[list[CalibrationBin], Field(min_length=1, max_length=CALIBRATION_BINS)]

    @model_validator(mode="after")
    def _calibration_covers_predictions(self) -> Self:
        if sum(b.n for b in self.calibration) != self.ml.n_predictions:
            raise ValueError("calibration : la somme des effectifs doit valoir n_predictions")
        return self


class ModelCard(_Contract):
    """Fiche immuable d'un modèle — `models/registry/{model_id}/model_card.json` (contrat §5).

    Aucun statut : il vit dans `registry.json` (F06 R6).
    """

    schema_version: Literal[1]
    model_id: ModelId
    family: FamilyName
    created_at: UtcDatetime
    session: date
    git_sha: GitSha | None
    data_hash: DataHash
    recipe_hash: DataHash
    feature_set_version: PositiveInt
    features: Annotated[list[FeatureName], Field(min_length=1)]
    seed: Annotated[int, Field(ge=0)]
    params: ModelParams
    backtest_config: SimulationConfig
    train_period: tuple[date, date]
    n_iter: PositiveInt
    oos_period: tuple[date, date]
    segments: Annotated[list[SegmentInfo], Field(min_length=1)]
    metrics_oos: OosMetrics

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        if not _model_id_matches(self.model_id, self.family, self.session):
            raise ValueError("`model_id` : `{family}_{session:%Y%m%d}_{6 hex}` attendu")
        if len(set(self.features)) != len(self.features):
            raise ValueError("`features` : noms uniques attendus")
        _check_period("train_period", self.train_period)
        _check_period("oos_period", self.oos_period)
        if self.train_period[1] != self.session or self.oos_period[1] != self.session:
            raise ValueError("`train_period` et `oos_period` doivent finir à `session`")
        for earlier, later in pairwise(self.segments):
            if later.test_start <= earlier.test_end:
                raise ValueError("`segments` : segments de test croissants, sans chevauchement")
        if (self.segments[0].test_start, self.segments[-1].test_end) != self.oos_period:
            raise ValueError("`oos_period` : du début du premier segment à la fin du dernier")
        return self


class OosEquityFile(_Contract):
    """Courbe d'equity out-of-sample du walk-forward — `{model_id}/oos_equity.json` (contrat §5)."""

    schema_version: Literal[1]
    model_id: ModelId
    equity_curve: Annotated[list[EquityPoint], Field(min_length=1)]

    @model_validator(mode="after")
    def _dates_increasing(self) -> Self:
        if any(b[0] <= a[0] for a, b in pairwise(self.equity_curve)):
            raise ValueError("`equity_curve` : dates strictement croissantes")
        return self


class PromotionResult(_Contract):
    """Résultat de l'évaluation d'un candidat par `th promote` (F06 R5, R7, R8)."""

    evaluated_on: date
    promoted: bool
    random_percentile: Annotated[float | None, Field(ge=0, le=1, allow_inf_nan=False)]
    common_period: tuple[date, date] | None
    sharpe_common: OptionalFinite
    champion_sharpe_common: OptionalFinite
    refresh: bool
    failed: list[PromotionCondition]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len(set(self.failed)) != len(self.failed):
            raise ValueError("`failed` : conditions uniques")
        if self.promoted == bool(self.failed):
            raise ValueError("`promoted` vrai si et seulement si aucune condition n'a échoué")
        if self.common_period is not None:
            _check_period("common_period", self.common_period)
        return self


class RegistryModel(_Contract):
    """Entrée d'un modèle dans le registre ; `promotion` à `null` tant qu'il n'est pas évalué."""

    model_id: ModelId
    session: date
    status: ModelStatus
    deleted: bool = False
    promotion: PromotionResult | None

    @model_validator(mode="after")
    def _deleted_is_retired(self) -> Self:
        if self.deleted and self.status != "retired":
            raise ValueError("un modèle supprimé (rétention, F06 R10) doit être `retired`")
        return self


class FamilyRegistry(_Contract):
    """Modèles d'une famille, triés par séance puis `model_id` ; au plus un champion."""

    champion: ModelId | None
    models: list[RegistryModel]

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        ids = [m.model_id for m in self.models]
        if len(set(ids)) != len(ids):
            raise ValueError("`models` : `model_id` uniques")
        keys = [(m.session, m.model_id) for m in self.models]
        if keys != sorted(keys):
            raise ValueError("`models` : triés par `session` puis `model_id`")
        champions = [m.model_id for m in self.models if m.status == "champion"]
        if len(champions) > 1:
            raise ValueError("au plus un `champion` par famille")
        if (champions[0] if champions else None) != self.champion:
            raise ValueError("`champion` : doit désigner le modèle de statut `champion`")
        return self


class ChampionChange(_Contract):
    """Changement de champion (lu par F07 pour l'événement `model_switch`)."""

    session: date
    family: FamilyName
    from_model_id: ModelId | None
    to_model_id: ModelId


class Registry(_Contract):
    """Index des modèles — `models/registry/registry.json` (contrat §5) ; seule source du statut."""

    schema_version: Literal[1]
    families: dict[FamilyName, FamilyRegistry]
    history: list[ChampionChange]

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        for family, entry in self.families.items():
            for model in entry.models:
                if not _model_id_matches(model.model_id, family, model.session):
                    raise ValueError(f"`{model.model_id}` : n'appartient pas à `{family}`")
        if any(b.session < a.session for a, b in pairwise(self.history)):
            raise ValueError("`history` : ordre chronologique attendu")
        last: dict[str, str] = {}
        for change in self.history:
            family_entry = self.families.get(change.family)
            if family_entry is None:
                raise ValueError(f"`history` : famille inconnue `{change.family}`")
            known = {m.model_id for m in family_entry.models}
            if change.to_model_id not in known or (
                change.from_model_id is not None and change.from_model_id not in known
            ):
                raise ValueError("`history` : modèle absent de sa famille")
            last[change.family] = change.to_model_id
        for family, entry in self.families.items():
            if last.get(family) != entry.champion:
                raise ValueError(f"`{family}` : champion différent du dernier changement")
        return self


# --- `models.json` (contrat §7, F08 R18) -------------------------------------------------------


class ExportBaseline(BaselineRun):
    """Baseline de `baselines.json` (§8) et son rang dans la distribution des random traders."""

    random_percentile: Annotated[float | None, Field(ge=0, le=1, allow_inf_nan=False)]


class RandomSummary(_Contract):
    """Distribution des random traders réduite à ses percentiles, une entrée par métrique."""

    p_trade: Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
    n_seeds: PositiveInt
    percentiles: dict[MetricName, PercentileSummary]

    @model_validator(mode="after")
    def _complete(self) -> Self:
        missing = sorted(set(Metrics.model_fields) - set(self.percentiles))
        if missing:
            raise ValueError(f"`percentiles` : métriques manquantes {missing}")
        return self


class ReferenceSummary(_Contract):
    """Backtests de référence (§8) : période, baselines (toutes, P3) et distribution random."""

    period: tuple[date, date]
    generated_at: UtcDatetime
    baselines: list[ExportBaseline]
    random: RandomSummary

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _check_period("period", self.period)
        ids = [run.strategy_id for run in self.baselines]
        if ids != sorted(set(ids)):
            raise ValueError("`baselines` : `strategy_id` uniques, triés")
        return self


class ExportModel(_Contract):
    """Modèle non supprimé du registre : statut, promotion (§5) et model card complète."""

    status: ModelStatus
    promotion: PromotionResult | None
    card: ModelCard


class ExportFamily(_Contract):
    """Famille du registre ; `models` par séance décroissante puis `model_id`."""

    family: FamilyName
    champion: ModelId | None
    models: list[ExportModel]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if any(model.card.family != self.family for model in self.models):
            raise ValueError("model card d'une autre famille")
        keys = [(model.card.session, model.card.model_id) for model in self.models]
        if len(set(keys)) != len(keys) or keys != sorted(keys, reverse=True):
            raise ValueError("`models` : séance décroissante puis `model_id`, sans doublon")
        champions = [m.card.model_id for m in self.models if m.status == "champion"]
        if champions != ([] if self.champion is None else [self.champion]):
            raise ValueError("`champion` : doit désigner l'unique modèle de statut `champion`")
        return self


class ModelsFile(_Contract):
    """`models.json` (R18, contrat §7) ; toujours produit, vide sans source (Q13)."""

    schema_version: Literal[1]
    ranking_metric: MetricName
    reference: ReferenceSummary | None
    families: list[ExportFamily]

    @model_validator(mode="after")
    def _families_sorted(self) -> Self:
        names = [family.family for family in self.families]
        if names != sorted(set(names)):
            raise ValueError("`families` : noms uniques, triés")
        return self


# --- Génération des JSON Schemas (`th schemas`) -------------------------------------------------

JSON_SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"

# Nom du contrat -> modèle ; fichier généré : `schemas/{nom}.schema.json`.
SCHEMA_MODELS: Final[dict[str, type[BaseModel]]] = {
    "prices": PricesFile,
    "run_report": RunReport,
    "signals": SignalsFile,
    "portfolio": PortfolioFile,
    "export_manifest": ManifestFile,
    "export_ticker": TickerFile,
    "export_overview": OverviewFile,
    "export_health": HealthFile,
    "export_portfolio": PortfolioExportFile,
    "export_models": ModelsFile,
    "baselines": BaselinesFile,
    "model_card": ModelCard,
    "oos_equity": OosEquityFile,
    "registry": Registry,
}


def render_json_schemas() -> dict[str, str]:
    """Texte de chaque JSON Schema, par nom de fichier. Rendu déterministe :
    indentation 2, UTF-8 non échappé, fins de ligne LF, saut de ligne final."""
    rendered: dict[str, str] = {}
    for name, model in SCHEMA_MODELS.items():
        schema = {"$schema": JSON_SCHEMA_DIALECT, **model.model_json_schema()}
        rendered[f"{name}.schema.json"] = json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
    return rendered


def write_json_schemas(out_dir: Path) -> list[Path]:
    """Écrit les JSON Schemas dans `out_dir` (créé si besoin) ; renvoie les chemins écrits.

    Fichiers générés (pas des données) : écriture directe, ils sont régénérables à l'identique.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, text in render_json_schemas().items():
        path = out_dir / filename
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written
