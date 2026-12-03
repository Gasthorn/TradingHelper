"""Données de marché en mémoire (F04 R1) : module pur, numpy uniquement.

`MarketData` est immuable : un tableau numpy **en lecture seule** par colonne et par symbole,
construit une fois à partir des barres du contrat §2 (chargées et validées par
`storage.load_market_data`, R2). Les stratégies et F03 n'y accèdent qu'au travers du protocole
`PriceHistory`, que la vue tronquée (`MarketDataView`, P1) implémente aussi.

Conventions :
- `dates(symbol)` : `datetime64[D]`, strictement croissantes ;
- `column(symbol, name)` : `float64` (le volume aussi, converti) ;
- un symbole inconnu lève `KeyError`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Final, Literal, Protocol, get_args

import numpy as np
import numpy.typing as npt

from tradinghelper.schemas import Bar, ValidateViolation

Column = Literal["open", "high", "low", "close", "adj_close", "volume"]
COLUMNS: Final[tuple[Column, ...]] = get_args(Column)

type DateArray = npt.NDArray[np.datetime64]
type FloatArray = npt.NDArray[np.float64]


class LookAheadError(Exception):
    """Lecture d'une donnée postérieure à la date de décision (P1, F04 R4)."""


class MarketDataError(Exception):
    """Données de marché inutilisables : fichiers en violation des règles bloquantes de F02,
    ou benchmark absent (F04 R2). `problems` liste chaque fichier et règle."""

    def __init__(self, problems: Sequence[ValidateViolation]) -> None:
        self.problems = tuple(problems)
        lines = [
            f"{p.symbol} {p.date.isoformat() if p.date else '-'} {p.rule}: {p.detail}"
            for p in self.problems
        ]
        super().__init__("données de marché inutilisables :\n" + "\n".join(lines))


class PriceHistory(Protocol):
    """Accès en lecture aux prix, commun à `MarketData` et à ses vues tronquées."""

    @property
    def benchmark(self) -> str: ...
    @property
    def universe(self) -> tuple[str, ...]: ...
    @property
    def symbols(self) -> tuple[str, ...]: ...
    @property
    def last_date(self) -> date | None: ...
    def dates(self, symbol: str) -> DateArray: ...
    def column(self, symbol: str, name: Column) -> FloatArray: ...
    def bar(self, symbol: str, day: date) -> Bar | None: ...
    def bar_at(self, symbol: str, index: int) -> Bar: ...


def _read_only[A: np.ndarray](array: A) -> A:
    array.flags.writeable = False
    return array


@dataclass(frozen=True)
class _Series:
    """Barres d'un symbole, en colonnes numpy en lecture seule."""

    dates: DateArray
    columns: Mapping[Column, FloatArray]

    @classmethod
    def from_bars(cls, symbol: str, bars: Sequence[Bar]) -> _Series:
        dates = np.array([bar[0] for bar in bars], dtype="datetime64[D]")
        if dates.size > 1 and bool(np.any(dates[1:] <= dates[:-1])):
            raise ValueError(f"{symbol} : dates non strictement croissantes")
        values = np.array([bar[1:] for bar in bars], dtype=np.float64).reshape(len(bars), 6)
        columns = {name: _read_only(values[:, i].copy()) for i, name in enumerate(COLUMNS)}
        return cls(dates=_read_only(dates), columns=MappingProxyType(columns))

    def bar_at(self, index: int) -> Bar:
        day = self.dates[index].astype(object)
        o, h, lo, c, adj, volume = (float(self.columns[name][index]) for name in COLUMNS)
        return (day, o, h, lo, c, adj, int(volume))

    def index_of(self, day: date) -> int | None:
        position = int(np.searchsorted(self.dates, np.datetime64(day, "D")))
        if position < self.dates.size and self.dates[position] == np.datetime64(day, "D"):
            return position
        return None


@dataclass(frozen=True)
class MarketData:
    """Prix de l'univers, du benchmark et des symboles supplémentaires (positions détenues hors
    univers, F07). Implémente `PriceHistory`.

    - `universe` : symboles de l'univers **chargés**, triés, benchmark exclu ;
    - `symbols` : tous les symboles chargés, triés ;
    - `missing` : symboles demandés sans fichier (F04 R2) ;
    - `tradable` : univers configuré (chargé ou non) et benchmark (définitions de F04).
    """

    benchmark: str
    universe: tuple[str, ...]
    symbols: tuple[str, ...]
    missing: tuple[str, ...]
    tradable: frozenset[str]
    _series: Mapping[str, _Series]

    @classmethod
    def from_prices(
        cls,
        prices: Mapping[str, Sequence[Bar]],
        *,
        benchmark: str,
        universe: Sequence[str],
        missing: Sequence[str] = (),
    ) -> MarketData:
        """Construit les colonnes (copiées) à partir de barres conformes au contrat §2.

        `universe` : univers configuré ; chacun de ses symboles doit figurer dans `prices` ou
        dans `missing`. Le benchmark doit figurer dans `prices`.
        """
        if benchmark not in prices:
            raise ValueError(f"benchmark {benchmark!r} absent des prix")
        absent = sorted(set(universe) - set(prices) - set(missing))
        if absent:
            raise ValueError(f"symboles de l'univers ni chargés ni manquants : {', '.join(absent)}")
        series = {
            symbol: _Series.from_bars(symbol, bars) for symbol, bars in sorted(prices.items())
        }
        return cls(
            benchmark=benchmark,
            universe=tuple(sorted(s for s in set(universe) if s in prices and s != benchmark)),
            symbols=tuple(series),
            missing=tuple(sorted(set(missing))),
            tradable=frozenset({*universe, benchmark}),
            _series=MappingProxyType(series),
        )

    def _get(self, symbol: str) -> _Series:
        try:
            return self._series[symbol]
        except KeyError:
            raise KeyError(f"symbole {symbol!r} absent des données de marché") from None

    @property
    def last_date(self) -> date | None:
        """Plus grande date présente, tous symboles confondus (`None` sans aucune barre)."""
        ends = [s.dates[-1] for s in self._series.values() if s.dates.size]
        return max(ends).astype(object) if ends else None

    def dates(self, symbol: str) -> DateArray:
        return self._get(symbol).dates

    def column(self, symbol: str, name: Column) -> FloatArray:
        return self._get(symbol).columns[name]

    def bar(self, symbol: str, day: date) -> Bar | None:
        """Barre du symbole à `day`, `None` s'il n'en a pas ce jour-là."""
        series = self._get(symbol)
        index = series.index_of(day)
        return None if index is None else series.bar_at(index)

    def bar_at(self, symbol: str, index: int) -> Bar:
        """Barre n° `index` du symbole (index négatifs comptés depuis la fin) ; `IndexError`."""
        return self._get(symbol).bar_at(index)
