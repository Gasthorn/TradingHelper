# Plan — F05 Stratégies baselines

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.

## Résumé de l'approche
F05 livre quatre stratégies, un registre, une fonction de classement et une commande `th backtest random`. Le code
se répartit en couches testables seules :

1. **`strategies/`** : une classe figée (`@dataclass(frozen=True)`) par baseline, sans état (R9). `decide` ne lit
   que `ctx` et ses paramètres :
   - `buy_hold.py` : `BuyHold`, `BuyHoldBenchmark` ;
   - `random_trader.py` : `RandomTrader`, seul module de `src/` qui importe `numpy.random` ;
   - `sma_cross.py` : `SmaCross` ;
   - `registry.py` : `REGISTRY`, `build`, `StrategyConfigError`, validation des `params` par des modèles pydantic
     stricts, un par type.
2. **`backtest/ranking.py`** (nouveau, **pur**, numpy) : `random_percentile`, `HIGHER_IS_BETTER`, `percentile_summary`.
   F06 l'importera pour `th promote`.
3. **`backtest/reference.py`** (nouveau, sans E/S) : `run_reference(...)` simule `buy_hold`, les baselines actives et
   les N random traders avec `engine.run`. Il calcule les métriques (`metrics.compute`) et renvoie un `BaselinesFile`.
   `generated_at`, `git_sha` et `data_hash` sont **reçus en paramètres**, pour rester déterministe et testable.
4. **E/S** :
   - `storage.py` : `baselines_path`, `prices_data_hash` (empreinte des fichiers chargés), écriture par
     `atomic_write_json` ;
   - `cli.py` : sous-application `th backtest` avec la commande `random`, codes de sortie 0/1/2 ;
   - `git_sha` réutilise le point d'injection `cli._git_sha()` de F08/F10.
5. **Contrat §8** : `BaselinesFile` dans `schemas.py`, `schemas/baselines.schema.json`, type TS
   `dashboard/src/types/baselines.ts` généré. Le modèle `Metrics` est **déplacé** de `backtest/metrics.py` vers
   `schemas.py` (ré-exporté par `metrics.py`), car le contrat en dépend. Voir le point de validation 1.

**Période de référence.** `walk_forward` gagne une fonction publique `first_test_session(market_data, train_years,
calendar)`. `split_segments` l'utilise aussi, sans changement de comportement : la période par défaut de F05 et le
premier segment du walk-forward de F06 viennent donc du **même code**.

**Performance.**
- `sma_cross` ne lit que les 200 dernières clôtures de la vue (`view.column(s, "close")[-200:]`). Il appelle
  `indicators.sma(tail[-50:], 50)[-1]` et `indicators.sma(tail, 200)[-1]` : une seule fenêtre chacun. Le résultat est
  identique à la valeur de la série complète, puisque chaque fenêtre est moyennée séparément (F08).
