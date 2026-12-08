"""The order «route → answer» shared by `ask --auto` and the screen (feature 12f, research R-1).

`ask_routed` chooses the route (by the cue rules of feature 11, or the one the analyst chose
on the screen), runs that route's answer and gives the notes of the route. Both the command
line and the screen call it, so a question gets the same route, notes and answer in both.
Nothing is written to the database.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import psycopg

from docreader import answer, routing, table_answer
from docreader.config import Settings
from docreader.errors import UserError
from docreader.render import route_notes
from docreader.routing import RouteDecision

_EMPTY = "Пустой вопрос — введите вопрос о договорах"
_TABLE_WITH_DOCUMENT = (
    "По таблице ответ идёт по всему набору — очистите поле «Договор» или выберите маршрут «текст»"
)


@dataclass(frozen=True)
class Routed:
    """One routed answer: exactly one of `table` and `text`, by `decision.route`."""

    decision: RouteDecision
    notes: list[str]
    table: table_answer.TableAnswer | None
    text: answer.Answer | None


def check_passages(settings: Settings, passages: int | None) -> None:
    """`--passages` must lie in 1…`rerank_candidates` (the rule of `ask`)."""
    limit = settings.search.rerank_candidates
    if passages is not None and not 1 <= passages <= limit:
        raise UserError(f"--passages: целое от 1 до {limit}")


def manual_refusal(route: str | None, document: str | None) -> str | None:
    """Why a route chosen by hand cannot run (FR-013), or None.

    The table answer always covers the whole set: with a contract in the «Договор» field
    its number would read as an answer about that contract.
    """
    if route == "table" and document is not None and document.strip():
        return _TABLE_WITH_DOCUMENT
    return None


def ask_routed(
    conn: psycopg.Connection,
    settings: Settings,
    question: str,
    document: str | None,
    *,
    route: str | None = None,
    passages: int | None = None,
    include_unreviewed: bool = False,
) -> Routed:
    """Route `question` and answer it; `route` None → the cue rules, else "table"/"text"."""
    if not question.strip():
        raise UserError(_EMPTY)
    check_passages(settings, passages)
    if route is None:
        decision = routing.choose_route(question, document)
    else:
        decision = routing.manual_route(route, question, document)
    table: table_answer.TableAnswer | None = None
    text: answer.Answer | None = None
    if decision.route == "table":
        table = table_answer.ask_table(
            conn, settings, question, include_unreviewed=include_unreviewed
        )
    else:
        text = answer.ask(
            conn, settings, question, document_id=decision.document_id, passages=passages
        )
    notes = route_notes(
        decision,
        passages=passages,
        include_unreviewed=include_unreviewed,
        table_outcome=table.outcome.value if table is not None else None,
    )
    return Routed(decision, notes, table, text)


def table_fingerprint(conn: psycopg.Connection, settings: Settings) -> str:
    """A digest of everything a table answer counts by (research R-6).

    The rows of `table_answer.load_rows` in document order: state, value, clause and flags of
    the six cells. It changes exactly when the same query could give another result: a new
    value, a decision, a recomputed status, stale checks, a document added or removed.
    """
    rows = [
        [row.document_id,
         [[field, cell.state.value, cell.value, cell.clause_id, list(cell.flags)]
          for field, cell in sorted(row.cells.items())]]
        for row in table_answer.load_rows(conn, settings)
    ]
    data = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
