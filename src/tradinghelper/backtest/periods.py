"""Arithmétique des mois calendaires (F04 R20, F06 R3).

Module feuille (bibliothèque standard seulement) : `walk_forward` le réexporte, et
`models.dataset` l'importe sans passer par le moteur (pas d'import circulaire
`walk_forward` → `engine` → `strategies` → `models` → `walk_forward`).
"""

from __future__ import annotations

import calendar as gregorian
from datetime import date


def add_months(day: date, months: int) -> date:
    """`day` décalé de `months` mois calendaires ; jour ramené à la fin du mois si besoin
    (31/01 + 1 mois = 28 ou 29/02)."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    last_day = gregorian.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last_day))


def add_years(day: date, years: int) -> date:
    """`day` décalé de `years` années (29/02 ramené au 28/02 hors année bissextile)."""
    return add_months(day, 12 * years)
