# Plan — F03 Feature engineering & labels

> Généré par `/spec-plan`. À relire et valider avant `/spec-tasks`.

## Résumé de l'approche
F03 livre une **API Python** sans commande `th`. Les features sont recalculées en mémoire à chaque usage (R8). L'API a
quatre couches, chacune testable seule :

1. **`features/indicators.py`** (pur, numpy, existant F08) : ajout de `ema`, `macd`, `atr_wilder`, `rolling_max`,
   `rolling_std` (R1). Mêmes conventions que `sma` / `rsi_wilder` : entrée 1-D non modifiée, sortie de même longueur,
   `NaN` pendant le warm-up. Les récurrences (EMA, ATR) sont des boucles Python simples, comme `rsi_wilder` : le coût
   est d'environ 9 boucles × 4 300 séances × 21 symboles, soit moins d'une seconde.
2. **`features/adjusted.py`** (nouveau, pur, numpy) : `AdjustedBars`, les barres d'un symbole jusqu'à `until`, en prix
   ajustés (`× adj_close / close`, Définitions). Ce module est partagé par `builder` et `labels`, ce qui donne une
   seule définition de l'ajustement.
3. **`features/builder.py`** (pandas autorisé, décision Q5) : le calcul se fait en numpy, symbole par symbole
   (`symbol_features`, `benchmark_features`, purs). pandas ne sert qu'à l'**assemblage** final : jointure des colonnes
   `spy_*` par date (`searchsorted`), masque « toutes features finies », tri stable `(date, symbol)` par `np.lexsort`,
   puis une seule construction de `DataFrame`.
4. **`features/labels.py`** (pandas autorisé) : `direction` calcule le label à partir des ouvertures ajustées, borné
   par `until` (R6).

**Entrée commune :** `build` et `direction` acceptent un `PriceHistory` (F04), donc un `MarketData` ou une
`MarketDataView`. Une stratégie peut ainsi les appeler depuis `fit(history, until)` ou `decide(ctx)` (sur `ctx.data`),
sans jamais recevoir les données complètes (P1). La borne `until` est appliquée par `searchsorted` sur les dates de
chaque symbole. Comme une vue ne contient que des barres `<= view.until`, `until` ne peut que la restreindre.

**Propriété clé, conséquence de R3 :** les lignes `<= t` de `build(data, until=T)` sont identiques pour tout `T >= t`.
Le test de propriété le vérifie. F06 pourra s'appuyer dessus pour ne pas recalculer toute la matrice à chaque séance
(voir Risques).

## Vérification constitution
| Principe | Impact | Comment il est respecté |
|---|---|---|
| P1 | **Fort** | (1) Chaque indicateur ne lit que les index `<= t` ; les tests hypothesis existants (F08) sont étendus aux nouveaux indicateurs. (2) `build` et `direction` tronquent chaque symbole à `until` avant tout calcul. (3) Pas de normalisation globale : chaque feature est un ratio local (R3). (4) Le label n'utilise que des barres `<= until`, donc jamais la période de test d'un walk-forward. (5) Les labels ne sont jamais exposés à `decide` (`DecisionContext` à 6 attributs, déjà testé par F04). (6) Le test de propriété compare `build(data, until=t)` à `build(data.truncated(t_k), until=t)`, où `truncated` est une copie **physiquement** tronquée. |
| P2 | Faible | Aucune logique de décision. Le même `build` sert au backtest et au paper trading. |
| P3 | Aucun | — |
| P4 | Moyen | Aucune stochasticité. Les symboles sont itérés dans l'ordre trié de `PriceHistory`, avec un tri stable `lexsort` et un ordre de colonnes figé (`FEATURE_COLUMNS`). Test : deux appels donnent `DataFrame.equals`. `FEATURE_SET_VERSION` permettra à F06 de tracer le jeu de features. |
| P5 | Moyen | Rien n'est écrit sur disque (R8). Les modules `builder`, `labels` et `adjusted` n'importent aucun module d'E/S ; un test d'hygiène l'impose, et un test d'exécution vérifie qu'un répertoire de travail vide le reste. Aucun contrat JSON modifié. |
| P6 | Moyen | Calcul numpy par symbole, un seul `DataFrame`. Test de performance en CI : 21 symboles × 4 300 séances en moins de 30 s (mesure visée : moins de 3 s). |
| P7 | Faible | Entrée déjà validée par `load_market_data` (F04). `build` refuse explicitement un benchmark absent. |
| P8 | Aucun | Pas d'UI. |
| P9 | Fort | `mypy --strict` (pandas typé par `pandas-stubs`, déjà en `dev`) ; ruff ; tests de référence calculés sans numpy ; hypothesis. `features/` n'est pas soumis au seuil de 90 %, mais la couverture visée est complète (fonctions pures). |

