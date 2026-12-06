"""Matrice de features (F03 R2 à R5).

Calcul en numpy, symbole par symbole, sur les barres en prix ajustés (`features.adjusted`).
Toutes les colonnes sont sans unité de prix (ratios, rendements, oscillateurs) et ne lisent que
les barres `<= t` (P1, R3) : aucune normalisation calculée hors de la fenêtre passée.
`build_arrays` (F06 R2) est en numpy seul ; pandas ne sert qu'à l'enveloppe `build` (décision
Q5). Rien n'est écrit sur disque (R8). La matrice ne contient aucun label : ceux-ci viennent de
`features.labels`, réservés à l'entraînement (R7).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Final

import numpy as np
import numpy.typing as npt
import pandas as pd

from tradinghelper.data.market import DateArray, FloatArray, PriceHistory
from tradinghelper.features.adjusted import AdjustedBars, adjusted_bars
from tradinghelper.features.indicators import (
    atr_wilder,
    bollinger,
    ema,
    macd,
    rolling_max,
    rolling_std,
    rsi_wilder,
    sma,
)

#: Version du jeu de features (décision Q6) : incrémentée à tout changement de la liste
#: `FEATURE_COLUMNS` ou d'une définition. F06 l'enregistre dans `model_card.json`.
FEATURE_SET_VERSION: Final = 1

#: Colonnes du benchmark (R2, décision Q8), jointes par date aux lignes des symboles.
BENCHMARK_COLUMNS: Final[tuple[str, ...]] = ("spy_ret_1", "spy_ret_5", "spy_ret_20", "spy_vol_20")

#: Les 28 colonnes de la matrice, dans l'ordre de R2 : 24 propres au symbole, puis le benchmark.
FEATURE_COLUMNS: Final[tuple[str, ...]] = (
    "ret_1", "ret_5", "ret_20", "logret_1", "logret_5", "logret_20",
    "close_sma_10", "close_sma_20", "close_sma_50", "close_sma_200",
    "close_ema_10", "close_ema_20", "close_ema_50", "close_ema_200",
    "rsi_14", "macd", "macd_signal", "macd_hist", "bb_pctb_20", "bb_width_20",
    "atr_14", "vol_20", "volume_rel_20", "drawdown_252",
    *BENCHMARK_COLUMNS,
)  # fmt: skip


class FeatureError(ValueError):
    """Données insuffisantes pour construire la matrice : benchmark absent (R4)."""


#: Horizons des rendements (`ret_n`, `logret_n`) et fenêtres des ratios SMA / EMA (R2).
RETURN_HORIZONS = (1, 5, 20)
AVERAGE_WINDOWS = (10, 20, 50, 200)

#: Amendement A1 : bandes de Bollinger « confondues » si `haut - bas <= 1e-9 * milieu`.
#: L'écart-type numpy d'une fenêtre constante n'est pas exactement nul (20 * 0,1 → 1,4e-17).
BB_FLAT_TOLERANCE: Final = 1e-9

#: Annualisation de la volatilité réalisée (`vol_20`).
SESSIONS_PER_YEAR: Final = 252


def _lag_ratio(x: FloatArray, n: int) -> FloatArray:
    """`x_t / x_{t-n}`, `NaN` pour `t < n`."""
    out: FloatArray = np.full(x.shape, np.nan)
    if x.size > n:
        out[n:] = x[n:] / x[:-n]
    return out


def symbol_features(bars: AdjustedBars) -> dict[str, FloatArray]:
    """Colonnes propres au symbole, dans l'ordre de R2 (`c` = clôture ajustée) :

    - `ret_n = c_t / c_{t-n} - 1` et `logret_n = ln(c_t / c_{t-n})`, `n` ∈ {1, 5, 20} ;
    - `close_sma_n = c_t / sma(c, n)_t - 1` et `close_ema_n = c_t / ema(c, n)_t - 1`,
      `n` ∈ {10, 20, 50, 200} ;
    - `rsi_14 = rsi_wilder(c, 14)` ;
    - `macd`, `macd_signal`, `macd_hist` : sorties de `macd(c, 12, 26, 9)` divisées par `c_t` ;
    - `bb_pctb_20 = (c_t - bas) / (haut - bas)` et `bb_width_20 = (haut - bas) / milieu` de
      `bollinger(c, 20, 2)` ; `0.5` et `0` si les bandes sont confondues (`BB_FLAT_TOLERANCE`) ;
    - `atr_14 = atr_wilder(a_high, a_low, c, 14)_t / c_t` ;
    - `vol_20` : écart-type (`ddof=1`) de `logret_1` sur `t-19..t`, * `√252` ;
    - `volume_rel_20 = volume_t / moyenne(volume_{t-19..t})`, `NaN` si la moyenne est nulle ;
    - `drawdown_252 = c_t / max(c_{t-251..t}) - 1`.

    Chaque tableau a la longueur des barres ; `NaN` pendant le warm-up.
    """
    c = bars.close
    features: dict[str, FloatArray] = {}
    ratios = {n: _lag_ratio(c, n) for n in RETURN_HORIZONS}
    for n in RETURN_HORIZONS:
        features[f"ret_{n}"] = ratios[n] - 1.0
    for n in RETURN_HORIZONS:
        features[f"logret_{n}"] = np.log(ratios[n])
    for n in AVERAGE_WINDOWS:
        features[f"close_sma_{n}"] = c / sma(c, n) - 1.0
    for n in AVERAGE_WINDOWS:
        features[f"close_ema_{n}"] = c / ema(c, n) - 1.0
    features["rsi_14"] = rsi_wilder(c, 14)
    for name, series in zip(("macd", "macd_signal", "macd_hist"), macd(c, 12, 26, 9), strict=True):
        features[name] = series / c
    features.update(_bollinger_features(c))
    features["atr_14"] = atr_wilder(bars.high, bars.low, c, 14) / c
    features["vol_20"] = _realized_volatility(features["logret_1"])
    features["volume_rel_20"] = _relative_volume(bars.volume, 20)
    features["drawdown_252"] = c / rolling_max(c, 252) - 1.0
    return features


def benchmark_features(bars: AdjustedBars) -> dict[str, FloatArray]:
    """Colonnes `spy_*` calculées sur les barres du benchmark, mêmes définitions que `ret_1`,
    `ret_5`, `ret_20` et `vol_20` (R2) ; `NaN` pendant le warm-up."""
    c = bars.close
    features = {f"spy_ret_{n}": _lag_ratio(c, n) - 1.0 for n in RETURN_HORIZONS}
    features["spy_vol_20"] = _realized_volatility(np.log(_lag_ratio(c, 1)))
    return features


def _realized_volatility(logret_1: FloatArray) -> FloatArray:
    """Écart-type (`ddof=1`) de `logret_1` sur 20 séances, annualisé par `√252`."""
    return rolling_std(logret_1, 20, ddof=1) * math.sqrt(SESSIONS_PER_YEAR)


def _bollinger_features(c: FloatArray) -> dict[str, FloatArray]:
    middle, upper, lower = bollinger(c, 20, 2.0)
    width = upper - lower
    flat = width <= BB_FLAT_TOLERANCE * middle  # faux pendant le warm-up (NaN)
    with np.errstate(divide="ignore", invalid="ignore"):
        pctb = np.where(flat, 0.5, (c - lower) / width)
        relative_width = np.where(flat, 0.0, width / middle)
    return {"bb_pctb_20": pctb, "bb_width_20": relative_width}


def _relative_volume(volume: FloatArray, n: int) -> FloatArray:
    mean = sma(volume, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        relative: FloatArray = np.where(mean > 0, volume / mean, np.nan)
    return relative


@dataclass(frozen=True)
class FeatureArrays:
    """Matrice de features en tableaux numpy (F06 R2, ADR 0004), triée par date puis symbole.

    - `dates` : `datetime64[D]` ;
    - `symbols` : chaînes numpy (`<U…`) ;
    - `matrix` : `(n, len(FEATURE_COLUMNS))` en `float64`, lignes toutes finies.
    """

    dates: DateArray
    symbols: npt.NDArray[np.str_]
    matrix: FloatArray


def build_arrays(market_data: PriceHistory, until: date) -> FeatureArrays:
    """Matrice de features de l'univers à `until` inclus (R4), sans pandas (F06 R2).

    - Une ligne par barre de chaque symbole de `market_data.universe` (benchmark exclu), de
      date `<= until` ; les colonnes `spy_*` sont jointes par date depuis les barres du
      benchmark.
    - Une ligne est conservée si et seulement si ses 28 features sont finies : warm-up, date
      sans barre du benchmark et valeurs indéfinies sont supprimés, jamais comblés.
    - Lignes triées par date puis symbole ; aucune ligne si l'historique est trop court ou si
      `until` précède les données ; un symbole en retard n'a pas de ligne à `until`.

    `market_data` est un `MarketData` ou une `MarketDataView` (P1 : une vue borne les données).
    `FeatureError` si le benchmark n'a pas de données.
    """
    if market_data.benchmark not in market_data.symbols:
        raise FeatureError(f"benchmark {market_data.benchmark!r} absent des données de marché")
    benchmark = adjusted_bars(market_data, market_data.benchmark, until)
    spy = benchmark_features(benchmark)
    spy_matrix = np.column_stack([spy[name] for name in BENCHMARK_COLUMNS])
    symbol_columns = FEATURE_COLUMNS[: -len(BENCHMARK_COLUMNS)]

    dates: list[DateArray] = [np.array([], dtype="datetime64[D]")]
    symbols: list[npt.NDArray[np.str_]] = [np.array([], dtype=np.str_)]
    blocks: list[FloatArray] = [np.empty((0, len(FEATURE_COLUMNS)))]
    for symbol in sorted(market_data.universe):
        bars = adjusted_bars(market_data, symbol, until)
        own = symbol_features(bars)
        values = np.column_stack(
            [own[name] for name in symbol_columns] + [_join_by_date(bars, benchmark, spy_matrix)]
        )
        keep = np.isfinite(values).all(axis=1)
        dates.append(bars.dates[keep])
        symbols.append(np.full(int(keep.sum()), symbol))
        blocks.append(values[keep])

    all_dates = np.concatenate(dates).astype("datetime64[D]")
    all_symbols = np.concatenate(symbols)
    order = np.lexsort((all_symbols, all_dates))  # date puis symbole, stable
    return FeatureArrays(
        dates=all_dates[order],
        symbols=all_symbols[order],
        matrix=np.vstack(blocks)[order].astype(np.float64, copy=False),
    )


def build(market_data: PriceHistory, until: date) -> pd.DataFrame:
    """Matrice de `build_arrays` en `DataFrame` (R4).

    Index `MultiIndex` (`date` : `datetime.date`, `symbol` : `str`) trié par date puis symbole ;
    colonnes `FEATURE_COLUMNS` en `float64` ; `DataFrame` vide, mêmes colonnes et dtypes, si
    aucune ligne n'est conservée. `FeatureError` si le benchmark n'a pas de données.
    """
    arrays = build_arrays(market_data, until)
    index = pd.MultiIndex.from_arrays(
        [arrays.dates.astype(object), arrays.symbols.astype(object)], names=["date", "symbol"]
    )
    return pd.DataFrame(arrays.matrix, index=index, columns=list(FEATURE_COLUMNS), dtype=np.float64)


def _join_by_date(bars: AdjustedBars, benchmark: AdjustedBars, spy: FloatArray) -> FloatArray:
    """Lignes de `spy` (une par barre du benchmark) reportées sur les dates de `bars` ; `NaN`
    pour une date sans barre du benchmark."""
    joined: FloatArray = np.full((bars.dates.size, spy.shape[1]), np.nan)
    if benchmark.dates.size == 0:
        return joined
    position = np.searchsorted(benchmark.dates, bars.dates)
    inside = position < benchmark.dates.size
    found = np.zeros(bars.dates.size, dtype=bool)
    found[inside] = benchmark.dates[position[inside]] == bars.dates[inside]
    joined[found] = spy[position[found]]
    return joined
