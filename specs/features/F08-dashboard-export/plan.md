# Plan — F08 Export des données pour le dashboard

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.
> **Portée** : ce plan détaille les exigences `[M1]`. Les exigences `[M3]` (R16–R18 et la partie M3 de R19) ne sont
> qu'esquissées : leur conception dépend des pré-requis de contrat listés dans la spec. Le plan sera complété avant le
> découpage des tâches M3. **Complété le 2026-12-07 : voir « Plan M3 » en fin de fichier.**

## Résumé de l'approche
F08 ajoute la commande `th export`, qui lit les données du dépôt **sans les modifier** et produit les fichiers du
contrat §7 dans un dossier reconstruit à chaque run. Le code suit le découpage déjà en place (pur / effets de bord) :

1. **`features/indicators.py`** (nouveau, **pur**, `numpy` seul) : `sma`, `bollinger`, `rsi_wilder` sur des tableaux
   `float64`, `NaN` pendant le warm-up. F03 le reprendra et l'étendra.
2. **`schemas.py`** : modèles des fichiers d'export (`ManifestFile`, `TickerFile`, `OverviewFile`, `HealthFile`) et
   modèle `SignalsFile` du contrat §4 (lu pour les marqueurs, voir question 1). `th schemas` génère leurs JSON Schemas.
3. **`export/build.py`** (nouveau, **pur**) : construit chaque modèle d'export à partir de données déjà chargées
   (prix, rapports, signaux), applique la grille d'arrondi, sérialise en JSON minifié et calcule les empreintes.
4. **`export/dashboard.py`** (nouveau, effets de bord) : lit et valide les fichiers source, appelle `build`, puis écrit
   tous les fichiers dans un dossier temporaire qui remplace le dossier de sortie.
5. **`cli.py`** : commande `export` (option `--out`, codes de sortie, résumé), horloge et `git_sha` injectables.
6. **Dashboard** : `json-schema-to-typescript` génère `dashboard/src/types/*.ts` depuis `schemas/`, types commités et
   contrôlés en CI.

**Rendu en mémoire, puis écriture.** Tous les fichiers sont d'abord rendus en octets (≈ 10 Mo pour 21 tickers). Le
manifest est construit en dernier, à partir des octets des autres fichiers (empreintes et tailles exactes). Rien n'est
écrit sur disque tant qu'une source est invalide : un échec de lecture ne peut donc pas toucher le dossier de sortie.

**Chaque modèle est validé à la construction.** Les fichiers sont produits via `Model.model_validate(...)` puis
`model_dump(mode="json")` : un fichier non conforme à son contrat ne peut pas être écrit (R1). Les flottants des
modèles d'export refusent `NaN` et les infinis (`allow_inf_nan=False`), et la sérialisation utilise
`json.dumps(..., allow_nan=False)` : double barrière pour R8 et R14.

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | Indicateurs à fenêtres **passées** uniquement : `sliding_window_view` sur `x[t-n+1..t]` pour SMA et Bollinger, récurrence avant pour le RSI. Test de propriété hypothesis : indicateur à `t` sur la série tronquée à `t` == sur la série complète (R8). Aucune barre au-delà de la dernière date stockée n'est inventée. |
| P2 | Aucun en M1 | En M3, les métriques live sont calculées par `backtest/metrics.py`, jamais réimplémentées dans `export/` (R17). |
| P3 | M3 | Baselines toujours présentes dans `leaderboard` et `models.json` (R16), test dédié. En M1 : `leaderboard` vide mais typé. |
| P4 | Moyen | Aucune stochasticité dans l'export. Sortie déterministe octet pour octet à entrées, horloge et `git_sha` égaux (R15) : listes triées explicitement, ordre des champs fixé par les modèles. Le générateur de données synthétiques des tests prend un `numpy.random.Generator` seedé. `git_sha` journalisé dans le manifest. |
| P5 | **Fort** | Chaque fichier d'export est conforme à un modèle pydantic et à un JSON Schema de `schemas/` (R1, R4). Sources validées par leur contrat (`PricesFile`, `RunReport`, `SignalsFile`) : une source invalide fait échouer l'export (R13). `dashboard/public/data/` reste ignoré par git (déjà dans `.gitignore`). Aucune écriture dans `data/`. |
| P6 | Moyen | Cible < 30 s pour 20 tickers × 15 ans (R19), estimée à quelques secondes (indicateurs numpy, ≈ 80 000 barres). Aucun réseau, aucun secret. |
| P7 | Moyen | Dossier temporaire voisin puis remplacement : en cas d'échec, l'ancien export reste en place et le temporaire est supprimé (R2). Toutes les sources invalides sont listées sur stderr en une fois. |
| P8 | M3 | `latest_signals` porte `model_id` et `sharpe_oos`, le manifest relie chaque stratégie à son modèle et à sa performance (R16). Le bandeau lui-même relève de F09. |
| P9 | Fort | `mypy --strict` (numpy est typé). Fonctions pures testées unitairement (`indicators`, `build`) ; orchestration testée sur dossiers temporaires. Types TS stricts générés (R5). Tests sous `--disable-socket`. |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `src/tradinghelper/features/__init__.py` | créer | Paquet `features` (vide). |
| `src/tradinghelper/features/indicators.py` | créer | `sma`, `bollinger`, `rsi_wilder` (R7, R8). |
| `src/tradinghelper/schemas.py` | modifier | Modèles `Signal`, `SignalsFile` (§4) ; modèles d'export (§7) ; `SCHEMA_MODELS` étendu. |
| `schemas/signals.schema.json`, `schemas/export_manifest.schema.json`, `schemas/export_ticker.schema.json`, `schemas/export_overview.schema.json`, `schemas/export_health.schema.json` | générer | Via `uv run th schemas` (R4). |
| `src/tradinghelper/export/__init__.py` | créer | Paquet `export` (vide). |
| `src/tradinghelper/export/build.py` | créer | Construction pure des modèles, arrondis, rendu minifié, empreintes (R6, R9–R12, R14, R15). |
| `src/tradinghelper/export/dashboard.py` | créer | Lecture des sources, garde-fous sur `--out`, rendu de tous les fichiers, remplacement du dossier, `git_sha` (R1–R3, R13). |
| `src/tradinghelper/cli.py` | modifier | Commande `export` ; points d'injection `_now` (existant) et `_git_sha` (nouveau). |
| `pyproject.toml`, `uv.lock` | modifier | `numpy` en dépendance directe ; `hypothesis` et `jsonschema` en dépendances de dev. |
| `dashboard/package.json`, `dashboard/package-lock.json` | modifier | devDependency `json-schema-to-typescript` ; script `gen:types`. |
| `dashboard/scripts/gen-types.mjs` | créer | Génère `src/types/{nom}.ts` pour chaque `../schemas/*.schema.json` ; sortie déterministe avec en-tête « généré, ne pas modifier ». |
| `dashboard/src/types/*.ts` | générer | Types TS commités (R5). |
| `dashboard/eslint.config.js` | modifier | Ignorer `src/types/` (code généré) ; il reste couvert par `npm run typecheck`. |
| `.github/workflows/ci.yml` | modifier | Job `dashboard` : étape `npm run gen:types && git diff --exit-code -- src/types` (R5). |
| `tests/synthetic.py` | créer | Générateur seedé de fichiers de prix valides (marche aléatoire géométrique, OHLC cohérents, arrondis à 4 décimales) pour N tickers × M séances NYSE (R19). |
| `tests/fixtures/export/` | créer | Fixtures figées : `indicators_reference.json` (valeurs calculées sans numpy, en fractions exactes), `signals/2026-11-19.json`, `2026-11-20.json`, `2026-11-23.json`, `latest.json`, rapports de run. |
| `tests/features/test_indicators.py` | créer | Valeurs de référence, cas limites, warm-up, propriété anti-look-ahead (R7, R8). |
| `tests/export/test_build.py` | créer | Construction de chaque fichier, arrondis, marqueurs, santé, manifest, déterminisme (R6, R9–R12, R14, R15). |
| `tests/export/test_dashboard.py` | créer | Scénarios sur dossiers temporaires : M1 prix seuls, sources invalides, remplacement du dossier, orphelins, lecture seule, taille et durée (R1–R3, R13, R19). |
| `tests/test_cli_export.py` | créer | Codes de sortie, stdout/stderr, `--out`, `TH_DATA_DIR`, `GITHUB_SHA` (R3, R11). |
| `tests/test_schemas.py` | modifier | Modèles d'export et `SignalsFile` ; validation des sorties par `jsonschema` (R1, R4). |
| `specs/02-architecture.md` | modifier | Arborescence : `export/build.py`, `features/indicators.py` déjà prévu. |
| `CLAUDE.md` | modifier | `export/build.py` parmi les modules purs, `export/dashboard.py` parmi les modules à effets de bord ; commande `uv run th export [--out DIR]`. |
| `README.md` | modifier | Section `th export` (usage local avec `npm run dev`). |

