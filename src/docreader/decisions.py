"""Analyst decisions on field values: the rule, the shown state and the one write (12e).

Feature 06 stores a decision per (document, field) in `field_decision`; the statuses are
then recomputed by `checks.recheck`. The answers file of the queue page (`check_queue`)
and the screen (12e) write decisions through this module only, by the same rules
(constitution, principle VIII 4.4.0; specs/018-review-on-screen/research.md R-1).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import psycopg

from docreader import catalog, checks, registry, stages, values
from docreader.checks import DecisionKind, FieldStatus
from docreader.config import Settings
from docreader.errors import UserError
from docreader.gold import _hint, _kind_word
from docreader.ids import parse_document_id
from docreader.stages import Stage

__all__ = [
    "Action", "Conflict", "Decision", "DecisionKind", "DecisionRejected", "Shown",
    "UndoResult", "allowed_actions", "check_clause", "current", "decide",
    "normalize_correction", "store_decision", "typed_decision", "undo",
]


class Action(StrEnum):
    """What an analyst may do with a field (research R-6)."""

    CONFIRM = "confirm"
    CORRECT = "correct"
    ABSENT = "absent"
    UNDO = "undo"


@dataclass(frozen=True)
class Decision:
    """A decision to store: its kind and, for a correction, the value and its clause."""

    kind: DecisionKind
    value_text: str | None
    value_normalized: str | None
    clause_key: str | None


@dataclass(frozen=True)
class Shown:
    """A field as the analyst saw it; equal records mean nothing changed (research R-4)."""

    document_id: str
    field: str
    system_result: str
    system_normalized: str | None
    status: str
    flags: tuple[str, ...]
    decision_kind: str | None
    decision_normalized: str | None


_IN_QUEUE = (FieldStatus.NEEDS_REVIEW.value, FieldStatus.REJECTED.value)


def allowed_actions(
    status: str, system_result: str, *, decision: str | None, stale: bool
) -> frozenset[Action]:
    """The actions open for a field (research R-6; FR-001, FR-005, FR-013).

    `decision` is the kind of the field's decision (confirm / correct / absent) or None.
    Nothing on stale checks. A field with a decision may get another decision or lose it,
    but the confirmation or «absent» it already has is not offered again (analyst,
    2026-12-08); a correction stays open, it may give another value. A field without a
    decision is decided only while it waits for review (`needs_review`, `rejected`, as the
    queue of feature 06); `accepted` and `not_found` are view only. Confirming needs a
    value the system found.
    """
    if stale or (decision is None and status not in _IN_QUEUE):
        return frozenset()
    out = {Action.CORRECT, Action.ABSENT}
    if decision is not None:
        out.add(Action.UNDO)
    if system_result == "found":
        out.add(Action.CONFIRM)
    if decision in (Action.CONFIRM.value, Action.ABSENT.value):
        out.discard(Action(decision))
    return frozenset(out)


# --- a correction and the one write (research R-1, R-5) ------------------------------------


class DecisionRejected(UserError):
    """A decision that is not stored; `code` names the reason for the answers file report."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def normalize_correction(field: str, text: str, clause: str | None) -> Decision:
    """A correction normalised by the kind of its field; the clause is not checked here.

    The same normalisation as the gold set and the queue page (`values.normalize_field`).
    """
    spec = catalog.field(field)
    typed = text.strip()
    if not typed:
        raise DecisionRejected(
            "empty", "Пустое исправление не сохраняется; если значения нет — «в договоре нет»"
        )
    try:
        normalized = values.normalize_field(spec, typed)
    except ValueError:
        raise DecisionRejected(
            "kind_invalid",
            f"Значение не подходит к виду поля ({_kind_word(spec)}): {_hint(spec)}",
        ) from None
    return Decision(DecisionKind.CORRECT, typed, normalized, _clause_key(clause))


def _clause_key(clause: str | None) -> str | None:
    """«5.2» or «D-0001/5.2» → «5.2»; empty → None (as the queue page's answers file)."""
    if clause is None or not clause.strip():
        return None
    return clause.strip().split("/", 1)[-1].strip() or None


def check_clause(conn: psycopg.Connection, document_id: str, clause_key: str | None) -> None:
    """A clause given with a correction must be a parse record of the document."""
    if clause_key is None:
        return
    found = conn.execute(
        "SELECT 1 FROM clause WHERE document_id = %s AND key = %s", (document_id, clause_key)
    ).fetchone()
    if found is None:
        raise DecisionRejected(
            "clause_unknown", f"Пункта {clause_key} в договоре {document_id} нет"
        )


def typed_decision(
    conn: psycopg.Connection, document_id: str, field: str, text: str, clause: str | None
) -> Decision:
    """A correction typed by the analyst: normalised and its clause checked."""
    decision = normalize_correction(field, text, clause)
    check_clause(conn, document_id, decision.clause_key)
    return decision