- `random_trader` crée un `default_rng([seed, ordinal])` par séance (quelques dizaines de µs) et tire `2 × 20` uniformes.
- Ordre de grandeur : 104 runs × (< 2 s) ≈ 3,5 min dans le pire cas, pour un budget hebdomadaire de 120 min (P6).

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | Les baselines ne lisent que `ctx.data`, une vue bornée à `t`. `sma_cross` lit `close`, jamais `adj_close`, qui contient des dividendes postérieurs à `t` (Q5). Chaque type du registre passe `assert_no_look_ahead` (R12). Le harnais gagne un paramètre `positions`, pour tester aussi un portefeuille non vide : `H(t)` conditionne les décisions. |
| P2 | **Fort** | Aucune boucle de simulation propre : `reference.py` et F07 passent par `engine.run`. Les baselines sont sans état (R9). Pour chaque baseline, un run en une fois est égal à un run coupé puis repris après un aller-retour JSON, à plusieurs points de coupure. |
| P3 | **Fort** | `buy_hold` sert toujours de `reference` (`excess_vs_buy_hold`). La distribution des random traders est calculée sur la période OOS de F06 (même fonction `first_test_session`). `random_percentile` est exact sur les valeurs brutes. `config/strategies.yaml` active les 4 baselines (F08 R16). |
| P4 | **Fort** | `seed` est recopié dans l'état. Les seeds `0..N−1`, la période, la config, `git_sha` et `data_hash` sont écrits dans le fichier. Le générateur est dérivé de `(seed, date)` (exception documentée dans CLAUDE.md). Les itérations sont triées, et un test vérifie que deux exécutions donnent les mêmes octets. |
| P5 | Moyen | Nouveau contrat §8 : modèle pydantic, JSON Schema généré, type TS généré et vérifié en CI. Fichier écrit atomiquement. Il est commité comme résultat d'évaluation (spec Q2), pas comme donnée dérivée. |
| P6 | Moyen | Fenêtre de queue pour `sma_cross`. Test de performance de chaque baseline : 21 symboles × 2 520 séances en moins de 2 s. |
| P7 | Moyen | `MarketDataError` donne le code 1 sans écriture. Un run qui échoue donne aussi le code 1, et le fichier n'est écrit qu'après **tous** les runs, donc l'ancien reste intact. Aucune écriture dans `portfolios/`, `signals/` ou `runs/`. |
| P8 | Faible | Pas d'UI. Les métriques des baselines et la distribution alimentent l'affichage « performance historique » de F08 et F09. |
| P9 | **Fort** | `mypy --strict`. `ranking.py` est ajouté aux modules purs vérifiés par `test_f04_module_is_pure`, et `reference.py` est vérifié sans E/S. Un test d'hygiène limite `numpy.random` à `strategies/random_trader.py`. Couverture d'au moins 90 % de `strategies/` et `backtest/`, déjà imposée en CI. |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `src/tradinghelper/strategies/__init__.py` | modifier | Ré-exporte `REGISTRY`, `build`, `StrategyConfigError`. |
| `src/tradinghelper/strategies/registry.py` | créer | `REGISTRY`, `build`, `StrategyConfigError`, modèles de paramètres (`NoParams`, `RandomTraderParams`), `BASELINE_TYPES`. |
| `src/tradinghelper/strategies/buy_hold.py` | créer | `BuyHold`, `BuyHoldBenchmark` (R5, R6). |
| `src/tradinghelper/strategies/random_trader.py` | créer | `RandomTrader` (R7, R8). |
| `src/tradinghelper/strategies/sma_cross.py` | créer | `SmaCross` (R10), constantes `FAST = 50`, `SLOW = 200`. |
| `src/tradinghelper/strategies/_common.py` | créer | `candidates(ctx)`, `held(ctx)`, `quoted(ctx, symbol)`, `equal_weights(symbols, reason)` (partagés, purs). |
| `src/tradinghelper/features/indicators.py` | modifier | `sma` : chemin rapide quand la série compte exactement `n` valeurs (moyenne de la série entière, identique bit à bit au chemin par fenêtres ; décision 7, R11). |
| `src/tradinghelper/backtest/ranking.py` | créer | `random_percentile`, `HIGHER_IS_BETTER`, `percentile_summary` (R17, R14). Pur. |
| `src/tradinghelper/backtest/reference.py` | créer | `default_period`, `benchmark_series`, `run_reference` (R13, R14). Sans E/S. |
| `src/tradinghelper/backtest/walk_forward.py` | modifier | `first_data_date` (rendu public) et `first_test_session`, réutilisés par `split_segments` sans changement de comportement. |
| `src/tradinghelper/backtest/metrics.py` | modifier | `Metrics` importé de `schemas.py` et ré-exporté ; aucun changement de calcul. |
| `src/tradinghelper/schemas.py` | modifier | `Metrics` (déplacé), `BaselineRun`, `RandomDistribution`, `PercentileSummary`, `SimulationConfig`, `BaselinesFile` ; entrée `"baselines"` dans `SCHEMA_MODELS`. |
| `schemas/baselines.schema.json` | générer | `uv run th schemas`. |
| `dashboard/src/types/baselines.ts` | générer | `npm run gen:types` (vérifié par la CI). |
| `src/tradinghelper/config.py` | modifier | `BacktestConfig.train_years: int >= 1 = 5` (R4). |
| `config/backtest.yaml` | modifier | `train_years: 5` commenté. |
| `config/strategies.yaml` | modifier | Les 4 baselines actives (R3). |
| `src/tradinghelper/data/storage.py` | modifier | `baselines_path(root)`, `prices_data_hash(root, symbols)`. |
| `src/tradinghelper/cli.py` | modifier | Sous-application `backtest` avec la commande `random` (R13–R16). |
| `tests/support/look_ahead.py` | modifier | Paramètre facultatif `positions` de `assert_no_look_ahead` (défaut vide, comportement inchangé). |
| `tests/market_fixtures.py` | modifier | `gbm_market(symbols, sessions, *, mu, sigma, seed)` (marche géométrique seedée, test de cohérence) ; fixture avec un ticker sans barre au premier jour. |
| `tests/strategies/test_registry.py` | créer | R1, R2, R3. |
| `tests/strategies/test_buy_hold.py`, `test_random_trader.py`, `test_sma_cross.py` | créer | R5 à R10. |
| `tests/strategies/test_baselines_look_ahead.py` | créer | R12. |
| `tests/strategies/test_baselines_resume.py` | créer | R9 (reprise == run en une fois, P2). |
| `tests/backtest/test_ranking.py` | créer | R17, percentiles. |
| `tests/backtest/test_reference.py`, `test_reference_coherence.py` | créer | R13, R14, test de cohérence. |
| `tests/backtest/test_walk_forward.py` | modifier | `first_test_session` == début du premier segment. |
| `tests/backtest/test_performance.py` | modifier | Paramétré sur les 4 baselines (R11) ; sauté quand la couverture instrumente le code (décision 8). |
| `.github/workflows/ci.yml` | modifier | Étape « Performance » : `test_performance.py` lancé sans couverture (`--no-cov`, décision 8). |
| `tests/test_cli_backtest.py` | créer | R13 à R16 de bout en bout (`TH_DATA_DIR`, horloge et `git_sha` injectés). |
| `tests/test_config.py`, `tests/test_schemas.py`, `tests/data/test_storage.py`, `tests/test_repo_hygiene.py` | modifier | `train_years`, `BaselinesFile`, `prices_data_hash`, pureté de `ranking.py`, confinement de `numpy.random`, documentation. |
| `specs/adr/0003-backtests-de-reference-commites.md` | créer | ADR proposé (voir plus bas). |
| `README.md`, `CLAUDE.md`, `specs/02-architecture.md` | modifier | Commande `th backtest random`, modules `ranking.py` (pur) et `reference.py`, fichiers de `strategies/`. |