## Interfaces / signatures
```python
# src/tradinghelper/features/indicators.py   (pur, numpy uniquement)
FloatArray = npt.NDArray[np.float64]

def sma(x: FloatArray, n: int) -> FloatArray: ...
    # moyenne de x[t-n+1..t] ; NaN pour t < n-1 ; ValueError si n < 1
def bollinger(x: FloatArray, n: int = 20, k: float = 2.0) -> tuple[FloatArray, FloatArray, FloatArray]: ...
    # (milieu, haut, bas) ; écart-type de population (ddof=0) sur la même fenêtre que sma(x, n)
def rsi_wilder(x: FloatArray, n: int = 14) -> FloatArray: ...
    # NaN pour t < n ; à t = n : moyennes simples des n premières hausses/baisses ; ensuite
    # avg = (avg_prev * (n-1) + valeur) / n ; perte moyenne nulle → 100 ; gain et perte nuls → 50
```

```python
# src/tradinghelper/schemas.py   (extraits)
Num = Annotated[float, Field(allow_inf_nan=False)]           # flottant d'export, jamais NaN/inf
Action = Literal["BUY", "HOLD", "SELL"]

class Signal(_Contract):                                      # contrat §4
    strategy_id: str
    symbol: Symbol
    action: Action
    confidence: Annotated[float, Field(ge=0, le=1)]
    target_weight: Annotated[float, Field(ge=0, le=1)]
    horizon_days: PositiveInt
    explanation: list[FeatureContribution] | None = None

class SignalsFile(_Contract):
    schema_version: Literal[1]
    date: date
    generated_at: UtcDatetime
    signals: list[Signal]

class ExportMarker(_Contract):
    date: date
    strategy_id: str
    action: Literal["BUY", "SELL"]
    confidence: Num

class TickerSeries(_Contract):
    date: list[date]
    open: list[Num]; high: list[Num]; low: list[Num]; close: list[Num]
    volume: list[NonNegativeInt]
    sma20: list[Num | None]; sma50: list[Num | None]; sma200: list[Num | None]
    bb_upper: list[Num | None]; bb_lower: list[Num | None]; rsi14: list[Num | None]
    # validateur : toutes les colonnes ont la longueur de `date`

class TickerFile(_Contract):
    schema_version: Literal[1]
    symbol: Symbol
    series: TickerSeries
    markers: list[ExportMarker]

class OverviewTicker(_Contract):
    symbol: Symbol
    last_close: Num
    change_1d: Num | None
    spark: Annotated[list[Num], Field(max_length=60)]

class LeaderboardRow(_Contract):                              # rempli en M3
    strategy_id: str
    kind: Literal["baseline", "model"]
    equity: Num
    return_30d: Num | None
    sharpe_oos: Num | None
    random_percentile: Num | None

class ExportSignal(Signal):                                   # rempli en M3 (P8)
    model_id: str | None
    sharpe_oos: Num | None

class Kpis(_Contract):
    best_strategy_30d: str | None

class OverviewFile(_Contract):
    schema_version: Literal[1]
    data_as_of: date | None
    tickers: list[OverviewTicker]
    leaderboard: list[LeaderboardRow]
    latest_signals: list[ExportSignal]
    kpis: Kpis

class ManifestTicker(_Contract):
    symbol: Symbol
    name: str
    sector: str | None
    benchmark: bool
    first_date: date
    last_date: date

class ManifestStrategy(_Contract):                            # rempli en M3
    id: str
    kind: Literal["baseline", "model"]
    model_id: str | None
    sharpe_oos: Num | None

class ManifestEntry(_Contract):
    path: str                                                 # relatif, séparateur "/"
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")]
    bytes: NonNegativeInt

class ManifestFile(_Contract):
    schema_version: Literal[1]
    generated_at: UtcDatetime
    data_as_of: date | None
    git_sha: Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")] | None
    currency: Literal["USD"]
    benchmark: Symbol
    tickers: list[ManifestTicker]
    strategies: list[ManifestStrategy]
    files: list[ManifestEntry]                                # validateur : triés par path, uniques

class HealthTicker(_Contract):
    symbol: Symbol
    last_date: date | None
    sessions_behind: NonNegativeInt | None
    stale: bool                                               # validateur : last_date None ⇒ stale

class HealthIngest(_Contract):
    exit_code: Literal[0, 1]
    ok: NonNegativeInt
    unchanged: NonNegativeInt
    failed: NonNegativeInt
    history_rewritten: list[Symbol]

class HealthValidate(_Contract):
    exit_code: Literal[0, 1]
    violations: NonNegativeInt
    warnings: NonNegativeInt

class HealthRun(_Contract):                                   # validate_by_name, comme RunReport
    session_date: date
    ingest: HealthIngest | None
    validate_: HealthValidate | None = Field(alias="validate")

class HealthFile(_Contract):
    schema_version: Literal[1]
    last_session: date
    tickers: list[HealthTicker]
    runs: Annotated[list[HealthRun], Field(max_length=10)]
    quality_warnings: Annotated[list[ValidateWarning], Field(max_length=100)]
    quality_warnings_truncated: NonNegativeInt

SCHEMA_MODELS = {"prices": ..., "run_report": ..., "signals": SignalsFile,
                 "export_manifest": ManifestFile, "export_ticker": TickerFile,
                 "export_overview": OverviewFile, "export_health": HealthFile}
```