## Fichiers
| Fichier | Action | Rôle |
|---|---|---|
| `src/tradinghelper/features/indicators.py` | modifier | Ajout de `ema`, `macd`, `atr_wilder`, `rolling_max`, `rolling_std` (R1). `sma`, `bollinger`, `rsi_wilder` inchangés. |
| `src/tradinghelper/features/adjusted.py` | créer | `AdjustedBars`, `adjusted_bars(history, symbol, until)` (pur, numpy). |
| `src/tradinghelper/features/builder.py` | créer | `FEATURE_COLUMNS`, `FEATURE_SET_VERSION`, `BB_FLAT_TOLERANCE`, `symbol_features`, `benchmark_features`, `build` (R2 à R5). |
| `src/tradinghelper/features/labels.py` | créer | `label_name`, `direction` (R6). |
| `tests/features/test_indicators.py` | modifier | Références et warm-up des nouveaux indicateurs ; `test_no_lookahead` et `test_warmup_lengths` étendus. |
| `tests/features/test_adjusted.py` | créer | Facteur d'ajustement, troncature à `until`, vue et `MarketData`. |
| `tests/features/test_builder.py` | créer | R2 à R5 : colonnes, valeurs de référence, cas limites, benchmark, index, déterminisme. |
| `tests/features/test_builder_properties.py` | créer | Test hypothesis de non-look-ahead de `build` et `direction` (R3, R4, R6). |
| `tests/features/test_labels.py` | créer | R6 : exemples construits, `NaN` de fin, bornage par `until`, paramètres invalides. |
| `tests/features/test_performance.py` | créer | R8 : budget de 30 s. |
| `tests/features/make_reference.py` | créer | Générateur des fixtures de référence **sans numpy** (`fractions.Fraction`, `decimal` pour les racines et le logarithme), avec option `--check`. Contrairement à F08 (script hors dépôt), il est versionné pour que les références restent reproductibles. |
| `tests/fixtures/features/indicators_reference.json` | générer | Série de 60 clôtures et OHLC : `ema10`, `macd` (×3), `atr14`, `rolling_max`, `rolling_std` à 1e-12. |
| `tests/fixtures/features/matrix_reference.json` | générer | Un symbole (300 séances, un dividende : `adj_close ≠ close`, un volume nul) + benchmark : valeur attendue de chaque colonne de R2 aux index `[premier défini, +1, 260, 299]`. |
| `tests/test_repo_hygiene.py` | modifier | pandas autorisé dans `features/builder.py` et `features/labels.py` (en plus de `data/source.py`) ; `features/adjusted.py` pur ; `builder`, `labels` et `adjusted` sans import d'E/S ni appel à `open`. |
| `CLAUDE.md` | modifier | Commande `uv run python tests/features/make_reference.py [--check]` ; `features/adjusted.py` cité parmi les modules purs. |
| `specs/02-architecture.md` | modifier | Arborescence : `features/ indicators.py, adjusted.py, builder.py, labels.py`. |

Aucune modification de `schemas.py`, de `schemas/` ni des contrats. `feature_set_version` dans `model_card.json` est
laissé à F06 (décision Q6).

