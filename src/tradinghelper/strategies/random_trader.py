"""Random trader (F05 R7, R8) : référence « hasard » de P3, seul module de `src/` à tirer au sort.

À chaque séance `t`, le générateur est recréé à partir de `(seed, t)` :
`numpy.random.default_rng([seed, t.toordinal()])`. Pour chaque candidat, dans l'ordre trié, deux
uniformes `(u, v)` sont **toujours** consommés : le candidat est tiré si `u < p_trade`, côté BUY
si `v < 0.5`, SELL sinon. Une séance ne dépend donc ni des appels précédents ni d'un trou de
données (reproductibilité du paper trading incrémental). Exception documentée à la règle
« Generator reçu en paramètre » (CLAUDE.md, spec F05 Q6).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

import numpy as np

from tradinghelper.data.market import MarketDataView

Side = Literal["BUY", "SELL"]

#: Uniformes consommés par candidat et par séance (tirage, côté).
DRAWS_PER_CANDIDATE: Final = 2


@dataclass(frozen=True)
class RandomTrader:
    """Random trader seedé ; `id` = `random_s{seed}` (vérifié par le registre, R2)."""

    id: str
    seed: int
    p_trade: float = 0.1

    def fit(self, history: MarketDataView, until: date) -> None:
        return None

    def draws(self, day: date, symbols: Iterable[str]) -> dict[str, Side]:
        """Côtés tirés à la séance `day` pour les symboles tirés, parmi `symbols` triés (R7)."""
        ordered = sorted(set(symbols))
        rng = np.random.default_rng([self.seed, day.toordinal()])
        uniforms = rng.random((len(ordered), DRAWS_PER_CANDIDATE))
        return {
            symbol: ("BUY" if v < 0.5 else "SELL")
            for symbol, (u, v) in zip(ordered, uniforms, strict=True)
            if u < self.p_trade
        }