```python
# src/tradinghelper/export/build.py   (pur)
PRICE_DECIMALS: Final = 4      # prix et indicateurs de prix
RSI_DECIMALS: Final = 2
RATIO_DECIMALS: Final = 4      # ratios, rendements, poids, confiances, métriques
MONEY_DECIMALS: Final = 2      # equity, cash (M3)
SPARK_LENGTH: Final = 60
HEALTH_RUNS: Final = 10
MAX_QUALITY_WARNINGS: Final = 100

@dataclass(frozen=True)
class SymbolMeta:
    symbol: str
    name: str
    sector: str | None
    benchmark: bool

def rounded(values: FloatArray, decimals: int) -> list[float | None]: ...    # NaN → None
def build_ticker(prices: PricesFile, markers: Sequence[ExportMarker]) -> TickerFile: ...
def collect_markers(signals: Sequence[SignalsFile], symbols: Set[str]) -> dict[str, list[ExportMarker]]: ...
    # BUY/SELL seulement, symboles exportés seulement, triés (date, strategy_id)
def compute_data_as_of(last_dates: Mapping[str, date]) -> date | None: ...
def build_overview(prices: Mapping[str, PricesFile], data_as_of: date | None) -> OverviewFile: ...
def build_health(targets: Sequence[str], last_dates: Mapping[str, date], reports: Sequence[RunReport],
                 *, session: date, calendar: NyseCalendar) -> HealthFile: ...
def build_manifest(universe: UniverseConfig, metas: Sequence[SymbolMeta], prices: Mapping[str, PricesFile],
                   files: Mapping[str, bytes], *, generated_at: datetime, git_sha: str | None,
                   data_as_of: date | None) -> ManifestFile: ...
def render(model: BaseModel) -> bytes: ...
    # json.dumps(model.model_dump(mode="json", by_alias=True), separators=(",", ":"),
    #            ensure_ascii=False, allow_nan=False).encode("utf-8")
def digest(content: bytes) -> str: ...                                      # sha256 hex[:16]
```

```python
# src/tradinghelper/export/dashboard.py
MANIFEST: Final = "manifest.json"

@dataclass(frozen=True)
class SourceProblem:
    path: Path
    reason: str

class ExportSourceError(Exception):          # → code 1 ; liste de tous les fichiers fautifs
    problems: list[SourceProblem]

class ExportTargetError(Exception): ...      # --out dangereux → code 2

@dataclass(frozen=True)
class Sources:
    prices: dict[str, PricesFile]            # symboles exportés seulement, ordre de universe_targets
    reports: list[RunReport]                 # 10 plus récents, session_date décroissante
    signals: list[SignalsFile]               # data/signals/YYYY-MM-DD.json, triés par date

@dataclass(frozen=True)
class ExportOutcome:
    out: Path
    sizes: dict[str, int]                    # path -> octets, manifest compris
    data_as_of: date | None

def read_sources(universe: UniverseConfig, data_root: Path) -> Sources: ...  # ExportSourceError
def render_files(universe: UniverseConfig, sources: Sources, *, calendar: NyseCalendar,
                 now: datetime, git_sha: str | None) -> dict[str, bytes]: ...
def check_target(out: Path, *, data_root: Path, repo_root: Path) -> None: ...  # ExportTargetError
def replace_dir(out: Path, files: Mapping[str, bytes]) -> None: ...
def resolve_git_sha(environ: Mapping[str, str], repo_root: Path) -> str | None: ...
def export(universe: UniverseConfig, *, data_root: Path, out: Path, repo_root: Path,
           calendar: NyseCalendar, now: Callable[[], datetime], git_sha: str | None) -> ExportOutcome: ...
```

```python
# src/tradinghelper/cli.py
def _git_sha() -> str | None: ...            # point d'injection : resolve_git_sha(os.environ, find_repo_root())

@app.command()
def export(ctx: typer.Context, out: Path | None = None) -> None: ...
    # défaut : find_repo_root() / "dashboard" / "public" / "data"
```