## Interfaces / signatures
```python
# src/tradinghelper/strategies/registry.py
class StrategyConfigError(ValueError): ...           # message : "<id> : <champ> : <motif>"

StrategyFactory = Callable[[StrategyEntry], Strategy]
REGISTRY: Final[Mapping[str, StrategyFactory]]       # MappingProxyType ; clés : types
BASELINE_TYPES: Final[frozenset[str]] = frozenset({"buy_hold", "buy_hold_spy", "random_trader", "sma_cross"})

class NoParams(BaseModel):            model_config = ConfigDict(extra="forbid", frozen=True)
class RandomTraderParams(BaseModel):  # extra="forbid", strict=True (refuse bool et "42")
    seed: Annotated[int, Field(ge=0)]
    p_trade: Annotated[float, Field(gt=0, le=1)] = 0.1

def build(entry: StrategyEntry) -> Strategy: ...     # type inconnu, params invalides, id ≠ random_s{seed}
```

```python
# src/tradinghelper/strategies/_common.py   (pur)
def candidates(ctx: DecisionContext) -> tuple[str, ...]: ...      # ctx.data.universe (trié, benchmark exclu)
def held(ctx: DecisionContext) -> frozenset[str]: ...             # H(t) : candidats avec qty > 0
def quoted(ctx: DecisionContext, symbol: str) -> bool: ...        # ctx.data.bar(symbol, ctx.date) is not None
def equal_weights(symbols: Iterable[str], reason: str) -> TargetWeights: ...   # 1/n chacun, triés ; {} si vide

# src/tradinghelper/strategies/buy_hold.py
@dataclass(frozen=True)
class BuyHold:          id: str; seed: None = None      # fit : no-op ; decide : R5 (raison "buy_hold")
@dataclass(frozen=True)
class BuyHoldBenchmark: id: str; seed: None = None      # R6 : {benchmark: 1.0} si aucune position (toutes)

# src/tradinghelper/strategies/random_trader.py
@dataclass(frozen=True)
class RandomTrader:
    id: str
    seed: int
    p_trade: float = 0.1
    def draws(self, day: date, symbols: Sequence[str]) -> dict[str, Literal["BUY", "SELL"]]: ...
        # default_rng([seed, day.toordinal()]) ; rng.random(2) par symbole trié, toujours consommé
    def decide(self, ctx: DecisionContext) -> TargetWeights | None: ...   # R8 (raison "random")

# src/tradinghelper/strategies/sma_cross.py
FAST: Final = 50
SLOW: Final = 200
@dataclass(frozen=True)
class SmaCross:         id: str; seed: None = None      # R10 (raison "sma50>sma200")
```

