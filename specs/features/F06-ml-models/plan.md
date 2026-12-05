# Plan — F06 Modèles d'IA : entraînement, évaluation, registre

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.

## Résumé de l'approche
F06 livre une famille LightGBM, une stratégie `ml_classifier`, un registre de modèles et deux commandes
(`th train`, `th promote`). Comme pour F05, le code se répartit en couches testables seules, et toutes les E/S sont
isolées :

1. **`features/`** : `builder.py` et `labels.py` gagnent chacun une variante **numpy**
   (`build_arrays`, `direction_arrays`). `build` et `direction` deviennent de simples enveloppes pandas autour
   d'elles, sans changement de résultat (les tests F03 servent de garde-fou). Le reste de F06 n'importe donc jamais
   pandas : la règle « pandas confiné à `source.py`, `builder.py` et `labels.py` » (F03 Q5) est conservée.
2. **`models/` (purs ou sans E/S)** :
   - `dataset.py` : cache de features (`FeatureCache`), lignes d'entraînement et découpage temporel avec purge ;
   - `evaluate.py` : AUC, log-loss, accuracy, calibration, en numpy pur ;
   - `family.py` : protocole `ModelFamily`, `FAMILIES`, erreurs ;
   - `lgbm.py` : famille `lgbm_dir5`, **seul module qui importe `lightgbm`** ;
   - `train.py` : orchestration sans E/S (walk-forward, prédictions OOS, métriques, modèle final, model card).
     Horloge, `git_sha` et `data_hash` sont reçus en paramètres, comme `backtest/reference.py` ;
   - `promote.py` : décision de promotion, transitions de statut, rétention (pur).
3. **`models/registry.py` (E/S)** : chemins, lecture et écriture de `registry.json`, écriture atomique d'un dossier
   de modèle, chargement du champion, suppression des dossiers (rétention).
4. **`strategies/ml_classifier.py`** : `MlClassifier` (politique de décision, deux modes), ajouté à `REGISTRY`.
   `strategies.build` reçoit un contexte facultatif (`BuildContext`) : données de marché, cache, registre.
5. **Contrat §5** : `ModelCard`, `OosEquityFile`, `Registry` dans `schemas.py`, avec JSON Schemas et types TS générés.
6. **CLI** : `th train [--family F]` et `th promote [--family F]`, codes de sortie 0, 1 et 2 (R15).

**Cache de features (ADR 0004).** `FeatureCache.build(market_data)` appelle `build_arrays(market_data,
market_data.last_date)` **une seule fois** par commande. Il garde des tableaux triés par date puis symbole et un index
de début de chaque date, ce qui permet `rows_on(day)` en O(1) et `rows_between(since, until)` par `searchsorted`.
Deux garanties le rendent sûr :
- **F03** (lignes `<= t` indépendantes des données postérieures) le rend légitime ;
- le harnais **`truncated(t)`** le contrôle : on reconstruit le cache à partir des données tronquées, donc toute
  lecture d'une ligne `> t` change la décision.

Le harnais gagne une variante `assert_no_look_ahead_with_data(factory_for_data, …)`, dont la fabrique reçoit la
donnée (complète ou tronquée) servant à construire le cache. `assert_no_look_ahead` délègue à cette variante et ne
change pas de comportement.

**Walk-forward.** `th train` construit **une** fabrique sans argument (`lambda: MlClassifier(..., cache=cache,
recorder=…)`) qu'il passe à `walk_forward.run` (F04, inchangé). Le `recorder` garde chaque instance entraînée dans
l'ordre des segments. Après le run, le modèle de chaque segment prédit les lignes de ses séances de test. Avec les
labels de `direction_arrays(market, S, h, threshold)`, on obtient les métriques ML et la calibration. `buy_hold` est
simulé par `engine.run` sur `[test_start du 1er segment, S]` et sert de `reference` à `metrics.compute`. Enfin, le
modèle final est entraîné par la même méthode `fit`, sur la vue `[S⁺ − train_years ans, S]`.

**Ordre de grandeur (R17, 20 tickers × 17 ans).**