## Interfaces / signatures
```python
# features/indicators.py (numpy uniquement)
def ema(x: npt.ArrayLike, n: int) -> FloatArray: ...
    # α = 2/(n+1) ; index n-1 = moyenne simple des n premières valeurs ; NaN avant.
    # Les NaN de tête de x sont sautés : la première valeur est à (premier index fini) + n - 1.
    # Utilisé par macd pour la ligne de signal ; un NaN après le premier index fini lève ValueError.
def macd(
    x: npt.ArrayLike, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[FloatArray, FloatArray, FloatArray]: ...
    # (ligne, signal, histogramme) ; ligne définie à partir de slow-1, signal et histogramme à partir de
    # slow+signal-2 ; ValueError si fast >= slow.
def atr_wilder(
    high: npt.ArrayLike, low: npt.ArrayLike, close: npt.ArrayLike, n: int = 14
) -> FloatArray: ...
    # TR défini à partir de t=1 ; index n = moyenne de TR_1..TR_n ; puis (atr*(n-1) + TR)/n ;
    # ValueError si les longueurs diffèrent.
def rolling_max(x: npt.ArrayLike, n: int) -> FloatArray: ...    # fenêtre t-n+1..t ; NaN pour t < n-1
def rolling_std(x: npt.ArrayLike, n: int, ddof: int = 0) -> FloatArray: ...
    # NaN pour t < n-1 ; ValueError si n <= ddof. Une fenêtre contenant un NaN donne NaN : appliqué à
    # logret_1 (NaN en 0), vol_20 est donc défini à partir de 20 sans traitement particulier.

# features/adjusted.py (pur, numpy)
@dataclass(frozen=True)
class AdjustedBars:
    dates: DateArray          # datetime64[D], barres <= until
    open: FloatArray          # open × adj_close/close
    high: FloatArray
    low: FloatArray
    close: FloatArray         # = adj_close
    volume: FloatArray        # tel que stocké
def adjusted_bars(history: PriceHistory, symbol: str, until: date) -> AdjustedBars: ...

# features/builder.py (pandas autorisé)
FEATURE_SET_VERSION: Final = 1
FEATURE_COLUMNS: Final[tuple[str, ...]] = (
    "ret_1", "ret_5", "ret_20", "logret_1", "logret_5", "logret_20",
    "close_sma_10", "close_sma_20", "close_sma_50", "close_sma_200",
    "close_ema_10", "close_ema_20", "close_ema_50", "close_ema_200",
    "rsi_14", "macd", "macd_signal", "macd_hist", "bb_pctb_20", "bb_width_20",
    "atr_14", "vol_20", "volume_rel_20", "drawdown_252",
    "spy_ret_1", "spy_ret_5", "spy_ret_20", "spy_vol_20",
)  # 28 colonnes, ordre de R2
BENCHMARK_COLUMNS: Final = ("spy_ret_1", "spy_ret_5", "spy_ret_20", "spy_vol_20")
BB_FLAT_TOLERANCE: Final = 1e-9   # amendement A1 : bandes « confondues » si (haut-bas) <= 1e-9 × milieu

class FeatureError(ValueError): ...   # benchmark absent de l'historique (R4)

def symbol_features(bars: AdjustedBars) -> dict[str, FloatArray]: ...    # 24 colonnes propres au symbole
def benchmark_features(bars: AdjustedBars) -> dict[str, FloatArray]: ... # 4 colonnes spy_*
def build(market_data: PriceHistory, until: date) -> pd.DataFrame: ...
    # index MultiIndex ("date": datetime.date, "symbol": str), trié, unique ; colonnes FEATURE_COLUMNS float64.
    # Lignes : symboles de market_data.universe (benchmark exclu), date <= until, toutes features finies.

# features/labels.py (pandas autorisé)
def label_name(h: int) -> str: ...   # "dir_5"
def direction(
    market_data: PriceHistory, until: date, h: int = 5, threshold: float = 0.0
) -> pd.Series: ...
    # Index (date, symbol) de **toutes** les barres <= until de l'univers (warm-up compris, à joindre par
    # l'appelant) ; float64 ∈ {0.0, 1.0, NaN} ; nom dir_{h}.
    # ValueError si h < 1 ou threshold non fini.
```

**Détails d'implémentation retenus :**
- `ret_n = c[n:] / c[:-n] - 1` et `logret_n = log(c[n:] / c[:-n])`, vectorisés.
- `close_sma_n` réutilise `sma` ; `bb_*` réutilise `bollinger` (R1 : pas de duplication).
- `drawdown_252 = c / rolling_max(c, 252) - 1`.
- `vol_20 = rolling_std(logret_1, 20, ddof=1) × √252`.
- `volume_rel_20 = volume / sma(volume, 20)`, avec `NaN` si la moyenne est nulle (calcul sous
  `np.errstate(divide="ignore", invalid="ignore")`, puis masque).
- Les colonnes `spy_*` sont calculées sur les barres du benchmark puis reportées sur chaque date du symbole par
  `searchsorted`. Une date absente du benchmark donne `NaN`, et la ligne est supprimée.
- Une sortie vide est un `DataFrame` de 0 ligne, avec le même `MultiIndex` nommé et des colonnes `float64`.

