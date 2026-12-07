"""Fixtures d'export du dashboard (spec F09 — R24), commitées dans `dashboard/tests/fixtures/`.

Chaque jeu est rendu par l'export de F08 (`render_files`, pur) à partir de données figées :
prix synthétiques seedés, rapports de run et signaux de `tests/fixtures/export/`, horloge et
`git_sha` figés. Même code → mêmes octets ; `tests/test_dashboard_fixtures.py` le vérifie.

- `empty` : univers sans aucun fichier de prix (`data_as_of: null`, premier run) ;
- `m1` : AAPL (300 séances, dates des signaux incluses), BRK.B (150 séances : `sma200`
  entièrement nulle, symbole à point), NVDA (cours sous 1 $), SPY (benchmark), rapports de run ;
- `m1-signals` : `m1` + signaux (BUY le 2026-11-20 et SELL le 2026-11-23 sur AAPL ; BUY de la
  baseline `sma_cross` à confiance `null` sur NVDA le 2026-11-23, F07 R17) ;
- `m3` (F09 T27) : prix de `m1`, stratégies de `export_m3_fixture.STRATEGIES` et toutes les
  sources M3 : portefeuilles simulés par le moteur F04 (`buy_hold_spy` sans séance, `lgbm_dir5`
  avec un `model_switch` vers le champion et plus de 250 trades), registre (modèle supprimé,
  champion, candidat ; cards à 10 classes de calibration), `baselines.json`, signaux des
  2026-11-20 et 2026-11-23 (signal ML AAPL expliqué par 5 contributions, signal ML NVDA et
  baselines sans explication), rapports de run (section `paper` sur le plus récent, 130
  avertissements qualité).

Les jeux M1 ne contiennent aucune source M3 : `models.json` vide (`reference: null`,
`families: []`), `leaderboard` et `strategies` vides, `runs[].paper` à `null`, aucun
`portfolios/`.

Régénération : `uv run python tests/dashboard_fixtures.py` (`--check` : code 1 si périmé).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final

import numpy as np

from export_m3_fixture import STRATEGIES as M3_STRATEGIES
from export_m3_fixture import baselines as m3_baselines
from synthetic import (
    NO_BACKTEST,
    NO_STRATEGIES,
    simulate_portfolio,
    synthetic_model_card,
    synthetic_portfolio,
    synthetic_prices,
)
from tradinghelper.config import StrategiesConfig, UniverseConfig
from tradinghelper.data.calendar import NyseCalendar
from tradinghelper.export.dashboard import Sources, render_files, replace_dir
from tradinghelper.schemas import (
    PortfolioFile,
    PricesFile,
    Registry,
    RunReport,
    SignalsFile,
)

REPO_ROOT: Final = Path(__file__).resolve().parents[1]
FIXTURES_DIR: Final = REPO_ROOT / "dashboard" / "tests" / "fixtures"
SOURCES_DIR: Final = Path(__file__).resolve().parent / "fixtures" / "export"
M1_FIXTURE_NAMES: Final = ("empty", "m1", "m1-signals")
FIXTURE_NAMES: Final = (*M1_FIXTURE_NAMES, "m3")
REGENERATE: Final = "régénérer avec `uv run python tests/dashboard_fixtures.py`"

FROZEN_NOW: Final = datetime(2026, 11, 23, 22, 50, tzinfo=UTC)  # après la clôture : S = 2026-11-23
FROZEN_SHA: Final = "0" * 40
LAST_SESSION: Final = date(2026, 11, 23)
SEED: Final = 9

#: Symbole → (nombre de séances, premier cours ; `None` = tiré par le générateur).
PRICE_PLAN: Final[dict[str, tuple[int, float | None]]] = {
    "AAPL": (300, None),
    "BRK.B": (150, None),
    "NVDA": (300, 0.12),
    "SPY": (300, None),
}


def fixture_universe() -> UniverseConfig:
    return UniverseConfig.model_validate(
        {
            "currency": "USD",
            "benchmark": "SPY",
            "tickers": [
                {"symbol": "AAPL", "name": "Apple Inc.", "sector": "Information Technology",
                 "start": "2010-01-01"},
                {"symbol": "BRK.B", "name": "Berkshire Hathaway Inc. (Class B)",
                 "sector": "Financials", "start": "2010-01-01"},
                {"symbol": "NVDA", "name": "NVIDIA Corp.", "sector": "Information Technology",
                 "start": "2010-01-01"},
            ],
        }
    )  # fmt: skip


def _prices(calendar: NyseCalendar) -> dict[str, PricesFile]:
    """Prix synthétiques, dans l'ordre de l'univers puis le benchmark, avec un seul générateur."""
    rng = np.random.default_rng(SEED)
    prices: dict[str, PricesFile] = {}
    for symbol, (count, start) in PRICE_PLAN.items():
        sessions = calendar.sessions(calendar.shift(LAST_SESSION, -(count - 1)), LAST_SESSION)
        prices[symbol] = synthetic_prices(symbol, sessions, rng, start=start)
    return prices


def _reports() -> list[RunReport]:
    reports = (
        RunReport.model_validate_json(p.read_bytes()) for p in (SOURCES_DIR / "runs").glob("*.json")
    )
    return sorted(reports, key=lambda report: report.session_date, reverse=True)


def _signals() -> list[SignalsFile]:
    files = (
        SignalsFile.model_validate_json(p.read_bytes())
        for p in (SOURCES_DIR / "signals").glob("2*.json")
    )
    return sorted(files, key=lambda file: file.date)


# --- Jeu `m3` (F09 T27) --------------------------------------------------------------------------

FAMILY: Final = "lgbm_dir5"
DELETED_SESSION: Final = date(2026, 10, 2)
SWITCH_DATE: Final = date(2026, 10, 30)  # promotion du champion
CANDIDATE_SESSION: Final = date(2026, 11, 20)
CHAMPION_CARD: Final = synthetic_model_card(FAMILY, SWITCH_DATE, h6="ab12cd")
CANDIDATE_CARD: Final = synthetic_model_card(FAMILY, CANDIDATE_SESSION, h6="0f0f0f")
DELETED_ID: Final = f"{FAMILY}_{DELETED_SESSION:%Y%m%d}_000001"
QUALITY_WARNINGS: Final = 130  # > MAX_QUALITY_WARNINGS (100) : 30 non affichés
EXPLANATION: Final = (
    ("rsi_14", 0.0812), ("ret_20d", -0.0541), ("sma_ratio_50", 0.0377),
    ("volume_z_20", -0.0215), ("bb_width_20", 0.0098),
)  # fmt: skip


def _m3_portfolios(prices: dict[str, PricesFile]) -> dict[str, PortfolioFile]:
    """Portefeuilles des stratégies de la config M3, simulés par le moteur sur les prix du jeu
    (ordre de la config) ; `lgbm_dir5` figuré par un random trader renommé, avec un
    `model_switch` (modèle supprimé → champion)."""
    entries = {entry.id: entry for entry in M3_STRATEGIES.strategies}
    ml = synthetic_portfolio(prices, seed=7, p_trade=0.6, strategy_id=FAMILY)
    switch = {"date": SWITCH_DATE.isoformat(), "type": "model_switch", "symbol": None,
              "value": None, "from_model_id": DELETED_ID,
              "to_model_id": CHAMPION_CARD.model_id}  # fmt: skip
    data = ml.model_dump(mode="json")
    data["events"] = sorted([*data["events"], switch], key=lambda event: event["date"])
    pending = PortfolioFile.model_validate(
        {"schema_version": 1, "strategy_id": "buy_hold_spy", "inception": "2026-11-24",
         "initial_capital": 10000.0, "seed": None, "as_of": None, "cash": 10000.0,
         "positions": [], "equity_curve": [], "trades": [], "pending_orders": [], "events": []}
    )  # fmt: skip
    return {
        "buy_hold": simulate_portfolio(entries["buy_hold"], prices),
        "buy_hold_spy": pending,
        "random_s42": simulate_portfolio(entries["random_s42"], prices),
        "sma_cross": simulate_portfolio(entries["sma_cross"], prices),
        FAMILY: PortfolioFile.model_validate(data),
    }


def _promotion(evaluated_on: date, *, promoted: bool, percentile: float) -> dict[str, object]:
    return {"evaluated_on": evaluated_on.isoformat(), "promoted": promoted,
            "random_percentile": percentile, "common_period": None, "sharpe_common": None,
            "champion_sharpe_common": None, "refresh": False,
            "failed": [] if promoted else ["beats_champion"]}  # fmt: skip


def _m3_registry() -> Registry:
    champion, candidate = CHAMPION_CARD.model_id, CANDIDATE_CARD.model_id
    models = [
        {"model_id": DELETED_ID, "session": DELETED_SESSION.isoformat(), "status": "retired",
         "deleted": True,
         "promotion": _promotion(DELETED_SESSION, promoted=True, percentile=0.8)},
        {"model_id": champion, "session": SWITCH_DATE.isoformat(), "status": "champion",
         "deleted": False,
         "promotion": _promotion(SWITCH_DATE, promoted=True, percentile=0.93)},
        {"model_id": candidate, "session": CANDIDATE_SESSION.isoformat(),
         "status": "candidate", "deleted": False,
         "promotion": _promotion(CANDIDATE_SESSION, promoted=False, percentile=0.61)},
    ]  # fmt: skip
    history = [
        {"session": DELETED_SESSION.isoformat(), "family": FAMILY, "from_model_id": None,
         "to_model_id": DELETED_ID},
        {"session": SWITCH_DATE.isoformat(), "family": FAMILY, "from_model_id": DELETED_ID,
         "to_model_id": champion},
    ]  # fmt: skip
    return Registry.model_validate(
        {"schema_version": 1, "families": {FAMILY: {"champion": champion, "models": models}},
         "history": history}
    )  # fmt: skip


def _signal(
    strategy_id: str,
    symbol: str,
    action: str,
    *,
    weight: float,
    confidence: float | None = None,
    explain: bool = False,
) -> dict[str, object]:
    ml = strategy_id == FAMILY
    return {
        "strategy_id": strategy_id, "symbol": symbol, "action": action,
        "confidence": confidence, "target_weight": weight, "horizon_days": 5 if ml else None,
        "model_id": CHAMPION_CARD.model_id if ml else None,
        "explanation": [{"feature": f, "contribution": c} for f, c in EXPLANATION]
        if explain else None,
    }  # fmt: skip


def _m3_signals() -> list[SignalsFile]:
    """Signaux des stratégies de la config M3, triés par `(strategy_id, symbol)` (F07 R11)."""
    days = {
        date(2026, 11, 20): [
            _signal("lgbm_dir5", "AAPL", "BUY", weight=0.15, confidence=0.61),
            _signal("sma_cross", "NVDA", "BUY", weight=0.5),
        ],
        LAST_SESSION: [
            _signal("buy_hold", "AAPL", "HOLD", weight=0.3333),
            _signal("buy_hold", "BRK.B", "HOLD", weight=0.3333),
            _signal("buy_hold", "NVDA", "HOLD", weight=0.3333),
            _signal("lgbm_dir5", "AAPL", "BUY", weight=0.15, confidence=0.64, explain=True),
            _signal("lgbm_dir5", "BRK.B", "HOLD", weight=0.0, confidence=0.52),
            _signal("lgbm_dir5", "NVDA", "SELL", weight=0.0, confidence=0.71),
            _signal("random_s42", "NVDA", "BUY", weight=0.5),
            _signal("sma_cross", "AAPL", "HOLD", weight=0.0),
        ],
    }
    files = []
    for day, rows in days.items():
        stamp = f"{day.isoformat()}T22:45:00Z"
        data = {"schema_version": 1, "date": day.isoformat(), "generated_at": stamp}
        files.append(SignalsFile.model_validate({**data, "signals": rows}))
    return files


def _m3_reports() -> list[RunReport]:
    """Rapports de `m1` ; le plus récent gagne une section `paper` et 130 avertissements."""
    latest, *older = _reports()
    data = latest.model_dump(mode="json", by_alias=True, exclude_unset=True)
    symbols = ("AAPL", "BRK.B", "NVDA")
    sessions = NyseCalendar().sessions(date(2026, 1, 2), LAST_SESSION)
    data["validate"][-1]["warnings"] = [
        {"symbol": symbols[i % 3], "rule": "large_move", "start": sessions[i].isoformat(),
         "end": sessions[i].isoformat(), "value": round(0.2 + 0.001 * i, 4)}
        for i in range(QUALITY_WARNINGS)
    ]  # fmt: skip
    results = [
        {"strategy_id": sid, "status": "pending_inception" if sid == "buy_hold_spy"
         else "advanced", "sessions": 0 if sid == "buy_hold_spy" else 1,
         "as_of": None if sid == "buy_hold_spy" else LAST_SESSION.isoformat(),
         "model_id": CHAMPION_CARD.model_id if sid == FAMILY else None, "error": None}
        for sid in sorted(entry.id for entry in M3_STRATEGIES.strategies)
    ]  # fmt: skip
    data["paper"] = [
        {"started_at": "2026-11-23T22:40:00Z", "finished_at": "2026-11-23T22:41:30Z",
         "duration_s": 90.0, "exit_code": 0, "signal_date": LAST_SESSION.isoformat(),
         "signals_written": True, "strategies": results}
    ]  # fmt: skip
    return [RunReport.model_validate(data), *older]


def _m3_sources(calendar: NyseCalendar) -> Sources:
    prices = _prices(calendar)
    signals = _m3_signals()
    return Sources(
        prices=prices,
        reports=_m3_reports(),
        signals=signals,
        portfolios=_m3_portfolios(prices),
        latest_signals=signals[-1],
        baselines=m3_baselines(),
        registry=_m3_registry(),
        cards={card.model_id: card for card in (CHAMPION_CARD, CANDIDATE_CARD)},
    )


def render_fixture(name: str) -> dict[str, bytes]:
    """Fichiers d'export du jeu `name`, rendus en mémoire."""
    calendar = NyseCalendar()
    strategies: StrategiesConfig = NO_STRATEGIES
    if name == "empty":
        sources = Sources(prices={}, reports=[], signals=[])
    elif name == "m1":
        sources = Sources(prices=_prices(calendar), reports=_reports(), signals=[])
    elif name == "m1-signals":
        sources = Sources(prices=_prices(calendar), reports=_reports(), signals=_signals())
    elif name == "m3":
        sources, strategies = _m3_sources(calendar), M3_STRATEGIES
    else:
        raise ValueError(f"fixture inconnue : {name}")
    return render_files(
        fixture_universe(),
        strategies,
        NO_BACKTEST,
        sources,
        calendar=calendar,
        now=FROZEN_NOW,
        git_sha=FROZEN_SHA,
    )


def build_fixture(name: str, out: Path) -> None:
    """Écrit le jeu `name` dans `out`, reconstruit entièrement (aucun fichier obsolète)."""
    replace_dir(out, render_fixture(name))


def _snapshot(root: Path) -> dict[str, bytes]:
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixtures d'export du dashboard (F09 R24).")
    parser.add_argument(
        "--check", action="store_true", help="vérifier sans écrire (code 1 si périmé)"
    )
    args = parser.parse_args(argv)

    stale: list[str] = []
    for name in FIXTURE_NAMES:
        target = FIXTURES_DIR / name
        if args.check:
            with tempfile.TemporaryDirectory() as tmp:
                build_fixture(name, Path(tmp) / name)
                if _snapshot(Path(tmp) / name) != _snapshot(target):
                    stale.append(name)
        else:
            build_fixture(name, target)
            where = target.relative_to(REPO_ROOT).as_posix()
            print(f"{name} : {len(_snapshot(target))} fichiers dans {where}")
    if stale:
        print(f"fixtures périmées : {', '.join(stale)} ; {REGENERATE}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