| Étape | Estimation |
|---|---|
| Cache | < 30 s (budget F03 R8 ; mesuré en local à environ 5 s) |
| Walk-forward (≈ 48 segments) | `fit` ≈ 2 × 25 000 lignes × ≤ 1 000 itérations avec early stopping : ≈ 1 à 3 s par segment, soit environ 2 min |
| Décisions | ≈ 2 900 séances × une prédiction de 20 lignes (≈ 0,3 ms), soit < 5 s |
| `buy_hold` et métriques | < 5 s |
| **Total** | **≈ 3 à 5 min**, très loin des 60 min |

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | `decide` ne lit dans le cache que `rows_on(ctx.date)`. `fit` ne lit que `rows_between(history.since, until)` et des labels calculés sur la vue `history` (F03 R6 : nuls sur les `h+1` dernières séances). Le découpage apprentissage/validation purge les lignes dont la ligne `t+1+h` tombe dans la validation (R3). `ml_classifier` passe le harnais `truncated(t)` dans ses deux modes (R18). Un test compare un `fit` sur le cache des données complètes et sur celui de `truncated(until)` : les `model.txt` doivent être identiques. Aucun scaler n'est utilisé (LightGBM), et les seuils de décision sont fixes. |
| P2 | **Fort** | Aucune boucle de simulation propre : le walk-forward et `buy_hold` passent par `walk_forward.run` et `engine.run`. Une fois chargé, `ml_classifier` est sans état entre deux `decide`, et un test vérifie qu'un run coupé puis repris (mode production) donne le même résultat qu'un run en une fois. |
| P3 | **Fort** | Promotion à trois conditions (R5) : battre le champion sur la période commune, `random_percentile(sharpe) >= 0.75`, `excess_vs_buy_hold > 0`. Avant le percentile, on vérifie que `baselines.json` a la même période, le même `data_hash` et la même config (R7). Le résultat de chaque évaluation est tracé dans `registry.json` (`promotion.failed`). |
| P4 | **Fort** | Paramètres LightGBM `deterministic`, `force_col_wise`, `num_threads` fixé et `seed`. La model card contient `seed`, `recipe_hash`, `data_hash`, `git_sha`, les `params`, la `backtest_config` et les segments, et elle est immuable. Sérialisation déterministe, et un test vérifie que deux `th train` donnent les mêmes octets. Aucun import de `numpy.random` (test d'hygiène existant) ; le `seed` entier de LightGBM est l'exception documentée (R16). |
| P5 | Moyen | Contrat §5 : modèles pydantic, JSON Schemas et types TS générés. Écritures atomiques (dossier temporaire puis renommé, `atomic_write_json`). Les features ne sont jamais écrites (cache en mémoire). Seuls les modèles (< 2 Mo) sont commités. |
| P6 | **Fort** | Cache unique, lecture en O(1) par séance, prédiction par lot de 20 lignes. Tests de performance (`engine.run` de `ml_classifier` < 5 s, `fit` d'un segment < 30 s) dans l'étape CI « Performance » (`--no-cov`, décision 8 de F05). Aucun GPU. |
| P7 | Moyen | `MarketDataError` donne le code 1, sans écriture. Une famille est écrite de façon atomique (dossier et registre) : en cas d'échec, le dossier est retiré, et un dossier orphelin laissé par un arrêt brutal est réenregistré par une relance identique (R6, R9). Le registre est réécrit avant la suppression des dossiers (rétention reprise à la relance suivante). |
| P8 | Faible | `ml_classifier.predictions` fournit `p`, la confiance `max(p, 1 − p)` et les 5 contributions, que F07 utilisera pour ses signaux. Les model cards alimentent F08 et F09. |
| P9 | **Fort** | `mypy --strict` (override `lightgbm` si ses types sont incomplets). Modules purs `models/dataset.py`, `models/evaluate.py` et `models/promote.py` ajoutés aux tests de pureté. `lightgbm` confiné à `models/lgbm.py`. `strategies/ml_classifier.py` est inclus dans la couverture d'au moins 90 % ; `models/` est couvert par ses tests, sans seuil imposé (hors du périmètre de F04 R22). |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `pyproject.toml`, `uv.lock` | modifier | Dépendance `lightgbm>=4.7` ; override mypy si nécessaire. |
| `src/tradinghelper/features/builder.py` | modifier | `FeatureArrays`, `build_arrays` (numpy) ; `build` réécrit comme enveloppe (résultat inchangé). |
| `src/tradinghelper/features/labels.py` | modifier | `DirectionArrays` (`dates`, `symbols`, `values`, `horizon_end` = date de la ligne `t+1+h`), `direction_arrays` ; `direction` réécrit comme enveloppe. |
| `src/tradinghelper/models/__init__.py` | créer | Ré-exports publics. |
| `src/tradinghelper/models/dataset.py` | créer | `FeatureCache`, `TrainingSet`, `training_rows`, `temporal_split` (R2, R3). Pur (numpy). |
| `src/tradinghelper/models/evaluate.py` | créer | `auc`, `log_loss`, `accuracy`, `calibration`, `ml_metrics` (R4). Pur (numpy). |
| `src/tradinghelper/models/family.py` | créer | `ModelFamily`, `FittedModel`, `FAMILIES`, `TrainingError`, `ModelLoadError` (R14). |
| `src/tradinghelper/models/lgbm.py` | créer | `LgbmParams`, `LgbmDir5`, `LgbmModel` (R3, R13, R16). Seul import de `lightgbm`. |
| `src/tradinghelper/models/train.py` | créer | `train_family`, `TrainingResult`, `recipe_hash`, `model_id` (R1, R4, R6, R16). Sans E/S. |
| `src/tradinghelper/models/promote.py` | créer | `evaluate_candidate`, `apply_promotion`, `select_deletions` (R5, R8, R10). Pur. |
| `src/tradinghelper/models/registry.py` | créer | `models_dir`, `read_registry`, `write_model`, `load_champion`, `read_model`, `delete_models`, `RegistryError`, `ModelExistsError` (R6, R9, R10, R12). |
| `src/tradinghelper/strategies/ml_classifier.py` | créer | `MlClassifierParams`, `MlClassifier`, `Prediction`, politique de décision (R11, R12, R13). |
| `src/tradinghelper/strategies/registry.py` | modifier | `BuildContext` ; `build(entry, context=None)` ; fabrique `ml_classifier` ; les baselines ignorent le contexte. |
| `src/tradinghelper/strategies/__init__.py` | modifier | Ré-exporte `BuildContext`. |
| `src/tradinghelper/schemas.py` | modifier | `ModelParams`, `SegmentInfo`, `MlMetrics`, `CalibrationBin`, `OosMetrics`, `ModelCard`, `OosEquityFile`, `PromotionResult`, `RegistryModel`, `FamilyRegistry`, `ChampionChange`, `Registry` ; entrées `model_card`, `oos_equity`, `registry` dans `SCHEMA_MODELS`. |
| `schemas/model_card.schema.json`, `oos_equity.schema.json`, `registry.schema.json` | générer | `uv run th schemas`. |
| `dashboard/src/types/model_card.ts`, `oos_equity.ts`, `registry.ts` | générer | `npm run gen:types` (vérifié en CI). |
| `src/tradinghelper/data/storage.py` | modifier | `dumps_oos_equity` (une ligne par séance, sérialisation canonique comme `dumps_prices`). |
| `src/tradinghelper/cli.py` | modifier | Commandes `train` et `promote` ; point d'injection `_models_dir()` (`TH_MODELS_DIR`, défaut `models/registry/` à la racine du dépôt). |
| `config/strategies.yaml` | modifier | Entrée `lgbm_dir5` (`type: ml_classifier`, active, params commentés). |
| `tests/support/look_ahead.py` | modifier | `assert_no_look_ahead_with_data` ; `assert_no_look_ahead` délègue (rétro-compatible). |
| `tests/market_fixtures.py` | modifier | `random_walk_market(symbols, years, seed)` (critère 2), `learnable_market(...)` si besoin ; helper `trained_registry(tmp_path, market)` (champion de test). |
| `tests/features/test_arrays.py` | créer | `build_arrays` / `direction_arrays` égaux à `build` / `direction` ; `horizon_end`. |
| `tests/models/test_dataset.py`, `test_evaluate.py`, `test_lgbm.py`, `test_train.py`, `test_promote.py`, `test_registry.py` | créer | R2 à R10, R14, R16. |
| `tests/models/test_learning.py` | créer | Critères « sait apprendre » et « ne s'illusionne pas » (R1, R4, R5). |
| `tests/strategies/test_ml_classifier.py` | créer | R11, R12, R13. |
| `tests/strategies/test_baselines_look_ahead.py` | modifier | Entrées d'exemple `ml_classifier` (deux modes) ; boucle sur `REGISTRY` via `assert_no_look_ahead_with_data` (R18). |
| `tests/backtest/test_performance.py` | modifier | `test_ml_classifier_run_under_5s`, `test_fit_segment_under_30s` (R17). |
| `tests/test_cli_train.py`, `tests/test_cli_promote.py` | créer | R1, R5 à R10, R15, R16 de bout en bout (`TH_DATA_DIR`, `TH_MODELS_DIR`, horloge et `git_sha` injectés). |
| `tests/test_config.py`, `tests/test_schemas.py`, `tests/data/test_storage.py`, `tests/test_repo_hygiene.py` | modifier | Entrée `lgbm_dir5` ; schémas §5 ; `dumps_oos_equity` ; pureté de `models/*`, confinement de `lightgbm`, dépendance déclarée, documentation. |
| `specs/adr/0004-cache-de-features-et-contexte-de-construction.md` | créer | ADR proposé (voir plus bas). |
| `README.md`, `CLAUDE.md`, `specs/02-architecture.md` | modifier | Commandes `th train` et `th promote`, modules `models/`, exception `seed` LightGBM, `TH_MODELS_DIR`. |

## Interfaces / signatures
```python
# src/tradinghelper/features/builder.py   (ajout ; build() devient une enveloppe)
@dataclass(frozen=True)
class FeatureArrays:
    dates: DateArray                 # datetime64[D], trié par date puis symbole
    symbols: NDArray[np.str_]
    matrix: FloatArray               # (n, len(FEATURE_COLUMNS)), lignes toutes finies
def build_arrays(market_data: PriceHistory, until: date) -> FeatureArrays: ...

# src/tradinghelper/features/labels.py   (ajout ; direction() devient une enveloppe)
@dataclass(frozen=True)
class DirectionArrays:
    dates: DateArray; symbols: NDArray[np.str_]
    values: FloatArray               # 1.0 / 0.0 / NaN (F03 R6)
    horizon_end: DateArray           # date de la ligne t+1+h ; NaT si absente ou > until
def direction_arrays(market_data: PriceHistory, until: date, h: int = 5,
                     threshold: float = 0.0) -> DirectionArrays: ...
```

```python
# src/tradinghelper/models/dataset.py   (pur : numpy, dataclasses, datetime, typing)
@dataclass(frozen=True)
class FeatureCache:
    until: date                                  # last_date des données ayant servi à le construire
    dates: DateArray; symbols: NDArray[np.str_]; matrix: FloatArray
    @classmethod
    def from_arrays(cls, arrays: FeatureArrays, until: date) -> FeatureCache: ...
    def rows_on(self, day: date) -> tuple[NDArray[np.str_], FloatArray]: ...     # O(1)
    def rows_between(self, since: date | None, until: date) -> slice: ...        # searchsorted
@dataclass(frozen=True)
class TrainingSet:
    dates: DateArray; symbols: NDArray[np.str_]; x: FloatArray; y: FloatArray; horizon_end: DateArray
def training_rows(cache: FeatureCache, labels: DirectionArrays, since: date | None,
                  until: date) -> TrainingSet: ...       # jointure (date, symbol), label défini, dates ⊂ [since, until]
def temporal_split(rows: TrainingSet, val_months: int,
                   until: date) -> tuple[TrainingSet, TrainingSet]: ...
    # v0 = add_months(until, -val_months) ; validation : date >= v0 ; apprentissage : horizon_end < v0 (purge)

# src/tradinghelper/models/evaluate.py   (pur : numpy, math)
def auc(y: FloatArray, p: FloatArray) -> float | None: ...            # Mann-Whitney, rangs moyens ; None si une classe
def log_loss(y: FloatArray, p: FloatArray) -> float: ...              # p borné à [1e-15, 1 − 1e-15]
def accuracy(y: FloatArray, p: FloatArray) -> float: ...              # 1[p > 0.5] == y
def calibration(y: FloatArray, p: FloatArray, dates: DateArray, symbols: NDArray[np.str_],
                bins: int = 10) -> list[CalibrationBin]: ...        # tri (p, date, symbol), np.array_split
def ml_metrics(y: FloatArray, p: FloatArray) -> MlMetrics: ...
```

```python
# src/tradinghelper/models/family.py
class TrainingError(ValueError): ...          # « segment <train_start..until> : <motif> » → code 1
class ModelLoadError(ValueError): ...         # card incompatible, model.txt illisible → code 1

class FittedModel(Protocol):
    n_iter: int
    def predict(self, x: FloatArray) -> FloatArray: ...                       # p, shape (n,)
    def contributions(self, x: FloatArray) -> FloatArray: ...                 # (n, n_features), sans biais
    def to_text(self) -> str: ...                                             # contenu de model.txt

class ModelFamily(Protocol):
    name: str
    def validate_hyperparams(self, raw: Mapping[str, JsonValue]) -> BaseModel: ...   # pydantic strict
    def fit(self, train: TrainingSet, valid: TrainingSet, all_rows: TrainingSet,
            hyperparams: BaseModel, seed: int) -> FittedModel: ...
        # early stopping sur (train, valid) → n_iter ; réentraînement sur all_rows avec n_iter (R3)
    def load(self, text: str) -> FittedModel: ...

FAMILIES: Final[Mapping[str, ModelFamily]]    # {"lgbm_dir5": LgbmDir5()}

# src/tradinghelper/models/lgbm.py   (seul `import lightgbm`)
class LgbmParams(BaseModel):  # extra="forbid", strict
    num_leaves: int = 31; learning_rate: float = 0.05; min_data_in_leaf: int = 100
    num_boost_round: int = 1000; early_stopping_rounds: int = 50; num_threads: int = 4
class LgbmDir5:   # objective="binary", deterministic=True, force_col_wise=True, seed, verbosity=-1
    ...
```

```python
# src/tradinghelper/strategies/ml_classifier.py
class MlClassifierParams(BaseModel):   # extra="forbid", strict
    family: str; seed: Annotated[int, Field(ge=0)]
    h: Annotated[int, Field(ge=1)] = 5; threshold: float = 0.0
    buy_threshold: float = 0.55; sell_threshold: float = 0.45      # validateur : 0 < sell <= 0.5 <= buy < 1
    max_weight: Annotated[float, Field(gt=0, le=1)] = 0.15
    test_months: Annotated[int, Field(ge=1)] = 3; val_months: Annotated[int, Field(ge=1)] = 6
    hyperparams: dict[str, JsonValue] = {}                          # validés par FAMILIES[family]

@dataclass(frozen=True)
class Prediction:
    symbol: str; p: float; status: Literal["BUY", "SELL", "HOLD"]; confidence: float   # max(p, 1 − p)
    explanation: tuple[tuple[str, float], ...]       # 5 contributions, |valeur| décroissante puis nom

LabelFn = Callable[[PriceHistory, date, FeatureCache], DirectionArrays]   # point d'injection (critère 1)

class MlClassifier:
    id: str; seed: int
    def __init__(self, id: str, params: MlClassifierParams, cache: FeatureCache, *,
                 model: FittedModel | None = None, label_fn: LabelFn = default_labels,
                 recorder: list[MlClassifier] | None = None) -> None: ...
    @property
    def model(self) -> FittedModel | None: ...
    def fit(self, history: MarketDataView, until: date) -> None: ...
        # mode walk-forward : training_rows(cache, label_fn(history, until, cache), history.since, until)
        # → temporal_split → family.fit ; sans effet si un modèle a été chargé (mode production)
    def predictions(self, ctx: DecisionContext, *, explain: bool = False) -> dict[str, Prediction]: ...
    def decide(self, ctx: DecisionContext) -> TargetWeights | None: ...     # politique de la spec

# src/tradinghelper/strategies/registry.py   (ajouts)
@dataclass(frozen=True)
class BuildContext:
    market_data: MarketData
    cache: FeatureCache                     # construit une fois sur market_data
    models_root: Path | None = None         # None : mode walk-forward (non entraîné)
    @classmethod
    def for_data(cls, market_data: MarketData, models_root: Path | None = None) -> BuildContext: ...
def build(entry: StrategyEntry, context: BuildContext | None = None) -> Strategy: ...
    # ml_classifier sans contexte → StrategyConfigError(« <id> : contexte : données requises »)
```

```python
# src/tradinghelper/models/train.py   (sans E/S)
def recipe_hash(entry: StrategyEntry, params: MlClassifierParams, config: BacktestConfig) -> str: ...
def model_id(family: str, session: date, data_hash: str, recipe: str, git_sha: str | None) -> str: ...
@dataclass(frozen=True)
class TrainingResult:
    card: ModelCard; model_text: str; oos_equity: OosEquityFile
def train_family(entry: StrategyEntry, market_data: MarketData, cache: FeatureCache,
                 config: BacktestConfig, *, calendar: NyseCalendar, created_at: datetime,
                 git_sha: str | None, data_hash: str,
                 label_fn: LabelFn = default_labels) -> TrainingResult: ...

# src/tradinghelper/models/promote.py   (pur)
@dataclass(frozen=True)
class Candidate:      card: ModelCard; equity: OosEquityFile
def common_period(a: ModelCard, b: ModelCard) -> tuple[date, date] | None: ...
def evaluate_candidate(candidate: Candidate, champion: Candidate | None, baselines: BaselinesFile,
                       benchmark: Mapping[date, float], rf: float) -> PromotionResult: ...
    # R7 vérifié avant (BaselinesMismatch) ; Sharpe sur période commune via metrics.compute
def apply_promotion(registry: Registry, family: str, candidate_id: str, result: PromotionResult,
                    session: date) -> Registry: ...     # transitions R8, retraite à 28 jours, history
def select_deletions(registry: Registry, family: str, keep: int = 5) -> list[str]: ...   # R10

# src/tradinghelper/models/registry.py   (E/S)
MODELS_DIR_ENV: Final = "TH_MODELS_DIR"
MAX_MODEL_BYTES: Final = 2 * 1024 * 1024
class RegistryError(Exception): ...            # absent, illisible, non conforme → code 1
class ModelExistsError(RegistryError): ...     # même model_id, contenu différent → code 1
class ModelTooLargeError(RegistryError): ...   # model.txt >= 2 Mo → code 1
def models_dir() -> Path: ...
def read_registry(root: Path) -> Registry: ...            # absent → Registry vide (th train) ; th promote exige l'existence
def write_model(root: Path, result: TrainingResult) -> Literal["written", "unchanged"]: ...
    # contrôle de taille → dossier temporaire (.tmp-<id>) → os.replace → registry.json (atomic_write_json) ;
    # en cas d'échec de l'écriture du registre, le dossier renommé est supprimé
def read_model(root: Path, model_id: str) -> tuple[ModelCard, OosEquityFile, str]: ...
def load_champion(root: Path, family: str) -> tuple[ModelCard, str] | None: ...
def delete_models(root: Path, model_ids: Sequence[str]) -> None: ...
```

```python
# src/tradinghelper/cli.py
@app.command()
def train(ctx: typer.Context, family: str | None = None) -> None: ...
    # familles = entrées actives de type ml_classifier (params.family == F si --family) ; aucune / inconnue → 2
    # S = last_closed_session(now) ; load_market_data → MarketDataError : 1
    # cache construit une fois ; pour chaque famille triée : train_family → write_model ; résumé stdout
    # TrainingError, RegistryError (taille, collision) → 1 (familles précédentes déjà écrites, atomiquement)
@app.command()
def promote(ctx: typer.Context, family: str | None = None) -> None: ...
    # registry.json ou baselines.json absent/illisible → 1 ; période/hash/config différents → 1
    # candidat = dernier modèle `candidate` sans `promotion` ; aucun modèle pour la famille → 1 ;
    # déjà évalué → 0 « rien à évaluer » ; écrit registry.json puis supprime les dossiers (rétention)
```

### Comportement détaillé
- **Lignes d'entraînement** : on joint le cache et les labels sur `(date, symbol)` (les deux sont triés, fusion par
  `searchsorted` sur une clé composite). On garde les lignes dont le label est fini et la date dans
  `[history.since, until]`.
- **Purge** : ensemble d'apprentissage = `horizon_end < v0` ; validation = `date >= v0`. Les lignes `date < v0` dont
  `horizon_end >= v0` sont exclues des deux ensembles. Si un ensemble est vide ou n'a qu'une classe, `TrainingError`.
- **Politique** (`decide`) :
  - statuts par candidat (benchmark exclu) ; un candidat sans ligne de features à `ctx.date` est HOLD ;
  - `B = 1 − Σ_{HOLD} ctx.weights[s]` ; `w_s = min(max_weight, B × (p_s − 0.5) / Σ_{BUY}(p − 0.5))` ;
  - retour `None` s'il n'y a ni BUY ni SELL portant sur une position détenue ;
  - les poids HOLD détenus sont recopiés dans `TargetWeights`, pour que le moteur ne vende pas une position HOLD
    (F04 R5 : un symbole absent a une cible 0).
- **Contributions** : `pred_contrib=True` renvoie `n_features + 1` colonnes ; on retire la dernière (biais), on trie
  par `(−|c|, nom)` et on garde 5 valeurs.
- **Comparaison au champion** : `metrics.compute` sur les lignes de `oos_equity` comprises dans la période commune,
  avec `trades=()` (seul le Sharpe sert). La comparaison est `>` ou `>= − 1e-9` selon l'égalité des `recipe_hash`.
- **`recipe_hash`** : JSON canonique de `{"type": "ml_classifier", "params": params.model_dump(mode="json"),
  "feature_set_version": FEATURE_SET_VERSION, "backtest_config": config.model_dump(mode="json")}`.
- **Sérialisation** : la model card et `registry.json` passent par `atomic_write_json` (indentation 2) ;
  `oos_equity.json` passe par `dumps_oos_equity` (une ligne `[date, equity, cash]` par séance, environ 100 Ko au lieu
  de 400 Ko) ; `model.txt` est le texte LightGBM tel quel, en LF.

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `train_family`, `cli.train`, `first_test_session`, `train_years` | `tests/models/test_train.py::test_walk_forward_uses_train_years_and_test_months`, `::test_oos_start_equals_reference_period`, `::test_final_model_window_is_last_train_years`, `::test_card_fields` ; `tests/test_cli_train.py::test_train_all_active_families`, `::test_train_single_family`, `::test_unknown_or_inactive_family_exits_2` |
| R2 | `FeatureCache`, `training_rows` | `tests/models/test_dataset.py::test_rows_on_and_between`, `::test_training_rows_within_view` ; `tests/strategies/test_ml_classifier.py::test_fit_reads_no_cache_row_after_until` (cache espion), `::test_fit_full_vs_truncated_cache_same_model` ; `tests/models/test_dataset.py::test_cache_row_equals_build_until_t` (warm-up : ligne de début de fenêtre = `build(market, until=t)`) ; `tests/features/test_arrays.py::test_build_arrays_matches_build`, `::test_direction_arrays_matches_direction`, `::test_horizon_end` |
| R3 | `temporal_split`, `LgbmDir5.fit` | `test_dataset.py::test_purge_h_plus_1` (exemple construit), `::test_validation_after_training`, `::test_empty_or_single_class_raises` ; `tests/models/test_lgbm.py::test_early_stopping_then_refit_with_n_iter`, `::test_no_shuffle` (famille espionne : ordre des lignes) ; `test_cli_train.py::test_training_error_exits_1` |
| R4 | `evaluate.py`, `train_family` (référence `buy_hold`) | `tests/models/test_evaluate.py::test_auc_hand_computed`, `::test_auc_ties`, `::test_auc_single_class_none`, `::test_log_loss_hand_computed`, `::test_accuracy`, `::test_calibration_equal_count_deciles`, `::test_calibration_tie_break` ; `test_train.py::test_financial_metrics_equal_metrics_compute`, `::test_oos_predictions_cover_test_segments_with_labels` |
| R5 | `promote.evaluate_candidate`, `common_period` | `tests/models/test_promote.py::test_promotion_table[beats\|not_beats\|refresh_equal\|new_recipe_equal\|percentile_074\|percentile_075\|excess_zero\|excess_positive\|no_champion\|sharpe_none\|common_period_too_short]` |
| R6 | `model_id`, `write_model` | `tests/models/test_registry.py::test_model_dir_contents`, `::test_rerun_identical_unchanged`, `::test_same_id_different_content_raises`, `::test_card_has_no_status` ; `test_train.py::test_model_id_format` |
| R7 | Contrôle `baselines.json` dans `cli.promote` | `tests/test_cli_promote.py::test_baselines_missing_exits_1`, `::test_baselines_mismatch_exits_1[period\|data_hash\|config]` (registre inchangé) |
| R8 | `apply_promotion` | `test_promote.py::test_promoted_becomes_champion_old_retired_history`, `::test_not_promoted_stays_candidate`, `::test_candidate_older_than_28_days_retired`, `::test_single_champion`, `::test_promotion_result_recorded` ; `test_cli_promote.py::test_rerun_changes_nothing` |
| R9 | Ordre d'écriture de `write_model` | `test_registry.py::test_failure_before_registry_leaves_nothing` (écriture du registre en échec simulé), `::test_failure_during_model_write_leaves_nothing`, `::test_orphan_dir_reregistered_on_rerun` |
| R10 | `MAX_MODEL_BYTES`, `select_deletions`, `delete_models` | `test_registry.py::test_model_too_large_raises_nothing_written` ; `test_promote.py::test_retention_keeps_5_latest_and_champion` ; `test_cli_promote.py::test_retention_deletes_dirs_marks_deleted` |
| R11 | `MlClassifierParams`, fabrique | `test_ml_classifier.py::test_config_entry_builds`, `::test_invalid_params[id_mismatch\|thresholds\|max_weight\|unknown_hyperparam\|unknown_family]` (`StrategyConfigError`) ; `tests/test_config.py::test_default_config_has_lgbm_dir5` ; `test_cli_train.py::test_invalid_params_exit_2` |
| R12 | `MlClassifier.decide`, modes | `test_ml_classifier.py::test_policy_statuses`, `::test_hold_keeps_weight`, `::test_buy_budget_and_cap_excess_cash`, `::test_none_when_nothing_changes`, `::test_missing_features_is_hold`, `::test_benchmark_excluded`, `::test_production_loads_champion`, `::test_production_without_champion_returns_none`, `::test_production_feature_set_mismatch_raises`, `::test_corrupted_model_raises`, `::test_resume_equals_single_run` (P2) |
| R13 | `Prediction.explanation`, `LgbmModel.contributions` | `test_ml_classifier.py::test_explanation_top5_without_bias`, `::test_explanation_order_and_names` ; `tests/models/test_lgbm.py::test_contributions_sum_to_raw_score` |
| R14 | `ModelFamily`, `FAMILIES` | `tests/models/test_train.py::test_dummy_family_trains_and_promotes` (famille factice injectée dans `FAMILIES` par monkeypatch, entrée de config) ; `tests/test_repo_hygiene.py::test_backtest_does_not_import_models` |
| R15 | Codes de sortie des deux commandes | `test_cli_train.py::test_market_data_error_exits_1`, `::test_writes_nothing_outside_models` ; `test_cli_promote.py::test_not_promoted_exits_0`, `::test_no_model_exits_1`, `::test_already_evaluated_exits_0`, `::test_registry_corrupted_exits_1`, `::test_writes_nothing_in_data` |
| R16 | Paramètres LightGBM, sérialisation | `test_cli_train.py::test_two_runs_identical_bytes` (`model.txt`, `oos_equity.json`, `model_card.json`) ; `test_lgbm.py::test_same_seed_same_model_text` ; `tests/data/test_storage.py::test_dumps_oos_equity_canonical` ; `tests/test_repo_hygiene.py::test_numpy_random_confined_to_random_trader` (existant) |
| R17 | Cache O(1), prédiction par lot | `tests/backtest/test_performance.py::test_ml_classifier_run_under_5s`, `::test_fit_segment_under_30s` ; durée réelle du job `weekly-train` relevée à `/spec-verify` |
| R18 | `assert_no_look_ahead_with_data`, `BuildContext.for_data` | `tests/strategies/test_baselines_look_ahead.py::test_registry_type_has_no_look_ahead[ml_classifier-walk_forward\|production-empty\|held]`, `::test_every_registry_type_has_sample_entries` (existant) ; `tests/backtest/test_look_ahead.py::test_with_data_detects_leaky_cache` (stratégie fautive qui lit la ligne `t+1` du cache) |
| Critère 1 | `label_fn` injecté | `tests/models/test_learning.py::test_pipeline_learns_deterministic_label` (`y = 1[ret_5 > 0]`, AUC > 0,95) |
| Critère 2 | Fixture de marche aléatoire figée | `test_learning.py::test_random_walk_auc_near_half_and_not_promoted` (5 tickers + benchmark × 12 ans, seed 7, ≥ 10 000 prédictions) |
| Contrat §5 | `ModelCard`, `OosEquityFile`, `Registry` | `tests/test_schemas.py::test_model_card_validates_json_schema`, `::test_registry_single_champion_validator`, `::test_oos_equity_validates`, `test_generated_schemas_match_committed` (existant) |

## Dépendances ajoutées
| Paquet | Version | Justification |
|---|---|---|
| `lightgbm` | `>=4.7` (4.7.0, dernière publiée) | Famille v1 (spec, vision, architecture). Gradient boosting CPU rapide, modèles texte légers, `pred_contrib` natif (R13), déterminisme configurable (R16). Ses wheels manylinux et Windows n'exigent pas de compilation. Elle tire **`scipy`** (dépendance transitive, environ 35 Mo installés), acceptable en CI (cache uv). |

**Non ajoutée : `scikit-learn`** (spec Q11). AUC, log-loss, accuracy et calibration tiennent en une cinquantaine de
lignes de numpy, testées sur des valeurs calculées à la main. On utilise l'API native `lightgbm.train` /
`lightgbm.Booster`, pas l'enveloppe scikit-learn.

## Risques & mitigations
- **Déterminisme de LightGBM.** Le multithread et la construction des histogrammes peuvent varier. Mitigation :
  `deterministic=True`, `force_col_wise=True`, `num_threads` fixe, aucun bagging ni `feature_fraction` en v1, et un
  test qui compare les octets de deux entraînements. La reproductibilité n'est promise qu'à `uv.lock` et plateforme
  égaux (R16) ; la CI Linux et le poste Windows peuvent donner des `model.txt` différents, ce qui est accepté.
- **`libgomp` sur le runner.** La wheel Linux de LightGBM exige OpenMP. Il est présent sur `ubuntu-latest` ; on le
  vérifie dès la tâche qui ajoute la dépendance (CI verte).
- **Typage `mypy --strict`.** Les annotations de `lightgbm` peuvent être incomplètes. Mitigation : tout passe par
  `models/lgbm.py`, avec au besoin un override `[[tool.mypy.overrides]] module = "lightgbm.*"`
  (`ignore_missing_imports` / `follow_imports = "skip"`). Le reste du code ne voit que le protocole `FittedModel`.
- **Durée des tests.** Les fixtures d'apprentissage (12 ans × 5 tickers) et le harnais en mode walk-forward
  entraînent de vrais modèles. Mitigation : `num_boost_round` et `num_threads` réduits dans les entrées de test,
  durée mesurée dès les premières tâches, et même politique que F05 (marqueur `slow` exécuté en CI seulement si
  plus de 60 s).
- **Critère 2 « non promu ».** Il porte sur une fixture et un seed figés. Une modification du moteur ou des features
  peut changer le percentile et faire échouer le test sans régression réelle. Mitigation : le test affiche les
  valeurs des trois conditions, et le seed n'est changé qu'avec une justification dans le commit.
- **Taille de `model.txt`.** 31 feuilles × 1 000 itérations peuvent approcher 2 Mo. L'early stopping limite à
  quelques centaines d'itérations, R10 garantit l'échec franc, et la taille est mesurée sur des données réalistes
  lors de la vérification.
- **Copie des poids HOLD.** Avec `min_rebalance`, un poids HOLD recopié tel quel ne génère pas d'ordre (écart nul).
  Un test vérifie qu'aucun ordre n'est émis sur un symbole HOLD.
- **Contexte de construction des stratégies.** `build(entry)` reste valable pour les baselines. Seul
  `ml_classifier` exige `BuildContext`, avec une erreur explicite s'il manque. `reference.py` ne construit que des
  baselines, donc il est inchangé.
- **Écriture non transactionnelle sous Windows.** `os.replace` d'un dossier vers une cible inexistante est atomique
  sur un même volume. Le dossier temporaire est créé dans `models/registry/` (même volume) et nettoyé au démarrage
  s'il en reste (`.tmp-*`).

## ADR
**Proposé : `specs/adr/0004-cache-de-features-et-contexte-de-construction.md`** (spec Q2, à écrire en première tâche) :
- **Contexte** : `build` coûte environ 0,5 s par appel et les récurrences dépendent de tout l'historique. Appeler
  `build` à chaque `decide` coûterait environ 24 min par famille.
- **Décision** :
  - un `FeatureCache` est construit une fois sur `MarketData` et lu par date ;
  - il est transmis aux stratégies par `BuildContext` (fabriques du registre) ou par une fermeture (walk-forward) ;
  - `fit` lit les lignes `[history.since, until]` et `decide` la ligne `ctx.date`.
- **Garanties** :
  - F03, lignes `<= t` indépendantes de `T` ;
  - harnais `assert_no_look_ahead_with_data`, cache reconstruit sur `truncated(t)` ;
  - test de `fit` sur cache complet ou tronqué.
- **Options écartées** :
  - `build` à chaque séance (budget) ;
  - calcul incrémental des features (duplication des définitions F03) ;
  - fenêtre de queue (inexacte pour EMA, RSI et ATR) ;
  - amendement de F04 R20 (inutile).
- **Conséquences** :
  - la mémoire du cache est d'environ 85 000 lignes × 28 colonnes × 8 octets, soit environ 19 Mo ;
  - une stratégie ML reçoit des données au-delà de `ctx.date` par construction, donc le harnais devient la seule
    barrière automatisée et devient obligatoire pour tout type du registre (déjà exigé par CLAUDE.md).

## Décisions (validées le 2026-12-05)
1. **`fit` en mode production** : sans effet quand un modèle a été chargé (le harnais appelle toujours `fit`).
2. **`th promote` sans nouveau candidat** : code 1 seulement si la famille n'a aucun modèle dans le registre ; code 0
   « rien à évaluer » si le dernier candidat a déjà été évalué (relance du weekly le même jour).
3. **Écriture d'un modèle (R9)** : le dossier renommé est retiré si l'écriture du registre échoue ; un dossier orphelin
   identique (arrêt brutal) est réenregistré par une relance.
4. **Hyperparamètres par défaut** : `num_leaves 31`, `learning_rate 0.05`, `min_data_in_leaf 100`,
   `num_boost_round 1000`, `early_stopping_rounds 50`, `num_threads 4`.
5. **Calibration** : `min(10, n)` classes quand il y a moins de 10 prédictions.
6. **`TH_MODELS_DIR`** : redirige `models/registry/` (tests, essais locaux), sur le modèle de `TH_DATA_DIR`.
7. **`lgbm_dir5` actif par défaut** dans `config/strategies.yaml`.
8. **ADR 0004** (cache de features et contexte de construction) écrit en première tâche.

## Questions pour l'humain
Aucune.