```python
# src/tradinghelper/backtest/ranking.py   (pur : numpy, typing, collections, math)
HIGHER_IS_BETTER: Final[Mapping[str, bool]]          # 11 métriques classables (spec, Définitions)
PERCENTILES: Final = (5, 25, 50, 75, 95)

def random_percentile(value: float | None, distribution: Sequence[float | None], *,
                      higher_is_better: bool = True) -> float | None: ...
def percentile_summary(values: Sequence[float | None]) -> PercentileSummary: ...
    # numpy.percentile(method="linear") sur les valeurs non nulles ; tous None si aucune
```

```python
# src/tradinghelper/backtest/walk_forward.py   (ajouts)
def first_data_date(market_data: MarketData) -> date: ...           # ex-_first_data_date (décision F04 n° 11)
def first_test_session(market_data: MarketData, train_years: int, calendar: NyseCalendar) -> date: ...
    # première séance >= add_years(first_data_date, train_years) et <= last_date ; WalkForwardError sinon

# src/tradinghelper/backtest/reference.py   (sans E/S)
class ReferenceError(ValueError): ...                 # arguments invalides → code 2

def default_period(market_data: MarketData, config: BacktestConfig,
                   calendar: NyseCalendar) -> tuple[date, date]: ...
def benchmark_series(market_data: MarketData) -> dict[date, float]: ...   # adj_close du benchmark
def run_reference(market_data: MarketData, entries: Sequence[StrategyEntry], config: BacktestConfig, *,
                  start: date, end: date, n: int, p_trade: float, calendar: NyseCalendar,
                  generated_at: datetime, git_sha: str | None, data_hash: str) -> BaselinesFile: ...
    # 1. buy_hold (référence) ; 2. entrées actives de type ∈ BASELINE_TYPES (triées par id, buy_hold dédoublonné) ;
    # 3. seeds 0..n-1 ; period = [première, dernière] séance simulée ; toute exception d'un run est propagée
```

