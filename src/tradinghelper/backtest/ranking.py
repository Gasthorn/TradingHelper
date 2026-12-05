"""Classement d'une stratégie dans la distribution des random traders (F05 R17) : module pur.

`random_percentile(v, X)` = `(#{x < v} + 0,5 * #{x == v}) / n` sur les valeurs non nulles `X`
(`n = |X|`), inégalité inversée quand une valeur plus basse est meilleure. Le résultat est dans
`[0, 1]` ; `None` si `v` est `None` ou si `X` est vide. Le sens de chaque métrique classable est
donné par `HIGHER_IS_BETTER` (spec F05, Définitions) ; `turnover`, `exposure` et `beta` n'en ont
pas. Utilisé par `th promote` (F06 R4, seuil sur `sharpe`) et par l'export (F08 R16).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Final

#: Métrique de classement par défaut (F06 R4, F08 R16).
DEFAULT_RANKING_METRIC: Final = "sharpe"

#: Sens des métriques classables : `True` si une valeur plus haute est meilleure.
HIGHER_IS_BETTER: Final[Mapping[str, bool]] = MappingProxyType(
    {
        "total_return": True,
        "cagr": True,
        "volatility": False,
        "sharpe": True,
        "sortino": True,
        "max_drawdown": True,  # <= 0 : plus proche de 0 = moins de perte
        "max_drawdown_duration": False,
        "calmar": True,
        "hit_rate": True,
        "alpha": True,
        "excess_vs_buy_hold": True,
    }
)


def random_percentile(
    value: float | None,
    distribution: Sequence[float | None],
    *,
    higher_is_better: bool = True,
) -> float | None:
    """Part de la distribution battue par `value`, les égalités comptant pour moitié (R17)."""
    known = [x for x in distribution if x is not None]
    if value is None or not known:
        return None
    if higher_is_better:
        beaten = sum(1 for x in known if x < value)
    else:
        beaten = sum(1 for x in known if x > value)
    ties = sum(1 for x in known if x == value)
    return (beaten + 0.5 * ties) / len(known)
