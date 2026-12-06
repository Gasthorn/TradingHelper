"""Données d'entraînement et d'inférence des familles ML (F06 R2, ADR 0004).

`FeatureCache` garde la matrice de `features.builder.build_arrays`, construite **une fois par
commande** sur toutes les données chargées, et la sert par date : lecture d'une séance en O(1)
(`rows_on`), d'une fenêtre par recherche dichotomique (`rows_between`). Les lignes `<= t` du
cache sont celles de `build_arrays(data, until=t)` (F03 R3) : le warm-up des récurrences est
calculé depuis le début des données, jamais depuis le début d'une fenêtre.

P1 repose sur la discipline des lecteurs, vérifiée par le harnais anti-look-ahead :
`decide(ctx)` ne lit que `rows_on(ctx.date)`, `fit(history, until)` que
`rows_between(history.since, until)`. Module pur (numpy) : aucune E/S, le cache n'est jamais
écrit sur disque (F03 R8).

`training_rows` joint le cache et les labels sur `(date, symbole)` ; `temporal_split` sépare
apprentissage et validation avec une purge de `h + 1` lignes (R3).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Literal

import numpy as np
import numpy.typing as npt

from tradinghelper.backtest.walk_forward import add_months
from tradinghelper.data.market import DateArray, FloatArray
from tradinghelper.features.builder import FEATURE_COLUMNS, FeatureArrays
from tradinghelper.features.labels import DirectionArrays
from tradinghelper.models.family import TrainingError

_EMPTY: slice = slice(0, 0)


@dataclass(frozen=True)
class FeatureCache:
    """Matrice de features triée par date puis symbole, indexée par date.

    - `until` : dernière séance des données ayant servi à le construire ; aucune ligne n'est
      postérieure ;
    - `dates` (`datetime64[D]`), `symbols`, `matrix` : tableaux de `FeatureArrays` ;
    - `day_slices` : tranche des lignes de chaque séance présente (index de début par date).
    """

    until: date
    dates: DateArray
    symbols: npt.NDArray[np.str_]
    matrix: FloatArray
    day_slices: Mapping[date, slice] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _check(self.dates, self.symbols, self.matrix, self.until)
        days, starts = np.unique(self.dates, return_index=True)
        stops = [*starts[1:].tolist(), self.dates.size][: starts.size]
        slices = {
            day.item(): slice(int(start), int(stop))
            for day, start, stop in zip(days, starts.tolist(), stops, strict=True)
        }
        object.__setattr__(self, "day_slices", MappingProxyType(slices))

    @classmethod
    def from_arrays(cls, arrays: FeatureArrays, until: date) -> FeatureCache:
        """Cache des tableaux de `build_arrays(market_data, until)`. `ValueError` si les
        tableaux sont incohérents (tailles, colonnes, ordre, ligne postérieure à `until`)."""
        return cls(until=until, dates=arrays.dates, symbols=arrays.symbols, matrix=arrays.matrix)

    def rows_on(self, day: date) -> tuple[npt.NDArray[np.str_], FloatArray]:
        """Symboles (triés) et lignes de features de la séance `day`, en O(1) ; tableaux vides
        si `day` n'a pas de ligne (warm-up, jour sans séance, après `until`). Vues en lecture
        du cache : ne pas modifier."""
        rows = self.day_slices.get(day, _EMPTY)
        return self.symbols[rows], self.matrix[rows]

    def rows_between(self, since: date | None, until: date) -> slice:
        """Tranche des lignes de dates dans `[since, until]` (bornes incluses ; depuis la
        première ligne si `since` vaut `None`). Tranche vide si la fenêtre ne contient aucune
        ligne."""
        start = 0 if since is None else _search(self.dates, since, "left")
        stop = _search(self.dates, until, "right")
        return slice(start, max(start, stop))


@dataclass(frozen=True)
class TrainingSet:
    """Lignes d'entraînement triées par date puis symbole : features `x` (une ligne par
    `(date, symbole)`), label `y` (`0.0` ou `1.0`) et date de la ligne `t+1+h` (`horizon_end`)."""

    dates: DateArray
    symbols: npt.NDArray[np.str_]
    x: FloatArray
    y: FloatArray
    horizon_end: DateArray

    def __len__(self) -> int:
        return int(self.dates.size)

    def subset(self, mask: npt.NDArray[np.bool_]) -> TrainingSet:
        """Lignes sélectionnées par `mask`, ordre conservé."""
        return TrainingSet(
            dates=self.dates[mask],
            symbols=self.symbols[mask],
            x=self.x[mask],
            y=self.y[mask],
            horizon_end=self.horizon_end[mask],
        )


def training_rows(
    cache: FeatureCache, labels: DirectionArrays, since: date | None, until: date
) -> TrainingSet:
    """Lignes du cache de dates `[since, until]` (R2) qui ont un label fini, jointes sur
    `(date, symbole)`. `labels` vient de la vue d'entraînement (`direction_arrays` borné à
    `until`) : les `h + 1` dernières séances de chaque symbole n'ont pas de label et sont
    exclues. Aucune ligne du cache postérieure à `until` n'est lue."""
    window = cache.rows_between(since, until)
    dates, symbols = cache.dates[window], cache.symbols[window]
    label_keys = _keys(labels.dates, labels.symbols)
    keys = _keys(dates, symbols)
    position = np.searchsorted(label_keys, keys)
    inside = position < label_keys.size
    found = np.zeros(keys.size, dtype=bool)
    found[inside] = label_keys[position[inside]] == keys[inside]
    y = np.full(keys.size, np.nan)
    end = np.full(keys.size, np.datetime64("NaT", "D"))
    y[found] = labels.values[position[found]]
    end[found] = labels.horizon_end[position[found]]
    keep = np.isfinite(y)
    return TrainingSet(
        dates=dates[keep],
        symbols=symbols[keep],
        x=cache.matrix[window][keep],
        y=y[keep],
        horizon_end=end[keep],
    )