```python
# src/tradinghelper/schemas.py   (contrat §8)
class Metrics(BaseModel): ...                         # déplacé de backtest/metrics.py, champs inchangés
class PercentileSummary(BaseModel): p5, p25, p50, p75, p95: float | None
class SimulationConfig(BaseModel): initial_capital, commission_fixed, commission_pct, slippage_bps,
                                   min_rebalance, risk_free_rate: float; train_years: int
class BaselineRun(BaseModel):     strategy_id: str; type: str; seed: int | None; metrics: Metrics
class RandomDistribution(BaseModel):
    p_trade: float
    seeds: list[int]
    metrics: dict[MetricName, list[float | None]]     # même longueur que seeds (validateur)
    percentiles: dict[MetricName, PercentileSummary]
class BaselinesFile(BaseModel):
    schema_version: Literal[1]; generated_at: datetime; git_sha: str | None
    data_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    period: tuple[date, date]                         # start <= end (validateur)
    config: SimulationConfig; baselines: list[BaselineRun]; random: RandomDistribution
```

```python
# src/tradinghelper/data/storage.py   (ajouts)
def baselines_path(root: Path) -> Path: ...           # root / "backtests" / "baselines.json"
def prices_data_hash(root: Path, symbols: Sequence[str]) -> str: ...
    # "sha256:" + sha256(Σ par symbole trié : f"{SYMBOL}\n".encode() + octets du fichier) (contrat §8)

# src/tradinghelper/cli.py
backtest_app = typer.Typer(no_args_is_help=True); app.add_typer(backtest_app, name="backtest")

@backtest_app.command("random")
def backtest_random(ctx: typer.Context, n: int = 100, p_trade: float = 0.1,
                    start: str | None = None, end: str | None = None) -> None: ...
    # S = calendar.last_closed_session(_now()) ; load_market_data(data_dir(), …, last_session=S)
    # code 2 : StrategyConfigError, ReferenceError, n < 1, p_trade ∉ ]0,1], date invalide, start > end,
    #          aucune séance dans la période ;
    # code 1 : MarketDataError, exception pendant un run (aucune écriture) ;
    # code 0 : atomic_write_json(baselines_path, file.model_dump(mode="json")) + résumé stdout
```

### Comportement détaillé
- **`build`** : il cherche `REGISTRY[entry.type]`, valide `entry.params` avec le modèle du type et convertit une
  `ValidationError` en `StrategyConfigError(f"{id} : params.{champ} : {motif}")`. Pour `random_trader`, il vérifie
  aussi que `entry.id == f"random_s{seed}"`.
- **`BuyHold.decide`** : SI `held(ctx)` est vide, poids égaux sur les `quoted` parmi `candidates` (`None` s'il n'y en a
  aucun) ; SINON `None`.
- **`BuyHoldBenchmark.decide`** : SI aucune quantité n'est positive dans `ctx.positions` et que le benchmark est coté,
  `{benchmark: 1.0}` ; SINON `None`.
- **`RandomTrader.decide`** :
  - `H = held(ctx)` ;
  - `draws` sur `candidates`, en consommant toujours deux tirages par candidat ;
  - `H' = (H ∪ {BUY cotés}) − {SELL cotés}` ;
  - `None` si `H' == H`, SINON `equal_weights(H', "random")`.