def store_decision(
    conn: psycopg.Connection,
    document_id: str,
    field: str,
    decision: Decision,
    system_result: str,
    system_normalized: str | None,
    answers_sha256: str | None,
) -> None:
    """Insert or replace the decision of a field; no transaction and no recheck here.

    The system value is the one the decision was taken on; `answers_sha256` is the hash of
    the answers file, None for a decision taken on the screen (migration 0010).
    """
    conn.execute(
        "INSERT INTO field_decision (document_id, field, kind, value_text,"
        " value_normalized, clause_key, system_result, system_normalized,"
        " answers_sha256) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (document_id, field) DO UPDATE SET kind = EXCLUDED.kind,"
        " value_text = EXCLUDED.value_text, value_normalized = EXCLUDED.value_normalized,"
        " clause_key = EXCLUDED.clause_key, system_result = EXCLUDED.system_result,"
        " system_normalized = EXCLUDED.system_normalized,"
        " answers_sha256 = EXCLUDED.answers_sha256, decided_at = now()",
        (document_id, field, decision.kind, decision.value_text, decision.value_normalized,
         decision.clause_key, system_result, system_normalized, answers_sha256),
    )


# --- the screen: the field as shown, decide and undo (research R-2–R-4) -------------------


class Conflict(UserError):
    """The field is no longer what the analyst saw; nothing was written (FR-007)."""


CONFLICT_MESSAGE = (
    "Значение уже изменилось (другая вкладка, команда или повторное извлечение) — "
    "показано текущее состояние"
)


@dataclass(frozen=True)
class UndoResult:
    document_id: str
    field: str
    had_decision: bool
    status: str  # the field's status after the undo


def current(conn: psycopg.Connection, settings: Settings, document_id: str, field: str) -> Shown:
    """The field as it is now; `UserError` for an unknown document or field, a document
    without extraction or with stale checks (decisions are taken on fresh checks only)."""
    if field not in checks.FIELDS:
        raise UserError(f"Поле {field} не проверяется: " + ", ".join(checks.FIELDS))
    seq = parse_document_id(document_id)
    if registry.find_document(conn, seq) is None:
        raise registry._not_found(seq)
    fresh, stale = checks.split_fresh(conn, settings, [document_id])
    if document_id in stale:
        raise UserError(f"Проверки {document_id} устарели — docreader check {document_id}")
    row = conn.execute(
        "SELECT v.result, v.value_normalized, s.status, s.flags, d.kind, d.value_normalized"
        " FROM field_value v JOIN field_status s USING (document_id, field)"
        " LEFT JOIN field_decision d USING (document_id, field)"
        " WHERE v.document_id = %s AND v.field = %s",
        (document_id, field),
    ).fetchone() if document_id in fresh else None
    if row is None:
        raise UserError(
            f"У документа {document_id} нет проверенных полей — выполните docreader extract"
            f" {document_id} и docreader check {document_id}"
        )
    result, normalized, status, flags, kind, decided = row
    return Shown(document_id, field, str(result), normalized, str(status), tuple(flags),
                 kind, decided)


def _locked_current(conn: psycopg.Connection, settings: Settings, shown: Shown | None,
                    document_id: str, field: str) -> Shown:
    """Under the stage lock: the current field, which must equal the shown one if given."""
    stages.lock(conn, document_id, Stage.CHECKS)
    now = current(conn, settings, document_id, field)
    if shown is not None and now != shown:
        raise Conflict(CONFLICT_MESSAGE)
    return now


def _allowed(now: Shown) -> frozenset[Action]:
    return allowed_actions(
        now.status, now.system_result, decision=now.decision_kind, stale=False
    )


def decide(conn: psycopg.Connection, settings: Settings, shown: Shown, decision: Decision) -> Shown:
    """Store a decision taken on the screen and recompute the document, all or nothing.

    One transaction under the lock of the document's checks stage (the one `check` takes
    before reading, research R-2): the field must still be as shown, the decision allowed
    (`allowed_actions`); the system value stored with it comes from the database. Returns
    the field read again.
    """
    doc, field = shown.document_id, shown.field
    with conn.transaction():
        now = _locked_current(conn, settings, shown, doc, field)
        if Action(decision.kind.value) not in _allowed(now):
            raise DecisionRejected("not_allowed", "Это решение для этого значения недоступно")
        check_clause(conn, doc, decision.clause_key)
        store_decision(conn, doc, field, decision, now.system_result, now.system_normalized,
                       None)
        checks.recheck(conn, settings, [doc])
    return current(conn, settings, doc, field)


def undo(conn: psycopg.Connection, settings: Settings, document_id: str, field: str,
         shown: Shown | None) -> UndoResult:
    """Remove the decision of a field and recompute the document, all or nothing.

    From the screen `shown` is what the analyst saw (a mismatch is a `Conflict`); the
    command `check undo` passes None. Without a decision nothing changes.
    """
    with conn.transaction():
        now = _locked_current(conn, settings, shown, document_id, field)
        if now.decision_kind is None:
            return UndoResult(document_id, field, False, now.status)
        conn.execute(
            "DELETE FROM field_decision WHERE document_id = %s AND field = %s",
            (document_id, field),
        )
        checks.recheck(conn, settings, [document_id])
        after = current(conn, settings, document_id, field)
    return UndoResult(document_id, field, True, after.status)