def temporal_split(
    rows: TrainingSet, val_months: int, until: date, *, since: date | None = None
) -> tuple[TrainingSet, TrainingSet]:
    """Ensembles d'apprentissage et de validation (R3), ordre chronologique conservé.

    `v0 = until - val_months mois` ; validation : lignes de date `>= v0` ; apprentissage :
    lignes dont la ligne `t+1+h` est `< v0` (purge : aucun label d'apprentissage ne lit un prix
    de la validation). Les lignes `date < v0 <= horizon_end` ne sont dans aucun ensemble.
    `TrainingError` (« segment <since..until> : <motif> ») si un ensemble est vide ou n'a qu'une
    classe ; `since` ne sert qu'à nommer le segment.
    """
    v0 = np.datetime64(add_months(until, -val_months), "D")
    train = rows.subset(rows.horizon_end < v0)
    valid = rows.subset(rows.dates >= v0)
    segment = f"segment {since if since is not None else 'début'}..{until}"
    parts = (("ensemble d'apprentissage", train), ("ensemble de validation", valid))
    for name, part in parts:
        if len(part) == 0:
            raise TrainingError(f"{segment} : {name} vide (v0 = {v0})")
    for name, part in parts:
        if np.unique(part.y).size < 2:
            raise TrainingError(f"{segment} : {name} à une seule classe (v0 = {v0})")
    return train, valid


def _keys(dates: DateArray, symbols: npt.NDArray[np.str_]) -> npt.NDArray[np.str_]:
    """Clés `AAAA-MM-JJ` + symbole : même ordre que (date, symbole), la date étant de longueur
    fixe."""
    keys: npt.NDArray[np.str_] = np.char.add(
        dates.astype("datetime64[D]").astype(str), symbols.astype(str)
    )
    return keys


def _search(dates: DateArray, day: date, side: Literal["left", "right"]) -> int:
    return int(np.searchsorted(dates, np.datetime64(day, "D"), side=side))


def _check(
    dates: DateArray, symbols: npt.NDArray[np.str_], matrix: FloatArray, until: date
) -> None:
    problems: list[str] = []
    if dates.dtype != np.dtype("datetime64[D]"):
        problems.append(f"dates de type {dates.dtype} (attendu datetime64[D])")
    if matrix.ndim != 2 or matrix.shape[1] != len(FEATURE_COLUMNS):
        problems.append(f"matrice de forme {matrix.shape} (attendu (n, {len(FEATURE_COLUMNS)}))")
    if not dates.shape[0] == symbols.shape[0] == matrix.shape[0]:
        problems.append(
            f"tailles incohérentes : {dates.shape[0]} dates, {symbols.shape[0]} symboles, "
            f"{matrix.shape[0]} lignes"
        )
    elif dates.size > 1:
        same_day = dates[1:] == dates[:-1]
        if (dates[1:] < dates[:-1]).any() or (same_day & (symbols[1:] <= symbols[:-1])).any():
            problems.append("lignes non triées par date puis symbole (ou doublon)")
    if dates.size and dates[-1] > np.datetime64(until, "D"):
        problems.append(f"ligne du {dates[-1]} postérieure à until {until}")
    if problems:
        raise ValueError("FeatureCache invalide : " + " ; ".join(problems))