- **`SmaCross.decide`** :
  - `E = {s ∈ candidates cotés : len(dates) >= 200 et sma50 > sma200} ∪ {s ∈ H non cotés}` ;
  - `None` si `E == H`, SINON `equal_weights(E, "sma50>sma200")`.

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `REGISTRY`, `build`, protocole `Strategy` | `tests/strategies/test_registry.py::test_registry_has_four_baseline_types`, `::test_build_returns_configured_id[<type>]`, `::test_unknown_type_raises`, `::test_baselines_satisfy_strategy_protocol` (`isinstance` sur le protocole `runtime_checkable`), `::test_fit_is_noop` |
| R2 | `NoParams`, `RandomTraderParams`, contrôle de l'`id` | `test_registry.py::test_invalid_params_raise[unexpected_param\|seed_missing\|seed_negative\|seed_bool\|p_trade_zero\|p_trade_gt_1\|id_mismatch]` (message contenant `id` et champ), `::test_seed_copied_to_strategy` ; `tests/test_cli_backtest.py::test_invalid_strategy_config_exits_2` |
| R3 | `config/strategies.yaml` | `test_registry.py::test_default_config_has_four_active_baselines`, `::test_default_config_entries_build` |
| R4 | `BacktestConfig.train_years` | `tests/test_config.py::test_train_years_default_5`, `::test_train_years_rejects_zero` |
| R5 | `BuyHold` | `tests/strategies/test_buy_hold.py::test_empty_portfolio_equal_weights_on_quoted`, `::test_missing_first_day_ticker_never_bought` (moteur, fixture), `::test_none_once_invested_despite_drift`, `::test_no_quoted_candidate_returns_none`, `::test_dividend_kept_in_cash`, `::test_benchmark_excluded` |
| R6 | `BuyHoldBenchmark` | `test_buy_hold.py::test_spy_only_benchmark_held`, `::test_spy_none_when_benchmark_not_quoted`, `::test_no_other_baseline_holds_benchmark` (4 baselines sur la fixture, moteur) |
| R7 | `RandomTrader.draws` | `tests/strategies/test_random_trader.py::test_draws_depend_only_on_seed_and_date`, `::test_call_order_irrelevant` (dates mélangées, instance neuve), `::test_two_draws_consumed_per_candidate` (barre supprimée → tirages des suivants inchangés), `::test_draws_match_reference_values` (valeurs figées pour `seed=42`, une date), `::test_buy_side_frequency` (hypothesis/statistique bornée sur 10 000 tirages : `p_trade` et 50/50 à ±3σ) |
| R8 | `RandomTrader.decide` | `test_random_trader.py::test_unchanged_set_returns_none`, `::test_buy_held_or_sell_unheld_no_effect`, `::test_unquoted_draw_ignored`, `::test_empty_set_all_cash`, `::test_equal_weights_on_new_set` |
| R9 | Classes figées, état dérivé de `ctx` | `tests/strategies/test_baselines_resume.py::test_resume_equals_single_run[<type>-<coupure>]` (aller-retour JSON, coupure avec ordres en attente), `::test_same_decision_fresh_instance[<type>]`, `::test_random_s42_twice_same_curve` |
| R10 | `SmaCross` | `tests/strategies/test_sma_cross.py::test_no_weight_before_200th_bar`, `::test_first_position_at_201st_open` (moteur), `::test_golden_and_death_cross_dates` (fixture construite), `::test_equality_not_eligible`, `::test_unchanged_set_returns_none`, `::test_uses_close_not_adj_close` (fixture avec dividende), `::test_tail_sma_equals_full_series_sma` (comparé à `indicators.sma` sur la série complète), `::test_unquoted_held_keeps_status` |
| R11 | Fenêtre de queue, tirages bon marché | `tests/backtest/test_performance.py::test_baseline_run_under_2s[buy_hold\|buy_hold_spy\|random_s42\|sma_cross]` (21 symboles × 2 520 séances) |
| R12 | Harnais étendu (`positions`) | `tests/strategies/test_baselines_look_ahead.py::test_registry_type_has_no_look_ahead[<type>-empty\|held]` (seeds 0 et 42 pour `random_trader`) ; `tests/backtest/test_look_ahead.py` existants inchangés |
| R13 | `run_reference`, `default_period`, `first_test_session` | `tests/backtest/test_reference.py::test_runs_buy_hold_active_baselines_and_seeds`, `::test_reference_curve_is_buy_hold`, `::test_default_period_matches_walk_forward_first_segment`, `::test_explicit_period_respected`, `::test_benchmark_series_is_adj_close` ; `tests/backtest/test_walk_forward.py::test_first_test_session_is_first_segment_start` ; `tests/backtest/test_reference_coherence.py::test_median_random_cagr_close_to_buy_hold` (5 tickers × 10 ans, seeds 0..99, frais nuls, `< 3 pts`) |
| R14 | `BaselinesFile`, `percentile_summary`, `prices_data_hash`, écriture | `test_reference.py::test_file_contents` (période, config, seeds `0..4`, 5 valeurs par métrique, `random_s42` présent), `::test_percentiles_equal_numpy` ; `tests/backtest/test_ranking.py::test_percentile_summary_ignores_none`, `::test_percentile_summary_all_none` ; `tests/data/test_storage.py::test_prices_data_hash_reference_value`, `::test_prices_data_hash_changes_with_bytes` ; `tests/test_schemas.py::test_baselines_file_validates_json_schema`, `::test_baselines_metric_lists_match_seeds`, `test_generated_schemas_match_committed` (existant) ; `tests/test_cli_backtest.py::test_random_writes_baselines_file` |
| R15 | Codes de sortie, écriture finale unique | `test_cli_backtest.py::test_corrupted_price_file_exits_1_file_unchanged`, `::test_failing_run_exits_1_no_partial_file` (stratégie injectée qui lève), `::test_invalid_args_exit_2[n_0\|p_trade_0\|p_trade_gt_1\|start_after_end\|bad_date\|no_session]`, `::test_writes_nothing_else` (contenu de `data/` avant et après, hors `backtests/`) |
| R16 | Tri, valeurs non arrondies, horloge et SHA injectés | `test_cli_backtest.py::test_two_runs_identical_bytes` |
| R17 | `random_percentile`, `HIGHER_IS_BETTER` | `test_ranking.py::test_above_all_is_1`, `::test_below_all_is_0`, `::test_ties_half_weight`, `::test_lower_is_better_inverted`, `::test_none_values_ignored`, `::test_none_or_empty_returns_none`, `::test_result_in_unit_interval` (hypothesis), `::test_direction_table_matches_spec` |
| P9 (critère) | Couverture, pureté | `tests/test_repo_hygiene.py::test_f04_module_is_pure[backtest/ranking.py]`, `::test_reference_module_does_no_io`, `::test_numpy_random_confined_to_random_trader`, `::test_docs_list_backtest_modules` (mis à jour) ; couverture d'au moins 90 % en CI (existante) |

