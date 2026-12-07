"""Message de commit des workflows qui écrivent des données (F10 R5).

Fonction pure : les rapports de run sont lus par l'appelant (`storage.read_run_reports`) et la
séance de repli `S` lui est fournie. Le message journalise les réécritures d'historique du run
courant, comme l'exige P5 (F01 R4).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Final, Literal, get_args

from tradinghelper.schemas import IngestRun, RunReport

type CommitKind = Literal["daily", "backfill", "model"]

#: Workflows qui ne publient que si `th ingest` ou `th paper` a écrit dans un rapport depuis T0
#: (Q15, Q16).
NEEDS_RUN_ENTRY: Final[frozenset[CommitKind]] = frozenset({"daily", "backfill"})

PREFIX: Final[dict[CommitKind, str]] = {
    "daily": "data: daily update",
    "backfill": "data: backfill",
    "model": "model: weekly training",
}


def build_commit_message(
    kind: CommitKind,
    reports: Sequence[RunReport],
    *,
    since: datetime,
    fallback_session: date,
) -> str:
    """Message `<préfixe> <D>[ (history rewrite: A, B)]`, ou `""` s'il n'y a rien à publier.

    Seules comptent les entrées `ingest` et `paper` démarrées à `since` (T0, UTC) ou après :
    celles d'un run antérieur de la même séance sont ignorées. Une entrée `paper` (F07 R14 : un
    fichier a été écrit ou une stratégie a échoué) déclenche la publication comme une entrée
    `ingest` (F10 R3, R5, Q16). `D` est la séance du rapport contenant l'entrée retenue la plus
    récente ; sans entrée retenue, `fallback_session`.

    Pour `daily` et `backfill`, sans entrée retenue, renvoie `""` : ni ingestion ni paper trading
    n'a écrit depuis T0 (jour férié, 2e run de la séance), l'éventuelle entrée `th validate`
    ajoutée au rapport n'est pas à commiter (F10 R3, R5, Q15). `model` (le weekly n'écrit pas de
    rapport de run) garde le repli. Le suffixe `history rewrite` ne lit que les entrées `ingest`.
    """
    if kind not in get_args(CommitKind.__value__):
        raise ValueError(f"kind inconnu : {kind!r}")
    if since.utcoffset() != timedelta(0):
        raise ValueError("since doit être un horodatage UTC")

    ingest: list[tuple[IngestRun, date]] = [
        (run, report.session_date)
        for report in reports
        for run in report.ingest
        if run.started_at >= since
    ]
    recent: list[tuple[datetime, date]] = [(run.started_at, session) for run, session in ingest] + [
        (run.started_at, report.session_date)
        for report in reports
        for run in report.paper
        if run.started_at >= since
    ]
    latest = max(recent, key=lambda item: item[0], default=None)
    if latest is None and kind in NEEDS_RUN_ENTRY:
        return ""
    session = latest[1] if latest is not None else fallback_session
    rewritten = sorted(
        {ticker.symbol for run, _ in ingest for ticker in run.tickers if ticker.history_rewritten}
    )

    message = f"{PREFIX[kind]} {session.isoformat()}"
    if rewritten:
        message += f" (history rewrite: {', '.join(rewritten)})"
    return message