## Traçabilité exigences → design → tests
| Exigence | Élément de design | Test(s) prévu(s) |
|---|---|---|
| R1 | `ema`, `macd`, `atr_wilder`, `rolling_max`, `rolling_std` | `tests/features/test_indicators.py::test_ema_reference_values`, `::test_macd_reference_values`, `::test_atr_reference_values`, `::test_rolling_max_reference_values`, `::test_rolling_std_reference_values[0\|1]` (1e-9, fixture sans numpy) ; `::test_warmup_lengths[…]` étendu ; `::test_no_lookahead[…]` étendu ; `::test_ema_skips_leading_nan`, `::test_macd_fast_ge_slow_raises`, `::test_atr_length_mismatch_raises`, `::test_rolling_std_n_le_ddof_raises` ; tests F08 existants inchangés (`sma`, `bollinger`, `rsi_wilder`) ; `test_repo_hygiene.py::test_indicators_module_is_pure` (inchangé). |
| R2 | `FEATURE_COLUMNS`, `symbol_features`, `benchmark_features`, `BB_FLAT_TOLERANCE` | `tests/features/test_builder.py::test_columns_exact_order`, `::test_matrix_reference_values` (chaque colonne, 1e-6, fixture avec dividende), `::test_first_defined_index[col]`, `::test_scale_invariance` (prix × 7,3 → features identiques à 1e-12), `::test_flat_series_bollinger` (`bb_pctb_20 = 0.5`, `bb_width_20 = 0`, aucune valeur infinie), `::test_zero_volume_window_drops_row`, `::test_spy_columns_match_direct_computation`, `::test_feature_set_version_is_1`. |
| R3 | Troncature à `until`, ratios locaux uniquement | `tests/features/test_builder_properties.py::test_build_no_look_ahead` (hypothesis) ; `test_indicators.py::test_no_lookahead` (nouveaux indicateurs) ; `test_builder.py::test_rows_before_t_independent_of_until`. |
| R4 | `build` (index, masque, jointure benchmark, sortie vide, `FeatureError`) | `test_builder.py::test_index_sorted_unique_and_typed`, `::test_until_inclusive_and_non_session`, `::test_until_row_present_for_up_to_date_symbol`, `::test_stale_symbol_has_no_until_row`, `::test_no_row_before_index_251`, `::test_benchmark_not_a_row`, `::test_date_without_benchmark_bar_dropped`, `::test_missing_benchmark_raises` (`PriceHistory` factice), `::test_short_history_empty_frame[100 séances\|until antérieur]`, `::test_accepts_view_and_market_data`, `::test_gap_spanned_by_rows` (Q7). |
| R5 | Itération triée, `lexsort` stable, colonnes figées | `test_builder.py::test_deterministic` (deux appels, `DataFrame.equals`) ; `::test_symbol_order_independent` (même résultat quel que soit l'ordre d'insertion des prix). |
| R6 | `direction`, `label_name` | `tests/features/test_labels.py::test_up_down_equal_threshold` (1 / 0 / 0), `::test_h3_threshold_001`, `::test_nan_exactly_last_h_plus_1_before_until`, `::test_bounded_by_until_even_with_later_data`, `::test_uses_adjusted_open` (dividende entre `t+1` et `t+1+h`), `::test_gap_counts_rows`, `::test_benchmark_excluded`, `::test_name_dir_h`, `::test_invalid_params_raise` ; `test_builder_properties.py::test_direction_no_look_ahead` (hypothesis). |
| R7 | Labels hors de `DecisionContext` (F04) | `tests/strategies/test_base.py::test_context_exposes_no_labels_nor_full_data` (existant, F04) ; référencé dans la vérification F03. |
| R8 | Aucun module d'E/S ; calcul vectorisé | `tests/features/test_builder.py::test_no_file_written` (répertoire de travail temporaire vide après `build` et `direction`) ; `test_repo_hygiene.py::test_features_modules_do_no_io[builder\|labels\|adjusted]` ; `tests/features/test_performance.py::test_build_and_direction_under_budget` (21 × 4 300 séances, moins de 30 s). |

Le test hypothesis (R3, R4, R6) porte sur 1 à 3 symboles + benchmark, avec 260 à 600 séances communes, `t` tiré et
`k ∈ [1, 50]`. Il compare `build(md, until=d_t)` avec `build(md.truncated(d_{t+k}), until=d_t)`, puis fait de même
pour `direction`. `k` est borné par la fin des données. Paramètres : `max_examples=40`, `deadline=None`, données
construites avec `tests/market_fixtures.py::synthetic_market`.