## Dépendances ajoutées
Aucune. `numpy` (indicateurs, aléa, percentiles), `pydantic`, `typer`, `hypothesis` et `jsonschema` sont déjà
déclarés.

## Risques & mitigations
- **Durée du test de cohérence.** 100 runs de 6 symboles sur 2 520 séances prennent environ 30 à 60 s selon le
  moteur. Mitigation : mesure dès la tâche concernée. Au-delà de 60 s, on choisit l'une des options du point de
  validation 4, sans changer le critère de la spec.
- **Taille et bruit du diff de `baselines.json`.** `atomic_write_json` (indentation 2) met une valeur par ligne :
  environ 1 500 lignes, de l'ordre de 50 Ko, réécrites en grande partie chaque semaine. C'est acceptable (P5 vise les
  données brutes). Si besoin, un sérialiseur compact, une liste par ligne, pourra suivre.
- **Déplacement de `Metrics` dans `schemas.py`.** Risque d'import circulaire, de changement du schéma du portefeuille,
  ou de mypy cassé. Mitigation : `metrics.py` ré-exporte `Metrics`, les tests F04 restent inchangés, et le test
  d'hygiène des modules purs est mis à jour (`metrics.py` importe déjà `tradinghelper.backtest.state`, qui importe
  `schemas`).
- **Trajectoires aléatoires sensibles à l'univers.** Ajouter un ticker décale les tirages de ceux qui le suivent dans
  l'ordre trié. C'est conforme à R7, mais `random_s42` en paper trading change alors de trajectoire. Point documenté
  dans le README, sans mitigation technique.
- **Égalité exacte en reprise.** Les baselines sont des fonctions de `ctx` et le moteur est déjà prouvé exact (F04),
  donc le risque est faible. Il est couvert par le test paramétré sur les 4 types et plusieurs coupures.
- **Seuils flottants de `sma_cross`.** `sma50 > sma200` sur des moyennes très proches peut basculer selon l'ordre de
  sommation. Mitigation : même fonction `indicators.sma` sur une fenêtre identique, donc le même résultat bit à bit que
  la série complète (testé).