### Algorithme de `export`
1. `check_target(out)` : refus (code 2) si `out` est la racine du dépôt, un de ses parents, ou s'il est égal à
   `data_root` ou le contient ; refus aussi si `out` existe, n'est pas vide et ne contient pas `manifest.json`
   (ce n'est pas un export précédent). Garde-fou contre la suppression accidentelle d'un dossier (voir question 2).
2. `read_sources` : pour chaque cible de `universe_targets` ayant un fichier, `storage.read_prices` ; les dix
   rapports `data/runs/YYYY-MM-DD.json` les plus récents, validés par `RunReport` ; tous les `data/signals/YYYY-MM-DD.json`
   (hors `latest.json`), validés par `SignalsFile`. Les fichiers dont le nom ne suit pas le motif sont ignorés.
   Tous les problèmes sont accumulés, puis `ExportSourceError` est levée s'il y en a.
3. `S = calendar.last_closed_session(now())`, `data_as_of = compute_data_as_of(...)`.
4. `render_files` : `tickers/{SYMBOL}.json` pour chaque symbole exporté, `overview.json`, `health.json`, puis
   `manifest.json` à partir des octets des autres fichiers.
5. `replace_dir` : `tempfile.mkdtemp(dir=out.parent, prefix=f".{out.name}.")`, écriture de tous les fichiers, puis
   `out` → `out.parent/.{out.name}.old-…`, temporaire → `out`, suppression de l'ancien. Toute exception supprime le
   temporaire et restaure `out` s'il avait déjà été déplacé.
6. CLI : en cas d'`ExportSourceError`, une ligne `chemin: raison` par fichier sur stderr et code 1. Sinon, résumé sur
   stdout (nombre de fichiers, taille totale, plus gros fichier, `data_as_of`) et code 0.

### Construction d'une fiche ticker
`close = np.asarray([bar[4] for bar in bars])` ; `sma(close, 20|50|200)`, `bollinger(close)` (seuls haut et bas sont
gardés), `rsi_wilder(close)`. Colonnes OHLC et volume recopiées depuis les barres (déjà arrondies à 4 décimales
par F01). Indicateurs de prix arrondis via `np.round(x, 4)`, RSI via `np.round(x, 2)`, `NaN` → `None`. `adj_close`
n'est pas exporté (R6).

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `export()`, validation par `model_validate` à la construction ; aucune écriture hors `out` | `tests/export/test_dashboard.py::test_prices_only_repo_exports_m1_files` ; `::test_sources_untouched` (SHA-256 avant/après de `data/`) ; `tests/test_schemas.py::test_export_outputs_match_json_schemas` (`jsonschema` Draft 2020-12 sur chaque fichier produit) ; `pytest --disable-socket` |
| R2 | `replace_dir`, dossier temporaire voisin | `test_dashboard.py::test_stale_file_removed_after_export`, `::test_failure_during_write_keeps_previous_export` (monkeypatch d'une écriture qui lève), `::test_no_temp_dir_left_after_failure` |
| R3 | `ExportSourceError` / `ExportTargetError` / `ConfigError` → codes 1 / 2 / 2 ; résumé stdout | `tests/test_cli_export.py::test_corrupted_price_file_exits_1_and_names_file`, `::test_all_bad_sources_listed`, `::test_config_error_exits_2`, `::test_custom_out_and_data_dir`, `::test_summary_on_stdout` ; `test_dashboard.py::test_out_unchanged_when_source_invalid` |
| R4 | Modèles d'export et `SignalsFile` dans `schemas.py`, `SCHEMA_MODELS` étendu | `tests/test_schemas.py::test_generated_schemas_match_committed` (existant), `::test_ticker_series_lengths_must_match`, `::test_manifest_files_sorted_and_unique`, `::test_health_run_validate_alias_roundtrip`, `::test_export_floats_reject_nan` |
| R5 | `gen-types.mjs`, types commités, étape CI | CI : `npm run gen:types && git diff --exit-code -- src/types`, puis `npm run typecheck` ; vérification manuelle locale à la tâche concernée |
| R6 | `build_ticker` (colonnes, benchmark compris, sans milieu de Bollinger ni `adj_close`) | `test_build.py::test_ticker_columns_and_lengths`, `::test_benchmark_ticker_exported` ; `test_dashboard.py::test_prices_only_repo_exports_m1_files` |
| R7 | `indicators.sma`, `bollinger`, `rsi_wilder` | `tests/features/test_indicators.py::test_reference_values` (fixture tableur, 1e-4), `::test_bollinger_population_std`, `::test_rsi_flat_series_is_50`, `::test_rsi_strictly_increasing_is_100`, `::test_invalid_window_raises` |
| R8 | Fenêtres passées, `NaN` → `None`, `allow_inf_nan=False` | `test_indicators.py::test_warmup_lengths[sma20=19\|sma50=49\|sma200=199\|bb=19\|rsi=14]`, `::test_no_lookahead` (hypothesis, séries aléatoires et `t` quelconque), `::test_short_series_all_nan` ; `test_build.py::test_short_history_sma200_all_null`, `::test_no_nan_in_output` |
| R9 | `collect_markers`, lecture `data/signals/` | `test_build.py::test_markers_buy_sell_only_sorted`, `::test_markers_ignore_unexported_symbols` ; `test_dashboard.py::test_signals_fixture_markers_on_aapl`, `::test_no_signals_dir_empty_markers`, `::test_latest_json_not_read_as_marker` |
| R10 | `build_overview` | `test_build.py::test_overview_spark_60_values`, `::test_overview_short_history_spark`, `::test_change_1d`, `::test_change_1d_null_single_bar` |
| R11 | `build_manifest`, `digest`, `resolve_git_sha`, `compute_data_as_of` | `test_build.py::test_manifest_hashes_match_files`, `::test_manifest_excludes_itself`, `::test_benchmark_meta_name_symbol_sector_null`, `::test_data_as_of_is_min_last_date`, `::test_data_as_of_null_without_files` ; `test_dashboard.py::test_git_sha_from_env`, `::test_git_sha_null_outside_git` ; `test_cli_export.py::test_generated_at_uses_injected_clock` |
| R12 | `build_health` | `test_build.py::test_health_missing_file_ticker`, `::test_health_stale_boundary[S-3→false\|S-4→true]`, `::test_health_keeps_10_most_recent_runs_sorted`, `::test_health_summarises_last_execution_of_each_section`, `::test_health_quality_warnings_truncated_at_100` |
| R13 | `read_sources` : absent → vide, invalide → `ExportSourceError` | `test_dashboard.py::test_missing_optional_dirs_give_empty_sections`, `::test_invalid_signals_file_fails`, `::test_invalid_recent_run_report_fails`, `::test_orphan_price_file_not_exported` |
| R14 | Constantes d'arrondi, `rounded`, `render` | `test_build.py::test_rounding_grid` (parcours de chaque fichier : décimales par catégorie, NVDA 2010 à ~0,1 $ garde 4 décimales), `::test_render_is_minified_utf8`, `::test_schema_version_in_every_file` |
| R15 | Tris explicites, rendu canonique, horloge et `git_sha` injectés | `test_dashboard.py::test_two_exports_identical_bytes` |
| R16 | **M3** — esquisse : `build_overview` étendu (leaderboard, signaux enrichis), `ManifestStrategy` | **M3, à préciser** : `test_build.py::test_leaderboard_contains_all_baselines`, `::test_latest_signals_carry_model_and_perf` |
| R17 | **M3** — esquisse : `build_portfolio` s'appuyant sur `backtest/metrics.py` | **M3, à préciser** : `test_build.py::test_portfolio_metrics_equal_backtest_metrics`, `::test_model_switch_events_exported` |
| R18 | **M3** — esquisse : `build_models` (model cards, distribution, calibration) | **M3, à préciser** : `test_build.py::test_models_file_valid` |
| R19 | `tests/synthetic.py`, mesure du temps et des tailles | `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration` (tailles § 7, durée < 30 s) ; partie M3 à ajouter |

## Dépendances ajoutées
| Paquet | Version | Justification |
|---|---|---|
| `numpy` | `>=2.5` (2.5.5 déjà dans `uv.lock`) | Indicateurs vectorisés (R7). Aujourd'hui dépendance transitive de pandas ; l'importer directement impose de la déclarer. Aucun nouveau paquet installé. |
| `hypothesis` (dev) | dernière stable | Test de propriété anti-look-ahead exigé par un critère d'acceptation (R8) ; déjà prévue par `02-architecture.md` (« Tests »). |
| `jsonschema` (dev) | dernière stable | Le critère d'acceptation R1 exige une validation par le JSON Schema (Draft 2020-12) en plus de pydantic. Tests uniquement : le code de production reste sans `jsonschema` (décision F02 Q1). |
| `json-schema-to-typescript` (devDependency du dashboard) | dernière stable, épinglée par `package-lock.json` | Types TS générés depuis `schemas/` (R5), outil déjà nommé par `03-data-contracts.md`. Utilisé seulement au développement et en CI, absent du bundle. |

## Risques & mitigations
- **Taille de `tickers/*.json` proche de la cible** : estimation ≈ 105 octets par séance × 3 780 ≈ 400 Ko pour 500 Ko
  autorisés. Le générateur synthétique écrit toujours 4 décimales (pire cas, les vrais cours sont plus courts).
  Si la cible est dépassée, s'arrêter et proposer une modification de spec (ex. dates en décalages de séances) plutôt
  qu'improviser.
- **Suppression accidentelle d'un dossier par `--out`** : la reconstruction complète (R2) supprime l'ancien dossier.
  Mitigation : `check_target` (question 2) et tests dédiés.
- **Remplacement non atomique sous Windows** : deux renommages successifs, et un dossier ouvert (serveur Vite, explorateur)
  peut bloquer le renommage (`PermissionError`). Mitigation : restauration de l'ancien dossier en cas d'échec, message
  explicite ; en CI (Linux, dossier neuf), aucun conflit.
- **RSI sensible à l'implémentation** : variantes Wilder / moyenne simple / EMA. Mitigation : définition exacte dans la
  spec (R7) et valeurs de référence calculées indépendamment au tableur (fixture figée).
- **Accumulation flottante dans les fenêtres** : `sliding_window_view(...).mean()` plutôt qu'une somme cumulée, pour
  éviter la dérive sur 3 780 valeurs ; tolérance de test 1e-4, cohérente avec l'arrondi de sortie.
- **Types TS générés et lint strict** : le code généré peut contenir des signatures d'index (`RunReport` accepte des clés
  supplémentaires) refusées par `strictTypeChecked`. Mitigation : `src/types/` exclu d'eslint mais couvert par `tsc`.
- **`SignalsFile` défini avant F07** : F07 pourrait vouloir le changer. Mitigation : modèle strictement conforme au
  contrat §4 ; toute modification future passera par la règle `schema_version` (question 1).
- **Rapport de run invalide** : un rapport récent corrompu bloquerait le déploiement (R13). Seuls les dix rapports lus sont
  validés : un vieux rapport cassé n'a pas d'effet (question 4).
- **Durée du test de performance en CI** : génération de ≈ 80 000 barres + export ; estimation < 10 s, seuil 30 s.

## ADR
Aucun ADR requis : `export/dashboard.py` et `features/indicators.py` sont déjà prévus par `02-architecture.md` ;
`export/build.py` en est une précision (comme `data/quality.py` pour F02). La génération de types commités suit le
même schéma que `schemas/` (fichiers générés + contrôle de synchronisation en CI).

## Décisions (validées le 2026-11-24)
1. **`SignalsFile` défini par F08** : `Signal` et `SignalsFile` ajoutés à `schemas.py` dès M1, strictement selon le
   contrat §4, avec `schemas/signals.schema.json` ; F07 les réutilisera.
2. **Garde-fou sur `--out`** : code 2 si le dossier est la racine du dépôt ou l'un de ses parents, égal à `data_root` ou
   le contenant, ou non vide sans `manifest.json`. Précision de R2/R3, sans modification de la spec.
3. **Dépendances de dev** : `hypothesis` et `jsonschema` ajoutées (exigées par les critères d'acceptation).
4. **Rapports de run** : seuls les dix plus récents sont lus et validés ; un rapport plus ancien et corrompu est ignoré.
5. **Types TS** : générés pour tous les schémas de `schemas/`, commités, exclus d'eslint, couverts par `tsc`.
6. **Découpage** : pur dans `export/build.py`, effets de bord dans `export/dashboard.py` ; `CLAUDE.md` mis à jour.
7. **Portée** : les tâches ne couvrent que les exigences `[M1]` ; ce plan sera complété pour M3 une fois les pré-requis
   de contrat réglés.

## Questions pour l'humain
Aucune pour M1.

---

# Plan M3 — export complet (R16–R19, 2026-12-07)

> Généré par `/spec-plan F08 (partie M3)`. Complète le plan M1 ci-dessus sans le modifier : les modules, la lecture
> des sources, le rendu minifié et le remplacement du dossier restent tels quels. Validé le 2026-12-07.

## Résumé de l'approche M3
Les pré-requis de contrat §3, §4, §5 et §8 sont réglés (F04–F07). Il reste à **fixer les formats §7** de
`portfolios/{strategy_id}.json` et `models.json` (dernier pré-requis de la spec), puis à remplir les sections M3 :

1. **Nouvelles sources** (`export/dashboard.py`) : `data/portfolios/*.json` (`PortfolioFile`),
   `data/backtests/baselines.json` (`BaselinesFile`), `models/registry/registry.json` (`Registry`) et le
   `model_card.json` de chaque modèle non supprimé (`ModelCard`). Même règle que M1 (R13) : source absente → section
   vide, source invalide → code 1 avec la liste de tous les fichiers fautifs. Le registre est lu sous
   `models_dir()` (`TH_MODELS_DIR`), le reste sous `TH_DATA_DIR`.
2. **Stratégies exportées** : celles de `config/strategies.yaml` (actives ou non) qui ont un portefeuille. Un
   portefeuille orphelin (stratégie retirée de la config) n'est pas exporté, comme un fichier de prix orphelin.
   `kind = "model"` pour le type `ml_classifier`, `"baseline"` sinon.
3. **Construction pure** (`export/build.py`) : `build_portfolio`, `build_models`, `build_strategy_summaries`
   (leaderboard, stratégies du manifest, KPI) et `enrich_signals`. Les métriques live viennent de
   `backtest.metrics.compute`, les percentiles random de `backtest.ranking` : aucun calcul de métrique dans `export/`.
4. **Une seule fonction ajoutée au moteur** : `metrics.drawdown_series(equity)`, la courbe de drawdown, dont
   `_drawdown` dérive déjà le minimum. Ainsi la courbe exportée et `max_drawdown` ont une seule définition (R17).
5. **`health.json`** : résumé de la section `paper` du rapport de run (pré-requis F09 R22, voir point 2 à valider).

## Formats proposés (contrat §7, à reporter dans `03-data-contracts.md`)

### `portfolios/{strategy_id}.json` (`PortfolioExportFile`, < 200 Ko)
```json
{
  "schema_version": 1,
  "strategy_id": "lgbm_dir5",
  "kind": "model",
  "model_id": "lgbm_dir5_20261204_ab12cd",
  "inception": "2026-12-04",
  "initial_capital": 10000.0,
  "as_of": "2026-12-08",
  "cash": 7798.0,
  "equity": {
    "date":     ["2026-12-04", "2026-12-07", "2026-12-08"],
    "equity":   [10000.0, 10031.4, 9987.12],
    "drawdown": [0.0, 0.0, -0.0044]
  },
  "positions": [
    { "symbol": "AAPL", "qty": 10, "avg_cost": 220.1, "last_close": 223.34, "value": 2233.4, "weight": 0.2236 }
  ],
  "trades": [
    { "date": "2026-12-07", "symbol": "AAPL", "side": "BUY", "qty": 10, "price": 220.1, "fees": 1.0,
      "reason": "signal p=0.67", "realized_pnl": null }
  ],
  "trades_total": 1,
  "pending_orders": [
    { "decided_on": "2026-12-08", "symbol": "MSFT", "side": "BUY", "qty": 4, "reason": "signal p=0.61" }
  ],
  "events": [
    { "date": "2026-12-07", "type": "model_switch", "symbol": null, "value": null,
      "from_model_id": null, "to_model_id": "lgbm_dir5_20261204_ab12cd" }
  ],
  "events_total": 1,
  "metrics": { "total_return": -0.0013, "cagr": null, "sharpe": null, "max_drawdown": -0.0044, "…": "…" }
}
```
- `model_id` : champion courant de la famille (`registry.json`) pour une stratégie ML, `null` sans champion ou pour une
  baseline. `as_of` à `null` et colonnes vides tant qu'aucune séance n'a été simulée.
- `equity` en colonnes, comme `tickers/*` : `equity` est un montant (2 décimales), `drawdown = equity / max(equity
  jusqu'à t) − 1` (4 décimales, `metrics.drawdown_series`). La colonne `cash` du §3 n'est pas exportée : elle ne sert
  qu'à `exposure`, déjà dans `metrics`.
- `positions` : contrat §3, plus `value = qty × last_close` (montant) et `weight = value / equity` (ratio), triées par
  symbole. La part du cash vaut `cash / equity`, et l'affichage de F09 R20 se fait sans calcul de métrique.
- `trades` : les **250 plus récents** dans l'ordre du fichier, `trades_total` = nombre total. `events` : tous les
  `model_switch` et les **100 autres événements les plus récents**, dans l'ordre du fichier, avec `events_total`
  (point 3 à valider).
- `metrics` : `metrics.compute(equity_curve, trades, benchmark, reference, rf)` sur le portefeuille complet.
  `benchmark` = `adj_close` du benchmark, `reference` = courbe du portefeuille `buy_hold` s'il existe (sinon
  `excess_vs_buy_hold` vaut `null`), `rf` = `backtest.risk_free_rate`. Arrondies à 4 décimales, `max_drawdown_duration`
  reste entier.
- Arrondis : prix (`avg_cost`, `last_close`, `price`) 4 décimales ; montants (`initial_capital`, `cash`, `equity`,
  `value`, `fees`, `realized_pnl`) 2 ; ratios 4 ; quantités entières.

### `models.json` (`ModelsFile`, < 200 Ko)
```json
{
  "schema_version": 1,
  "ranking_metric": "sharpe",
  "reference": {
    "period": ["2015-01-05", "2026-12-04"],
    "generated_at": "2026-12-05T03:20:41Z",
    "baselines": [
      { "strategy_id": "buy_hold", "type": "buy_hold", "seed": null, "random_percentile": 0.97,
        "metrics": { "sharpe": 1.21, "cagr": 0.2895, "max_drawdown": -0.3312, "…": "…" } }
    ],
    "random": {
      "p_trade": 0.1, "n_seeds": 100,
      "percentiles": { "sharpe": { "p5": 0.41, "p25": 0.58, "p50": 0.66, "p75": 0.74, "p95": 0.88 }, "…": {} }
    }
  },
  "families": [
    {
      "family": "lgbm_dir5",
      "champion": null,
      "models": [
        { "status": "candidate", "promotion": { "evaluated_on": "2026-12-04", "promoted": false,
            "random_percentile": 0.99, "failed": ["excess_vs_buy_hold"], "…": "…" },
          "card": { "model_id": "lgbm_dir5_20261204_55c0e9", "…": "model card du §5, métriques arrondies" } }
      ]
    }
  ]
}
```
- `reference` : contenu de `baselines.json` (§8), `null` s'il est absent. Les baselines y sont **toutes**, triées
  (P3). `random_percentile` d'une baseline = `ranking.random_percentile(metrics.sharpe, random.metrics.sharpe)`.
  `random` garde les percentiles seulement (boîtes à moustaches F09 Q3), pas les valeurs par seed.
- `families` : une entrée par famille de `registry.json`, triées par nom. `models` = modèles **non supprimés**
  (`deleted: false`, au plus 5 plus le champion, F06 R10), par séance décroissante. Chaque modèle porte son statut,
  sa `promotion` (§5, `null` si non évalué) et sa model card complète (champs du §5, F09 R21), métriques et calibration
  arrondies à 4 décimales. `oos_equity.json` n'est pas exporté (≈ 60 Ko par modèle, non requis par R18 ni F09).
- Le fichier est **toujours produit**, avec `reference: null` et `families: []` sans source (point 4 à valider).

### Compléments des fichiers M1
- `overview.json` :
  - `leaderboard` : une ligne par stratégie exportée, triée par `strategy_id`. `equity` = dernière equity (`null`
    avant la première séance) ; `return_30d` (Définitions ci-dessous) ;
  - `sharpe_oos` et `random_percentile` : ceux du champion (model card, `promotion.random_percentile`) pour un modèle,
    ceux de `models.json.reference` pour une baseline, `null` sinon ;
  - `kpis.best_strategy_30d` : stratégie de plus grand `return_30d`, baselines comprises (égalité : plus petit
    `strategy_id`), `null` si aucune n'a de `return_30d` ;
  - `latest_signals` : signaux de `data/signals/latest.json` (absent → liste vide), dans leur ordre. `sharpe_oos` =
    Sharpe OOS de la model card de `model_id` pour un signal de modèle (`null` si la card a été supprimée), celui de la
    baseline dans `baselines.json` pour un signal de baseline (point 5 à valider).
- `manifest.json` : `strategies` = mêmes stratégies, mêmes `kind`, `model_id` et `sharpe_oos` que le leaderboard.
- `health.json` : `runs[].paper` = résumé de la dernière exécution `paper` du rapport (`exit_code`, `signal_date`,
  `signals_written`, nombre de stratégies par statut, identifiants en échec), `null` si absente.

### Définitions à ajouter à la spec
- **`return_30d`** = `equity(as_of) / equity(t₀) − 1`, où `t₀` est la dernière ligne de la courbe datée au plus tard
  `as_of − 30 jours calendaires`. Vaut `null` si le portefeuille a moins de 30 jours (point 1 à valider).
- **Stratégie exportée** : présente dans `config/strategies.yaml` et ayant un fichier `data/portfolios/{id}.json`.
- **`sharpe_oos`** : Sharpe hors échantillon de la stratégie : walk-forward pour un modèle (§5), période de référence
  de `baselines.json` pour une baseline (§8). Les deux périodes coïncident à données et `train_years` égaux (§5).

## Vérification constitution (M3)
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | Faible | L'export ne fait que relire des états déjà simulés ; aucune donnée future n'est utilisée. `return_30d` et le drawdown à `t` ne dépendent que des points `≤ t`. |
| P2 | **Fort** | Métriques live via `backtest.metrics.compute`, drawdown via `metrics.drawdown_series`, percentiles via `backtest.ranking`. Test : métriques exportées égales à `compute` sur la même courbe, et aucun calcul statistique dans `export/` (test de structure : `export/build.py` n'importe ni `numpy.percentile` ni de fonction de métrique hors `backtest`). |
| P3 | **Fort** | Toute baseline ayant un portefeuille figure dans `leaderboard` et `manifest.strategies` ; toutes celles de `baselines.json` dans `models.json` ; test dédié avec les 4 baselines. Le leaderboard n'est pas filtré par performance. |
| P4 | Moyen | Sortie déterministe (R15) : tris explicites (stratégies, familles, modèles), troncatures sur l'ordre du fichier. Le générateur de portefeuille synthétique utilise un `Generator` seedé. |
| P5 | **Fort** | Toutes les nouvelles sources sont validées par leur modèle (`PortfolioFile`, `BaselinesFile`, `Registry`, `ModelCard`). Une source invalide → code 1 (R13). Nouveaux schémas `export_portfolio` et `export_models` générés par `th schemas`, types TS régénérés (R4, R5). |
| P6 | Moyen | Coût ajouté : une passe `compute` par portefeuille (5) et la lecture de ≤ 6 model cards par famille. Négligeable devant les 21 fiches ticker (mesure R19). |
| P7 | Moyen | Une model card absente pour un modèle non supprimé du registre est une erreur de source (code 1, P5) : le déploiement est bloqué plutôt que d'afficher un registre incohérent. Le portefeuille d'une stratégie ML sans champion s'exporte normalement (`model_id: null`, en cash). |
| P8 | **Fort** | Chaque signal exporté porte `model_id` et `sharpe_oos` ; chaque stratégie du manifest son modèle et sa performance (R16). Test : signal ML → Sharpe de la card ; baseline → Sharpe de référence. |
| P9 | Moyen | `mypy --strict`, fonctions pures testées unitairement. `metrics.drawdown_series` testée et couverte par la couverture ≥ 90 % de `backtest`. |

## Fichiers (M3)
| Fichier | Action | Rôle |
|---|---|---|
| `specs/03-data-contracts.md` | modifier | §7 : formats `portfolios/*`, `models.json`, compléments de `overview`, `manifest` et `health` (`paper`). |
| `specs/features/F08-dashboard-export/spec.md` | modifier | Définitions (`return_30d`, stratégie exportée, `sharpe_oos`), R12 complétée (`paper`, `[M3]`), troncatures de R17, pré-requis §7 réglé, décisions Q10–Q14. |
| `src/tradinghelper/backtest/metrics.py` | modifier | `drawdown_series(equity) -> FloatArray`, réutilisée par `_drawdown`. |
| `src/tradinghelper/schemas.py` | modifier | `PortfolioExportFile` (+ `EquityColumns`, `ExportPosition`), `ModelsFile` (+ `ReferenceSummary`, `ExportBaseline`, `RandomSummary`, `ExportFamily`, `ExportModel`), `HealthPaper` ; `LeaderboardRow.equity` facultatif ; `SCHEMA_MODELS` étendu. |
| `schemas/export_portfolio.schema.json`, `schemas/export_models.schema.json`, `schemas/export_health.schema.json`, `schemas/export_overview.schema.json` | générer | `uv run th schemas`. |
| `src/tradinghelper/export/build.py` | modifier | `build_portfolio`, `build_models`, `strategy_summaries`, `return_30d`, `enrich_signals`, `build_overview` / `build_manifest` / `build_health` étendus. |
| `src/tradinghelper/export/dashboard.py` | modifier | `Sources` étendu (portefeuilles, baselines, registre, cards, `latest.json`) ; lecture et validation ; `render_files` produit `portfolios/*` et `models.json` ; `export()` reçoit `strategies`, `backtest` et `models_root`. |
| `src/tradinghelper/cli.py` | modifier | `th export` passe `config.strategies`, `config.backtest`, `models_dir()` ; docstring (sources lues). |
| `dashboard/src/types/*.ts` | générer | `npm run gen:types`. |
| `tests/backtest/test_metrics.py` | modifier | `drawdown_series` : valeurs, cohérence avec `max_drawdown`. |
| `tests/export/test_build.py` | modifier | Tests unitaires des nouvelles fonctions (traçabilité ci-dessous). |
| `tests/export/test_dashboard.py` | modifier | Scénario M3 complet, sources invalides, orphelins, R19 étendu ; le test M1 attend désormais `models.json` (vide). |
| `tests/test_cli_export.py` | modifier | `TH_MODELS_DIR` respecté ; registre invalide → code 1. |
| `tests/test_schemas.py` | modifier | Nouveaux modèles et validation `jsonschema` des sorties M3. |
| `tests/fixtures/export/m3/` | créer | Sources figées : 5 portefeuilles (dont un `model_switch`, un sans séance), `baselines.json`, registre (champion, candidat, modèle supprimé) et cards. |
| `tests/synthetic.py` | modifier | `synthetic_portfolio` : random trader de 15 ans simulé par le moteur F04 sur les prix synthétiques (portefeuille réaliste et valide) ; `synthetic_model_card` (48 segments, 28 features). |
| `tests/dashboard_fixtures.py`, `dashboard/tests/fixtures/*` | régénérer | Ajout de `models.json` vide aux jeux existants. Le jeu `m3` reste à F09. |
| `CLAUDE.md`, `README.md` | modifier | Sources lues par `th export` ; `TH_MODELS_DIR`. |

## Interfaces / signatures (M3)
```python
# backtest/metrics.py (pur)
def drawdown_series(equity: FloatArray) -> FloatArray: ...   # equity / maximum cumulé − 1

# schemas.py (extraits)
class EquityColumns(_Contract):
    date: list[date]; equity: list[Num]; drawdown: list[Num]          # validateur : même longueur

class ExportPosition(PortfolioPosition):
    value: Num
    weight: Num

class PortfolioExportFile(_Contract):
    schema_version: Literal[1]
    strategy_id: str; kind: StrategyKind; model_id: ModelId | None
    inception: date; initial_capital: Num; as_of: date | None; cash: Num
    equity: EquityColumns
    positions: list[ExportPosition]
    trades: Annotated[list[PortfolioTrade], Field(max_length=MAX_EXPORT_TRADES)]   # 250
    trades_total: NonNegativeInt
    pending_orders: list[PendingOrderModel]
    events: list[PortfolioEvent]                                      # model_switch + 100 autres au plus
    events_total: NonNegativeInt
    metrics: Metrics

class ExportBaseline(BaselineRun):
    random_percentile: UnitFloat | None

class RandomSummary(_Contract):
    p_trade: float; n_seeds: PositiveInt; percentiles: dict[MetricName, PercentileSummary]

class ReferenceSummary(_Contract):
    period: tuple[date, date]; generated_at: UtcDatetime
    baselines: list[ExportBaseline]; random: RandomSummary

class ExportModel(_Contract):
    status: ModelStatus; promotion: PromotionResult | None; card: ModelCard

class ExportFamily(_Contract):
    family: FamilyName; champion: ModelId | None; models: list[ExportModel]

class ModelsFile(_Contract):
    schema_version: Literal[1]
    ranking_metric: MetricName
    reference: ReferenceSummary | None
    families: list[ExportFamily]

class HealthPaper(_Contract):
    exit_code: Literal[0, 1]; signal_date: date | None; signals_written: bool
    created: NonNegativeInt; advanced: NonNegativeInt; unchanged: NonNegativeInt
    pending_inception: NonNegativeInt; failed: list[str]

# HealthRun : + paper: HealthPaper | None ; LeaderboardRow.equity : Num | None
```

```python
# export/build.py (pur)
MAX_EXPORT_TRADES: Final = 250
MAX_EXPORT_EVENTS: Final = 100          # hors model_switch, tous exportés
RETURN_WINDOW_DAYS: Final = 30

@dataclass(frozen=True)
class StrategyInfo:                     # une stratégie exportée
    strategy_id: str; kind: StrategyKind; model_id: str | None
    sharpe_oos: float | None; random_percentile: float | None

def return_30d(curve: Sequence[EquityPoint]) -> float | None: ...
def strategy_infos(entries: Sequence[StrategyEntry], portfolios: Mapping[str, PortfolioFile],
                   registry: Registry | None, cards: Mapping[str, ModelCard],
                   baselines: BaselinesFile | None) -> list[StrategyInfo]: ...
def build_portfolio(file: PortfolioFile, info: StrategyInfo, *, benchmark: Mapping[date, float],
                    reference: Sequence[EquityPoint] | None, rf: float) -> PortfolioExportFile: ...
def build_models(registry: Registry | None, cards: Mapping[str, ModelCard],
                 baselines: BaselinesFile | None) -> ModelsFile: ...
def enrich_signals(latest: SignalsFile | None, cards: Mapping[str, ModelCard],
                   baselines: BaselinesFile | None) -> list[ExportSignal]: ...
def build_overview(prices, data_as_of, *, infos, portfolios, signals) -> OverviewFile: ...      # étendue
def build_manifest(..., strategies: Sequence[StrategyInfo]) -> ManifestFile: ...                # étendue
```

```python
# export/dashboard.py
@dataclass(frozen=True)
class Sources:                           # champs M1 inchangés, plus :
    portfolios: dict[str, PortfolioFile]     # stratégies de la config ayant un fichier, ordre de la config
    latest_signals: SignalsFile | None
    baselines: BaselinesFile | None
    registry: Registry | None
    cards: dict[str, ModelCard]              # modèles non supprimés du registre

def read_sources(universe, strategies: StrategiesConfig, data_root: Path, models_root: Path) -> Sources: ...
def export(universe, strategies, backtest, *, data_root, models_root, out, repo_root, calendar, now, git_sha): ...
```

## Traçabilité exigences M3 → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1, R4, R5 (M3) | Nouveaux modèles validés à la construction ; schémas et types générés | `test_schemas.py::test_export_outputs_match_json_schemas` étendu au scénario M3 (portfolios, models) ; `::test_generated_schemas_match_committed` ; `::test_portfolio_export_columns_same_length`, `::test_models_file_rejects_unsorted_families` ; CI `gen:types` sans diff |
| R13 (M3) | `read_sources` : absent → vide, invalide → `ExportSourceError` | `test_dashboard.py::test_m3_sources_absent_give_empty_sections`, `::test_invalid_portfolio_fails`, `::test_invalid_registry_fails`, `::test_missing_card_of_live_model_fails`, `::test_deleted_model_card_not_read`, `::test_orphan_portfolio_not_exported` ; `test_cli_export.py::test_models_dir_env_respected` |
| R16 | `strategy_infos`, `return_30d`, `enrich_signals`, `build_overview` / `build_manifest` étendus | `test_build.py::test_leaderboard_contains_all_baselines`, `::test_leaderboard_model_uses_champion`, `::test_ml_without_champion_has_null_model`, `::test_return_30d[moins de 30 jours→null\|30 jours exacts\|jour non coté]`, `::test_best_strategy_30d_tie_and_null`, `::test_latest_signals_carry_model_and_perf`, `::test_baseline_signal_sharpe_from_reference`, `::test_manifest_strategies_match_leaderboard` ; `test_dashboard.py::test_m3_fixture_export` (critère R16) |
| R17 | `build_portfolio`, `metrics.drawdown_series` | `test_metrics.py::test_drawdown_series_values`, `::test_drawdown_series_min_is_max_drawdown` ; `test_build.py::test_portfolio_metrics_equal_backtest_metrics` (même courbe, même `rf`, même référence), `::test_portfolio_drawdown_equals_metrics_series`, `::test_model_switch_events_exported`, `::test_trades_truncated_to_250_most_recent`, `::test_events_keep_all_model_switch`, `::test_position_weights_and_cash_sum_to_one`, `::test_empty_portfolio_exports_empty_columns`, `::test_portfolio_rounding_grid` ; test de structure `::test_export_computes_no_metric` (P2) |
| R18 | `build_models` | `test_build.py::test_models_contains_cards_distribution_and_calibration`, `::test_models_reference_has_all_baselines`, `::test_baseline_random_percentile_uses_ranking`, `::test_models_skips_deleted`, `::test_models_sorted`, `::test_models_empty_without_sources` ; `test_schemas.py` (validation `jsonschema`) |
| R12 (complément `[M3]`) | `HealthPaper`, `_paper_summary` | `test_build.py::test_health_summarises_last_paper_execution`, `::test_health_paper_null_when_absent` |
| R14, R15 (M3) | Grille d'arrondi appliquée aux nouveaux fichiers, tris explicites | `test_build.py::test_rounding_grid` étendu aux fichiers M3 ; `test_dashboard.py::test_two_exports_identical_bytes` sur le scénario M3 |
| R19 (M3) | `synthetic_portfolio` (random trader 15 ans par le moteur), `synthetic_model_card` | `test_dashboard.py::test_20_tickers_15_years_sizes_and_duration` étendu : 5 portefeuilles de 15 ans (dont un random trader ≈ 7 500 trades) et 6 model cards ; `portfolios/*` < 200 Ko, `models.json` < 200 Ko, export < 30 s |

## Dépendances ajoutées (M3)
Aucune.

## Risques & mitigations (M3)
- **Taille de `portfolios/*.json` sur 15 ans** : estimation ≈ 115 Ko pour les colonnes d'equity (3 780 lignes) et
  ≈ 30 Ko pour 250 trades. Sans troncature, un random trader de 15 ans (≈ 7 500 trades) dépasserait 800 Ko, d'où les
  limites du point 3. Si la cible est encore dépassée au test R19 : s'arrêter et proposer une modification de spec.
- **Incohérence entre registre et dossiers** (modèle non supprimé sans card, après un commit partiel) : erreur de
  source explicite (code 1). Le weekly ne commite que si tout a réussi (F10 Q19), le cas reste donc exceptionnel.
- **`baselines.json` et model cards de dates différentes** : leurs périodes peuvent différer d'une semaine. Chaque
  bloc garde sa période (`reference.period`, `card.oos_period`), affichée par F09 ; aucun recalcul n'est tenté.
- **Fixtures du dashboard** : l'ajout de `models.json` et de `runs[].paper` modifie les jeux `empty`, `m1` et
  `m1-signals`. Ils sont régénérés par `tests/dashboard_fixtures.py`, et les tests F09 M1 doivent rester verts (le
  loader ignore les fichiers qu'il ne lit pas).
- **Calcul des métriques sur un portefeuille d'une seule séance** : `compute` renvoie déjà des `None` (R19 de F04).
  Test dédié pour un portefeuille sans séance (`as_of: null`).
- **Modification de `backtest/metrics.py`** : ajout d'une fonction pure, `_drawdown` refactorisée. Les tests F04
  existants et `test_f04_module_is_pure` garantissent l'absence de régression.

## ADR (M3)
Aucun : les formats complètent le contrat §7 comme prévu par la spec, et aucune décision d'architecture nouvelle n'est
prise (mêmes modules, même découpage pur / effets de bord).

## Décisions M3 (validées le 2026-12-07, spec Q10–Q16)
1. **`return_30d`** : 30 jours calendaires, `null` tant que le portefeuille a moins de 30 jours. Aujourd'hui, tous les
   portefeuilles datent du 2026-12-04 : `return_30d` et `best_strategy_30d` resteront `null` jusqu'au 2027-01-05.
   L'alternative est un repli sur le rendement depuis la création, moins comparable entre stratégies.
2. **`health.json` étendu à la section `paper`** (pré-requis F09 R22 adressé à F08) : complément `[M3]` de R12, avec
   un critère d'acceptation.
3. **Troncatures de `portfolios/*`** : 250 trades les plus récents (`trades_total`) ; tous les `model_switch` et les
   100 autres événements les plus récents (`events_total`). La colonne `cash` n'est pas exportée. Ces troncatures
   précisent R17, qui demande « les trades ».
4. **`models.json` toujours produit**, vide sans source. Le critère M1 « aucun `models.json` requis » reste vrai, mais
   le test M1 attendra 7 fichiers.
5. **`sharpe_oos` d'un signal de baseline** : Sharpe de référence de `baselines.json`, plutôt que `null`. Ainsi
   chaque signal affiche une performance (P8).
6. **Stratégies exportées** : présentes dans la config **et** ayant un portefeuille ; un portefeuille orphelin n'est
   pas exporté. Une stratégie inactive mais configurée reste exportée (son historique reste visible).
7. **Model cards exportées** : modèles non supprimés uniquement (≤ 6 par famille), card complète du §5 ;
   `oos_equity.json` non exporté.
8. **Spec et contrat mis à jour** : points 1 à 7 reportés dans la spec (Définitions, R12, R16–R18, critères M3,
   décisions Q10–Q16, pré-requis §7 réglé) et dans le contrat §7 ; partie M3 en 🧭 Planned.