## Dépendances ajoutées
Aucune. `pandas` et `numpy` sont déjà des dépendances runtime directes ; `pandas-stubs` et `hypothesis` sont déjà dans
`dev`. La référence « sans numpy » n'utilise que la bibliothèque standard (`fractions`,
`decimal`). Pas de `scipy` pour les récurrences : les boucles Python tiennent dans le budget de R8.

## Risques & mitigations
- **Bollinger sur série plate** : numpy ne renvoie pas un écart-type exactement nul pour des valeurs identiques (par
  exemple 20 × 0,1 → `std ≈ 1,4e-17`). L'égalité stricte `haut == bas` de R2 ne se déclenche donc pas, et `bb_pctb_20`
  prend une valeur arbitraire entre 0,25 et 0,75. Mitigation : tolérance relative `BB_FLAT_TOLERANCE` (**amendement
  A1**, validé).
- **Coût par séance en backtest (F06)** : appeler `build(ctx.data, ctx.date)` à chaque `decide` recalcule tout
  l'historique, soit environ 0,5 s × 2 500 séances. C'est incompatible avec le budget de 20 s du moteur (F04) et celui
  de 60 min de l'entraînement (F06). Les récurrences (EMA, RSI, ATR) dépendent de tout l'historique, donc on ne peut
  pas se limiter à une fenêtre de queue sans changer les valeurs. Mitigation hors F03 : la propriété « lignes `<= t`
  indépendantes de `until` » (testée) permet à F06 de calculer la matrice une fois et d'en lire la ligne `t`. Le
  choix du mécanisme (pré-calcul injecté, cache contrôlé par le harnais) revient au plan F06, avec un ADR si besoin.
- **Warm-up et walk-forward** : `walk_forward.run` (F04) passe à `fit` une vue bornée par le bas (`since =
  train_start`). Un `build` sur cette vue perd les 251 premières séances, environ 1 an sur une fenêtre de 5 ans, et
  les récurrences repartent de `train_start`. Signalé à F06, qui peut construire les features sur la vue complète
  jusqu'à `train_end`, ou demander un amendement de F04. Aucun changement côté F03.
- **Précision des références** : la fixture « sans numpy » utilise des fractions exactes, et `Decimal` à 40 chiffres
  pour `sqrt` et `ln`. La tolérance de 1e-9 (indicateurs) et de 1e-6 (matrice) couvre l'accumulation flottante des
  récurrences sur 300 séances.
- **Index `datetime.date` dans pandas** : un niveau `object` est moins rapide qu'un `datetime64`. Il est retenu parce
  que la spec l'impose (R4) et que le coût reste négligeable (environ 90 000 lignes). Le tri se fait en numpy avant la
  construction du `DataFrame`.
- **Flakiness du test de performance** : seuil de 30 s pour une mesure visée sous 3 s. Le test mesure `build` +
  `direction` seuls, sans la génération des données.
- **Hypothesis lent** : 40 exemples d'au plus 600 séances × 4 symboles, soit environ 2 s par exemple au maximum.
  `deadline=None` évite les faux échecs sur un runner chargé.

## ADR
Aucun ADR proposé. Les choix structurants (prix ajustés, label aligné sur l'exécution, features sans unité de prix)
sont tranchés et motivés dans la section Décisions de la spec. Le mécanisme de pré-calcul des features pour le
backtest (voir Risques) relèvera d'un éventuel ADR dans F06.

## Décisions (validées le 2026-12-04)
1. **Amendement A1** (R2, critère « série plate ») : bandes de Bollinger confondues si `haut − bas <= 1e-9 × milieu`
   (`BB_FLAT_TOLERANCE`) ; `bb_pctb_20 = 0.5`, `bb_width_20 = 0`. Reporté dans la spec.
2. **Amendement A2** (critère hypothesis) : `data[:t+k]` = `market_data.truncated(date de la séance t+k)`. Reporté dans
   la spec.
3. **Générateur de références versionné** : `tests/features/make_reference.py` (sans numpy, `--check`).
4. **Risques renvoyés à F06** (coût de `build` par séance, warm-up perdu dans le walk-forward) et `feature_set_version` :
   inscrits dans les questions ouvertes de la spec F06.

## Questions pour l'humain
Aucune.