- **Harnais limité au portefeuille vide.** Il ne testait que `positions = {}`. Mitigation : paramètre `positions`
  ajouté, rétro-compatible.

## ADR
**Proposé : `specs/adr/0003-backtests-de-reference-commites.md`.** Il trace la décision Q2 de la spec :
- un résultat d'évaluation (`data/backtests/baselines.json`) est commité chaque semaine, alors que P5 exclut les
  données dérivées ;
- options écartées : recalcul à chaque déploiement (environ 4 min par daily), artefact de workflow (non versionné,
  expire) ;
- conséquences : provenance par `git_sha` et `data_hash`, diff hebdomadaire, F06 vérifie la période.

L'aléa dérivé de `(seed, date)` est déjà justifié dans la spec (Q6) et dans CLAUDE.md : pas d'ADR séparé.

## Décisions (validées le 2026-12-05)
1. **`Metrics` déplacé dans `schemas.py`** (contrat §8, futur F08 R17) et ré-exporté par `backtest/metrics.py` : calculs
   et tests F04 inchangés.
2. **Harnais anti-look-ahead étendu** : paramètre facultatif `positions` de `assert_no_look_ahead` (défaut vide,
   rétro-compatible), pour tester les baselines avec un portefeuille détenu.
3. **Détails hors spec** :
   - raisons des ordres : `"buy_hold"`, `"random"`, `"sma50>sma200"` ;
   - paramètres de `random_trader` validés en mode strict (`seed: true` ou `"42"` refusés) ;
   - `baselines.json` écrit par `atomic_write_json` (indentation 2).
4. **Test de cohérence** : si sa durée mesurée dépasse 60 s, il porte un marqueur `slow` déclaré dans `pyproject.toml`.
   Il est exclu par défaut en local et exécuté en CI (`-m slow` ajouté à l'étape Tests), sans modifier le critère de
   la spec.
5. **ADR 0003** (« backtests de référence commités ») écrit en première tâche.
6. **Protocole `Strategy` en propriétés** (validée pendant T8) : une dataclass figée ne satisfait pas, pour
   `mypy --strict`, un protocole dont `id` et `seed` sont des attributs modifiables. `id` et `seed` deviennent des
   propriétés en lecture seule dans `strategies/base.py` (F04). Le moteur ne fait que les lire ; les classes à
   attributs ordinaires restent conformes. Les baselines restent figées (R9).
7. **Budget de `sma_cross` (validée pendant T16)** : mesuré à 3,96 s en local (21 symboles x 2 520 séances), au-delà
   du budget de 2 s (R11). La fenêtre de queue ne suffit pas : le coût fixe de chaque appel à `indicators.sma`
   (`sliding_window_view`, 92 840 appels) domine. Deux optimisations, sans changement de décision (trades identiques) :
   (a) `_common.quoted` compare la dernière date de la vue à `ctx.date` au lieu de construire une `Bar` ;
   (b) `indicators.sma` prend un chemin rapide quand `len(x) == n` (moyenne de la série entière), identique bit à bit
   au chemin par fenêtres (test de propriété). La spec (R10 : `indicators.sma` sur les 200 dernières barres) est
   inchangée ; F03 et F08 n'empruntent pas ce chemin sur leurs séries longues. Mesure : 1,31 s.
8. **Budgets de performance mesurés sans couverture (validée pendant T23)** : la CI lance les tests avec `--cov`, qui
   instrumente chaque ligne exécutée ; `sma_cross` y passe de 1,48 s à 3,0-3,3 s (2,03 s avec `COVERAGE_CORE=sysmon`),
   au-delà du budget de 2 s, alors que R11 (comme F04 R21) vise un run normal. Les tests de
   `tests/backtest/test_performance.py` se sautent donc quand un traceur ou l'outil de couverture de
   `sys.monitoring` est actif, et une étape CI dédiée les lance avec `--no-cov` ; `tests/test_repo_hygiene.py`
   vérifie cette étape. Le budget et la fixture sont inchangés.

## Questions pour l'humain
Aucune.
