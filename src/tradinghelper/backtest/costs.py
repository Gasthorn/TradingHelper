"""Coûts d'exécution (F04 R9) : fonctions pures, sans E/S.

- Prix d'exécution : ouverture ± slippage, arrondi à 4 décimales (+ à l'achat, - à la vente).
- Frais d'un ordre : commission fixe + proportionnelle au notionnel, arrondis au centime.
- Cash : arrondi au centime à chaque mutation (définitions de F04), d'où `cash_after_buy` /
  `cash_after_sell`, utilisés à l'identique par le moteur et par `fit_buys_to_cash`.
- Achats trop chers pour le cash disponible : réduction au prorata (arrondi par défaut), puis
  -1 par ordre alphabétique de symbole jusqu'à `cash >= 0` ; un ordre ramené à 0 disparaît.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Final

from tradinghelper.config import BacktestConfig
from tradinghelper.schemas import Side

PRICE_DECIMALS: Final = 4
CASH_DECIMALS: Final = 2
BPS: Final = 10_000


def execution_price(open_: float, side: Side, slippage_bps: float) -> float:
    """Prix d'exécution à l'ouverture : `open * (1 ± s)`, `s = slippage_bps / 10 000`."""
    s = slippage_bps / BPS
    factor = 1 + s if side == "BUY" else 1 - s
    return round(open_ * factor, PRICE_DECIMALS)


def fees(qty: int, price: float, config: BacktestConfig) -> float:
    """Frais d'un ordre exécuté : `round(commission_fixed + commission_pct * qty * prix, 2)`."""
    return round(config.commission_fixed + config.commission_pct * qty * price, CASH_DECIMALS)


def cash_after_buy(cash: float, qty: int, price: float, config: BacktestConfig) -> float:
    """Cash après un achat (notionnel et frais débités), arrondi au centime."""
    return round(cash - qty * price - fees(qty, price, config), CASH_DECIMALS)


def cash_after_sell(cash: float, qty: int, price: float, config: BacktestConfig) -> float:
    """Cash après une vente (notionnel crédité, frais débités), arrondi au centime."""
    return round(cash + qty * price - fees(qty, price, config), CASH_DECIMALS)


def _remaining(
    quantities: Mapping[str, int], prices: Mapping[str, float], cash: float, config: BacktestConfig
) -> float:
    """Cash restant après les achats exécutés dans l'ordre alphabétique (comme le moteur)."""
    for symbol in sorted(quantities):
        if quantities[symbol] > 0:
            cash = cash_after_buy(cash, quantities[symbol], prices[symbol], config)
    return cash


def _prorata(
    quantities: Mapping[str, int], prices: Mapping[str, float], cash: float, config: BacktestConfig
) -> dict[str, int]:
    """Quantités multipliées par `alpha` (arrondi par défaut), `alpha` tel que le coût variable
    tienne dans le cash moins les commissions fixes des ordres demandés."""
    variable = sum(q * prices[s] * (1 + config.commission_pct) for s, q in quantities.items())
    budget = cash - config.commission_fixed * len(quantities)
    alpha = min(1.0, max(0.0, budget / variable)) if variable > 0 else 0.0
    return {s: min(q, math.floor(q * alpha)) for s, q in quantities.items()}


def _trim_alphabetically(
    quantities: Mapping[str, int], prices: Mapping[str, float], cash: float, config: BacktestConfig
) -> dict[str, int]:
    """Retire une unité par ordre alphabétique de symbole, en boucle, jusqu'à `cash >= 0`."""
    trimmed = {s: q for s, q in quantities.items() if q > 0}
    while trimmed and _remaining(trimmed, prices, cash, config) < 0:
        for symbol in sorted(trimmed):
            trimmed[symbol] -= 1
            if trimmed[symbol] == 0:
                del trimmed[symbol]
            if _remaining(trimmed, prices, cash, config) >= 0:
                break
    return trimmed


def fit_buys_to_cash(
    buys: Sequence[tuple[str, int, float]], cash: float, config: BacktestConfig
) -> list[tuple[str, int]]:
    """Ajuste les achats `(symbole, quantité, prix d'exécution)` au cash disponible (R9).

    Inchangés s'ils tiennent ; sinon prorata puis réduction alphabétique. Renvoie les achats à
    exécuter, triés par symbole, quantités `> 0` et `<=` à la demande ; le cash restant après
    exécution séquentielle (`cash_after_buy`, ordre alphabétique) est `>= 0`.
    """
    prices = {symbol: price for symbol, _, price in buys}
    quantities = {symbol: qty for symbol, qty, _ in buys if qty > 0}
    if _remaining(quantities, prices, cash, config) < 0:
        quantities = _prorata(quantities, prices, cash, config)
    trimmed = _trim_alphabetically(quantities, prices, cash, config)
    return sorted(trimmed.items())
