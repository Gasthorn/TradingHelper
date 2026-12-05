"""Générateur des fixtures de référence de F03 (plan F03, décision 3), **sans numpy ni pandas**.

Deux fixtures :
- `indicators_reference.json` : indicateurs de R1 sur 60 barres figées ;
- `matrix_reference.json` : chaque colonne de R2 sur un symbole de 300 séances (dividende,
  volume nul) et un benchmark, en prix ajustés (`* adj_close / close`).

Les valeurs attendues sont calculées en fractions exactes
(`fractions.Fraction`) ; les racines carrées et
logarithmes passent par `decimal` à 40 chiffres. Chaque valeur
est arrondie à 12 décimales ; `null` pendant le warm-up. Ces références sont indépendantes de
l'implémentation testée (`tradinghelper.features.indicators`, en numpy).

Régénération : `uv run python tests/features/make_reference.py` (`--check` : code 1 si une
fixture est absente ou périmée ; `--out DIR` : autre dossier que `tests/fixtures/features/`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "features"
DIGITS = 12
PRECISION = 40

#: 60 barres figées `(open, high, low, close)`, cohérentes (`low <= min(o, c)`,
#: `high >= max(o, c)`). Index 20 : gap haussier (`low > close` précédent) ; index 40 : gap baissier
#: (`high < close` précédent) — le vrai range y dépend de la clôture précédente.
BARS: tuple[tuple[str, str, str, str], ...] = (
    ("101.2321", "101.4860", "97.8891", "98.2237"),
    ("97.9573", "99.1445", "97.6170", "97.7531"),
    ("97.2470", "101.3909", "97.0412", "101.2537"),
    ("101.0830", "101.7229", "100.0908", "100.3260"),
    ("100.6165", "101.1947", "100.2588", "100.3791"),
    ("100.3937", "102.6592", "100.0894", "102.3245"),
    ("102.2123", "104.1240", "102.0470", "102.9289"),
    ("102.7786", "104.6278", "102.5987", "104.0743"),
    ("104.6269", "105.4686", "104.2062", "105.4107"),
    ("103.6371", "105.5719", "102.5995", "104.9675"),
    ("105.1418", "106.3655", "104.4627", "106.0824"),
    ("106.0990", "106.9938", "105.6092", "106.0849"),
    ("106.2083", "107.8212", "105.6183", "107.6884"),
    ("108.0664", "109.0193", "107.5589", "108.8789"),
    ("109.0287", "109.4802", "105.5550", "105.8671"),
    ("104.8312", "105.5680", "104.3549", "104.9609"),
    ("103.6876", "104.1291", "101.8954", "102.6073"),
    ("101.2873", "101.4866", "100.3659", "100.7341"),
    ("101.7001", "101.9164", "99.6758", "100.3068"),
    ("101.1565", "101.4068", "100.1137", "101.1808"),
    ("105.2280", "106.7163", "104.5096", "106.2360"),
    ("106.4588", "106.9700", "105.1907", "105.6982"),
    ("106.5707", "106.9520", "104.5698", "104.7717"),
    ("104.9130", "106.4848", "103.8240", "105.6927"),
    ("105.6899", "107.7813", "105.5531", "107.2939"),
    ("107.0899", "107.6781", "106.5648", "107.5212"),
    ("107.0099", "107.3073", "106.6610", "107.2360"),
    ("107.3806", "111.7687", "106.4163", "110.7727"),
    ("109.4254", "109.8250", "108.6855", "109.0340"),
    ("107.5532", "109.8330", "106.7129", "109.1343"),
    ("108.4954", "108.5236", "107.0976", "107.5111"),
    ("108.8403", "109.3415", "108.5357", "108.6370"),
    ("109.7902", "111.7378", "109.0803", "110.8278"),
    ("110.7000", "111.6996", "109.2463", "109.6791"),
    ("109.4785", "109.7968", "108.4816", "108.9401"),
    ("108.3335", "110.6266", "108.1735", "109.0155"),
    ("108.6525", "109.5228", "106.8522", "107.1898"),
    ("107.7384", "108.0193", "107.6635", "107.8041"),
    ("107.8938", "108.1904", "105.9179", "105.9888"),
    ("105.4919", "106.0104", "104.7330", "104.9430"),
    ("99.6958", "99.7879", "98.7756", "99.2602"),
    ("99.6449", "103.0197", "99.1327", "101.7436"),
    ("101.4496", "102.1755", "100.7902", "101.6645"),
    ("102.3005", "103.5327", "102.1268", "102.5423"),
    ("102.4556", "103.8372", "101.1272", "103.4948"),
    ("104.1296", "106.9544", "103.8903", "106.9374"),
    ("107.0446", "108.4272", "106.8008", "108.0464"),
    ("108.0355", "110.6438", "107.3574", "110.2056"),
    ("109.7807", "110.2485", "107.8014", "108.5767"),
    ("108.6721", "110.1888", "108.2650", "110.0803"),
    ("111.1636", "111.7108", "110.9802", "111.5802"),
    ("110.5087", "112.7524", "110.0759", "111.5766"),
    ("111.5670", "113.1884", "111.0160", "113.1424"),
    ("113.3856", "113.5087", "112.6539", "112.6822"),
    ("112.5913", "113.1536", "112.2651", "112.3926"),
    ("110.9598", "111.7574", "110.0611", "110.8059"),
    ("111.6534", "111.7505", "109.0415", "109.1243"),
    ("108.4411", "109.4922", "107.2910", "109.1897"),
    ("109.0151", "109.0847", "108.0715", "108.8758"),
    ("109.2787", "111.0609", "108.8467", "110.3026"),
)

METHOD = (
    "Calcul indépendant de numpy (tests/features/make_reference.py) : fractions exactes pour "
    "EMA (alpha = 2/(n+1), amorce = moyenne simple), MACD(12, 26, 9) (signal = EMA de la ligne "
    "sur ses valeurs définies), ATR de Wilder (TR à partir de t = 1, amorce = moyenne de "
    "TR_1..TR_n), maximum glissant et variance (ddof 0 et 1) ; racine carrée Decimal à 40 "
    "chiffres ; arrondi à 12 décimales, null pendant le warm-up."
)

type Series = list[Fraction | None]


def _column(index: int) -> list[Fraction]:
    return [Fraction(bar[index]) for bar in BARS]


def ema(x: Sequence[Fraction | None], n: int) -> Series:
    """EMA(n) sur les valeurs définies de `x` (les `None` de tête sont sautés)."""
    out: Series = [None] * len(x)
    start = next(i for i, v in enumerate(x) if v is not None)
    values = [v for v in x[start:] if v is not None]
    if len(values) != len(x) - start:
        raise ValueError("valeur manquante après le début de la série")
    alpha = Fraction(2, n + 1)
    if len(values) < n:
        return out
    current = sum(values[:n], Fraction(0)) / n
    out[start + n - 1] = current
    for i in range(n, len(values)):
        current = alpha * values[i] + (1 - alpha) * current
        out[start + i] = current
    return out


def macd(x: Sequence[Fraction], fast: int, slow: int, signal: int) -> tuple[Series, Series, Series]:
    fast_ema, slow_ema = ema(x, fast), ema(x, slow)
    line: Series = [
        f - s if f is not None and s is not None else None
        for f, s in zip(fast_ema, slow_ema, strict=True)
    ]
    sig = ema(line, signal)
    hist: Series = [
        v - s if v is not None and s is not None else None for v, s in zip(line, sig, strict=True)
    ]
    return line, sig, hist


def atr_wilder(
    high: Sequence[Fraction], low: Sequence[Fraction], close: Sequence[Fraction], n: int
) -> Series:
    out: Series = [None] * len(close)
    tr = [
        max(high[t] - low[t], abs(high[t] - close[t - 1]), abs(low[t] - close[t - 1]))
        for t in range(1, len(close))
    ]  # tr[i] = TR_{i+1}
    if len(tr) < n:
        return out
    current = sum(tr[:n], Fraction(0)) / n
    out[n] = current
    for t in range(n + 1, len(close)):
        current = (current * (n - 1) + tr[t - 1]) / n
        out[t] = current
    return out


def rolling_max(x: Sequence[Fraction], n: int) -> Series:
    return [None if t < n - 1 else max(x[t - n + 1 : t + 1]) for t in range(len(x))]


def rolling_variance(x: Sequence[Fraction], n: int, ddof: int) -> Series:
    out: Series = [None] * len(x)
    for t in range(n - 1, len(x)):
        window = x[t - n + 1 : t + 1]
        mean = sum(window, Fraction(0)) / n
        out[t] = sum(((v - mean) ** 2 for v in window), Fraction(0)) / (n - ddof)
    return out


def _decimal(value: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return Decimal(value.numerator) / Decimal(value.denominator)


def _sqrt(value: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return _decimal(value).sqrt()


def _rounded(values: Sequence[Decimal | None]) -> list[float | None]:
    quantum = Decimal(1).scaleb(-DIGITS)
    return [
        None if v is None else float(v.quantize(quantum, rounding=ROUND_HALF_EVEN)) for v in values
    ]


def _exact(values: Series) -> list[float | None]:
    return _rounded([None if v is None else _decimal(v) for v in values])


def _sqrt_of(values: Series) -> list[float | None]:
    return _rounded([None if v is None else _sqrt(v) for v in values])


def indicators_reference() -> dict[str, object]:
    open_, high, low, close = (_column(i) for i in range(4))
    line, signal, hist = macd(close, 12, 26, 9)
    return {
        "method": METHOD,
        "open": [float(v) for v in open_],
        "high": [float(v) for v in high],
        "low": [float(v) for v in low],
        "close": [float(v) for v in close],
        "ema10": _exact(ema(close, 10)),
        "ema12": _exact(ema(close, 12)),
        "ema26": _exact(ema(close, 26)),
        "macd_line": _exact(line),
        "macd_signal": _exact(signal),
        "macd_hist": _exact(hist),
        "atr14": _exact(atr_wilder(high, low, close, 14)),
        "rolling_max5": _exact(rolling_max(close, 5)),
        "rolling_std5_ddof0": _sqrt_of(rolling_variance(close, 5, 0)),
        "rolling_std5_ddof1": _sqrt_of(rolling_variance(close, 5, 1)),
    }


# --- Matrice de features (R2) -----------------------------------------------------------------

MATRIX_SESSIONS = 300
DIVIDEND_INDEX = 150  # adj_close = close * 0,985 (arrondi à 4 décimales) avant cette séance
ZERO_VOLUME_INDEX = 200
#: En plus du premier index défini et du suivant : séance du dividende, du volume nul, 260, 299
#: (seuls les index >= premier index défini sont retenus).
SAMPLE_INDICES = (DIVIDEND_INDEX, ZERO_VOLUME_INDEX, 260, 299)

MATRIX_METHOD = (
    "Calcul indépendant de numpy (tests/features/make_reference.py) : barres pseudo-aléatoires "
    "(générateur congruentiel entier, prix à 4 décimales) ; prix ajustés en fractions exactes "
    "(open, high, low * adj_close / close ; clôture = adj_close) ; chaque colonne de R2 en "
    "fractions exactes, logarithmes et racines Decimal à 40 chiffres ; valeurs aux index "
    "[premier défini, +1, 150 (dividende), 200 (volume nul), 260, 299], arrondies à 12 "
    "décimales."
)


class _Lcg:
    """Générateur congruentiel linéaire entier (constantes de Numerical Recipes)."""

    def __init__(self, seed: int) -> None:
        self.state = seed

    def below(self, bound: int) -> int:
        self.state = (1664525 * self.state + 1013904223) % 2**32
        return self.state * bound // 2**32


def _raw_bars(seed: int, *, dividend: bool, zero_volume: bool) -> dict[str, list[float | int]]:
    """Barres brutes en dix-millièmes de dollar : `low <= min(o, c)`, `high >= max(o, c)`."""
    rng = _Lcg(seed)
    close = 1_000_000  # 100,0000 $
    raw: dict[str, list[float | int]] = {
        name: [] for name in ("open", "high", "low", "close", "adj_close", "volume")
    }
    for t in range(MATRIX_SESSIONS):
        open_ = max(close + rng.below(10_001) - 5_000, 10_000)
        close = max(open_ + rng.below(30_001) - 15_000, 10_000)
        high = max(open_, close) + rng.below(8_000)
        low = min(open_, close) - rng.below(8_000)
        adjusted = close
        if dividend and t < DIVIDEND_INDEX:
            adjusted = (close * 985 + 500) // 1000  # * 0,985 arrondi au dix-millième
        volume = 0 if zero_volume and t == ZERO_VOLUME_INDEX else 1_000_000 + rng.below(9_000_001)
        for name, value in (
            ("open", open_), ("high", high), ("low", low), ("close", close),
            ("adj_close", adjusted),
        ):  # fmt: skip
            raw[name].append(value / 10_000)
        raw["volume"].append(volume)
    return raw


def _fractions(raw: dict[str, list[float | int]], name: str) -> list[Fraction]:
    return [Fraction(str(v)) if isinstance(v, float) else Fraction(v) for v in raw[name]]


def _mean(values: Sequence[Fraction]) -> Fraction:
    return sum(values, Fraction(0)) / len(values)


def _ln(value: Fraction) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return _decimal(value).ln()


def rsi_wilder(x: Sequence[Fraction], n: int) -> Series:
    out: Series = [None] * len(x)
    if len(x) <= n:
        return out
    deltas = [x[t] - x[t - 1] for t in range(1, len(x))]
    gains = [max(d, Fraction(0)) for d in deltas]
    losses = [max(-d, Fraction(0)) for d in deltas]
    avg_gain, avg_loss = _mean(gains[:n]), _mean(losses[:n])

    def value(gain: Fraction, loss: Fraction) -> Fraction:
        if loss == 0:
            return Fraction(50) if gain == 0 else Fraction(100)
        return 100 - Fraction(100) / (1 + gain / loss)

    out[n] = value(avg_gain, avg_loss)
    for t in range(n + 1, len(x)):
        avg_gain = (avg_gain * (n - 1) + gains[t - 1]) / n
        avg_loss = (avg_loss * (n - 1) + losses[t - 1]) / n
        out[t] = value(avg_gain, avg_loss)
    return out


type Exact = Fraction | Decimal | None


def _vol_20(c: Sequence[Fraction]) -> list[Exact]:
    """Écart-type (ddof=1) des 20 derniers log-rendements, * √252, en Decimal."""
    out: list[Exact] = [None] * len(c)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        logret = [None, *(_ln(c[t] / c[t - 1]) for t in range(1, len(c)))]
        for t in range(20, len(c)):
            window = [v for v in logret[t - 19 : t + 1] if v is not None]
            mean = sum(window, Decimal(0)) / 20
            variance = sum(((v - mean) ** 2 for v in window), Decimal(0)) / 19
            out[t] = variance.sqrt() * Decimal(252).sqrt()
    return out


def _bollinger(c: Sequence[Fraction]) -> tuple[list[Exact], list[Exact]]:
    pctb: list[Exact] = [None] * len(c)
    width: list[Exact] = [None] * len(c)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        for t in range(19, len(c)):
            window = c[t - 19 : t + 1]
            middle = _mean(window)
            std = _sqrt(_mean([(v - middle) ** 2 for v in window]))
            upper, lower = _decimal(middle) + 2 * std, _decimal(middle) - 2 * std
            pctb[t] = (_decimal(c[t]) - lower) / (upper - lower)
            width[t] = (upper - lower) / _decimal(middle)
    return pctb, width


def _symbol_columns(raw: dict[str, list[float | int]]) -> dict[str, list[Exact]]:
    close, adj = _fractions(raw, "close"), _fractions(raw, "adj_close")
    factor = [a / c for a, c in zip(adj, close, strict=True)]
    high = [h * f for h, f in zip(_fractions(raw, "high"), factor, strict=True)]
    low = [lo * f for lo, f in zip(_fractions(raw, "low"), factor, strict=True)]
    c, volume = adj, _fractions(raw, "volume")
    size = len(c)
    cols: dict[str, list[Exact]] = {}
    for n in (1, 5, 20):
        cols[f"ret_{n}"] = [None] * n + [c[t] / c[t - n] - 1 for t in range(n, size)]
    for n in (1, 5, 20):
        cols[f"logret_{n}"] = [None] * n + [_ln(c[t] / c[t - n]) for t in range(n, size)]
    for n in (10, 20, 50, 200):
        cols[f"close_sma_{n}"] = [None] * (n - 1) + [
            c[t] / _mean(c[t - n + 1 : t + 1]) - 1 for t in range(n - 1, size)
        ]
    for n in (10, 20, 50, 200):
        cols[f"close_ema_{n}"] = [
            None if e is None else c[t] / e - 1 for t, e in enumerate(ema(c, n))
        ]
    cols["rsi_14"] = list(rsi_wilder(c, 14))
    for name, series in zip(("macd", "macd_signal", "macd_hist"), macd(c, 12, 26, 9), strict=True):
        cols[name] = [None if v is None else v / c[t] for t, v in enumerate(series)]
    cols["bb_pctb_20"], cols["bb_width_20"] = _bollinger(c)
    cols["atr_14"] = [
        None if v is None else v / c[t] for t, v in enumerate(atr_wilder(high, low, c, 14))
    ]
    cols["vol_20"] = _vol_20(c)
    cols["volume_rel_20"] = [None] * 19 + [
        volume[t] / _mean(volume[t - 19 : t + 1]) for t in range(19, size)
    ]
    cols["drawdown_252"] = [None] * 251 + [
        c[t] / max(c[t - 251 : t + 1]) - 1 for t in range(251, size)
    ]
    return cols


def _benchmark_columns(raw: dict[str, list[float | int]]) -> dict[str, list[Exact]]:
    own = _symbol_columns(raw)
    return {f"spy_{name}": own[name] for name in ("ret_1", "ret_5", "ret_20", "vol_20")}


def _sampled(values: Sequence[Exact]) -> dict[str, float]:
    first = next(t for t, v in enumerate(values) if v is not None)
    indices = sorted({first, first + 1, *(t for t in SAMPLE_INDICES if t >= first)})
    out: dict[str, float] = {}
    for t in indices:
        value = values[t]
        assert value is not None, t
        exact = value if isinstance(value, Decimal) else _decimal(value)
        rounded = _rounded([exact])[0]
        assert rounded is not None
        out[str(t)] = rounded
    return out


def matrix_reference() -> dict[str, object]:
    symbol = _raw_bars(20261205, dividend=True, zero_volume=True)
    benchmark = _raw_bars(42, dividend=False, zero_volume=False)
    columns = {**_symbol_columns(symbol), **_benchmark_columns(benchmark)}
    return {
        "method": MATRIX_METHOD,
        "symbol": symbol,
        "benchmark": benchmark,
        "expected": {name: _sampled(values) for name, values in columns.items()},
    }


def _dumps(data: object) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def render() -> dict[str, bytes]:
    """Contenu attendu de chaque fixture, par nom de fichier."""
    return {
        "indicators_reference.json": _dumps(indicators_reference()),
        "matrix_reference.json": _dumps(matrix_reference()),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixtures de référence de F03 (sans numpy).")
    parser.add_argument(
        "--check", action="store_true", help="vérifier sans écrire (code 1 si absente ou périmée)"
    )
    parser.add_argument("--out", type=Path, default=FIXTURES_DIR, help="dossier des fixtures")
    args = parser.parse_args(argv)
    out: Path = args.out

    stale: list[str] = []
    for name, content in render().items():
        target = out / name
        if args.check:
            if not target.is_file() or target.read_bytes() != content:
                stale.append(name)
        else:
            out.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            print(f"{name} : {len(content)} octets dans {out}")
    if stale:
        print(
            f"fixtures périmées : {', '.join(stale)} ; régénérer avec "
            "`uv run python tests/features/make_reference.py`",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
