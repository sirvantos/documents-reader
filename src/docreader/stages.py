"""Document processing stages and their states, in one place (tech-context «Правила кода»).

`Stage` and `State` must equal the CHECKs on `stage_status` in
the latest migration that sets them (tests/unit/test_stages.py checks it). Every update of
`stage_status` goes through the functions below, not through SQL of its own.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    LiteralString,
    NamedTuple,
    TypedDict,
    TypeVar,
)

import psycopg

from docreader.errors import UserError
from docreader.ids import format_document_id

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


class Stage(StrEnum):
    """A document processing stage, in pipeline order (FR-008)."""

    RECOGNITION = "recognition"  # feature 13: scan pages, before reading
    READING = "reading"
    STRUCTURE = "structure"
    EXTRACTION = "extraction"
    CHECKS = "checks"
    INDEXING = "indexing"


class State(StrEnum):
    """State of one stage for one document; `needs_review` and `failed` need a reason."""

    PENDING = "pending"
    DONE = "done"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class RunStage(StrEnum):
    """`run.stage`: which command family a run belongs to."""

    INTAKE = "intake"  # add, reclassify
    READING = "reading"
    RECOGNITION = "recognition"
    STRUCTURE = "structure"  # feature 04: parse
    EXTRACTION = "extraction"  # feature 05: extract
    CHECKS = "checks"  # feature 06: check
    INDEXING = "indexing"  # feature 07: index


STAGES: tuple[Stage, ...] = tuple(Stage)
# States a finished run of a stage can leave a document in.
RESULT_STATES: tuple[State, ...] = (State.DONE, State.NEEDS_REVIEW, State.FAILED)


def later_stages(stage: Stage) -> tuple[Stage, ...]:
    """The stages after `stage`; their results depend on it."""
    return STAGES[STAGES.index(stage) + 1 :]


def create_pending(conn: psycopg.Connection, doc_id: str) -> None:
    """One `pending` row per stage for a new document (call inside its transaction)."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO stage_status (document_id, stage) VALUES (%s, %s)",
            [(doc_id, stage) for stage in STAGES],
        )


def _gone(doc_id: str) -> UserError:
    # F-035: the document was removed (also while a command worked on it); without this check
    # the state update would change nothing and the next insert would fail on a foreign key
    return UserError(f"Документ {doc_id} не найден: он удалён")


def lock(conn: psycopg.Connection, doc_id: str, stage: Stage) -> None:
    """Lock the stage row until the end of the transaction (serialises reruns).

    Raises UserError when the row is gone (the document was removed meanwhile).
    """
    row = conn.execute(
        "SELECT 1 FROM stage_status WHERE document_id = %s AND stage = %s FOR UPDATE",
        (doc_id, stage),
    ).fetchone()
    if row is None:
        raise _gone(doc_id)


def set_state(
    conn: psycopg.Connection,
    doc_id: str,
    stage: Stage,
    state: State,
    reason: str | None,
    run_id: int | None,
) -> None:
    updated = conn.execute(
        "UPDATE stage_status SET state = %s, reason = %s, run_id = %s, updated_at = now()"
        " WHERE document_id = %s AND stage = %s",
        (state, reason, run_id, doc_id, stage),
    ).rowcount
    if updated == 0:
        raise _gone(doc_id)


def reset_later(
    conn: psycopg.Connection, doc_id: str, stage: Stage, reason: str, run_id: int
) -> None:
    """Results after `stage` are stale: their stages go back to `pending` with `reason`.

    Stages already `pending` keep their reason. The results themselves stay until the
    stage is rerun (tech-context «Договорённости между этапами»).
    """
    conn.execute(
        "UPDATE stage_status SET state = %s, reason = %s, run_id = %s, updated_at = now()"
        " WHERE document_id = %s AND stage = ANY(%s) AND state <> %s",
        (State.PENDING, reason, run_id, doc_id, list(later_stages(stage)), State.PENDING),
    )


def reset_stage(
    conn: psycopg.Connection, doc_id: str, stage: Stage, reason: str, run_id: int
) -> bool:
    """One stage back to `pending` with `reason`; a stage already `pending` is kept as is.

    Recognition uses it for `reading` only: later stages are reset by reading itself
    when the text changes (research R-11 of feature 13). True if the stage was reset.
    """
    cur = conn.execute(
        "UPDATE stage_status SET state = %s, reason = %s, run_id = %s, updated_at = now()"
        " WHERE document_id = %s AND stage = %s AND state <> %s",
        (State.PENDING, reason, run_id, doc_id, stage, State.PENDING),
    )
    return cur.rowcount > 0


def reset_all(conn: psycopg.Connection, doc_ids: Sequence[str]) -> None:
    """Every stage of these documents back to `pending` without a reason (reclassify)."""
    conn.execute(
        "UPDATE stage_status SET state = %s, reason = NULL, run_id = NULL, updated_at = now()"
        " WHERE document_id = ANY(%s)",
        (State.PENDING, list(doc_ids)),
    )


def reject_only_with_explicit(only: object | None, **explicit: object) -> None:
    """`only` narrows a stage's default selection; with an explicit selection it is a bug.

    `explicit` maps the name of each other selecting argument to its value; any truthy
    one (or `pages`, passed as a bool) makes the call a programming error (feature 14, R-2).
    """
    if only is None:
        return
    given = [name for name, value in explicit.items() if value]
    if given:
        raise ValueError(f"only cannot be combined with {', '.join(given)}")


def narrow_to(doc_ids: Sequence[str], only: Collection[str] | None) -> list[str]:
    """`doc_ids` (a stage's own default selection) kept in order, limited to `only`."""
    if only is None:
        return list(doc_ids)
    allowed = set(only)
    return [doc_id for doc_id in doc_ids if doc_id in allowed]


@dataclass(frozen=True)
class SkippedDocument:
    """A named document a stage did not take, with the reason shown to the analyst."""

    document_id: str
    reason: str


@dataclass(frozen=True)
class Stopped:
    """The model server stopped answering on this document: the run ended there."""

    document_id: str
    reason: str


class ParseTotals(TypedDict):
    parsed: int
    needs_review: int
    failed: int
    skipped: int


class ExtractTotals(TypedDict):
    extracted: int
    needs_review: int
    failed: int
    skipped: int
    fields_found: int
    fields_not_found: int
    fields_rejected: int


class IndexTotals(TypedDict):
    indexed: int
    needs_review: int
    failed: int
    skipped: int
    passages: int


StageDoc = TypeVar("StageDoc", bound="DataclassInstance")


@dataclass
class StageRun(Generic[StageDoc]):
    """What the results of `parse`, `extract` and `index` share (F-016, feature 15).

    A subclass adds its own header fields (`_head`), its `totals` and its document type.
    `stopped` is set only by the stages that use a model server (`HAS_STOPPED`).
    """

    HAS_STOPPED: ClassVar[bool] = True

    run_id: int | None = None
    documents: list[StageDoc] = field(default_factory=list)
    skipped: list[SkippedDocument] = field(default_factory=list)
    interrupted: bool = False
    stopped: Stopped | None = None

    @property
    def totals(self) -> Any:
        raise NotImplementedError

    def _head(self) -> dict[str, Any]:
        """The keys after `run_id` that are the stage's own (model, prompt version, …)."""
        return {}

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"run_id": self.run_id, **self._head()}
        out["documents"] = [asdict(d) for d in self.documents]
        out["skipped"] = [asdict(s) for s in self.skipped]
        out["totals"] = self.totals
        out["interrupted"] = self.interrupted
        if self.HAS_STOPPED:
            out["stopped"] = asdict(self.stopped) if self.stopped else None
        return out


def check_selection(
    seqs: Sequence[int] | None, all_documents: bool, only: Collection[str] | None
) -> None:
    """The checks every selecting stage command starts with (`parse`, `extract`, `index`)."""
    if seqs and all_documents:
        raise UserError("Нельзя указать --all вместе с идентификаторами")
    reject_only_with_explicit(only, seqs=seqs, all_documents=all_documents)


class _ParseStatus(NamedTuple):
    """One document with what the stages after parsing need to know about its parse.

    Fields in the order of the columns of `_STATUS`, which builds it by position.
    """

    id: str
    seq: int
    structure_state: str
    has_clauses: bool
    stale: bool  # some clause was made from another text than the current one
    no_text: bool


_PARSED_STATES = (State.DONE, State.NEEDS_REVIEW)

_STATUS = (
    "SELECT d.id, d.seq, COALESCE(s.state, %(pending)s),"
    " EXISTS (SELECT 1 FROM clause c WHERE c.document_id = d.id),"
    " EXISTS (SELECT 1 FROM clause c WHERE c.document_id = d.id"
    "  AND c.source_text_sha256 IS DISTINCT FROM t.text_sha256),"
    " t.text_sha256 IS NULL"
    " FROM document d"
    " LEFT JOIN stage_status s ON s.document_id = d.id AND s.stage = %(structure)s"
    " LEFT JOIN document_text t ON t.document_id = d.id"
)


def select_parsed_documents(
    conn: psycopg.Connection,
    seqs: Sequence[int] | None,
    all_documents: bool,
    only: Collection[str] | None = None,
    *,
    stage: Stage,
    also_due: LiteralString | None = None,
    also_due_ids: Collection[str] | None = None,
) -> tuple[list[str], list[SkippedDocument]]:
    """Documents `stage` (after parsing) takes, in order, and the named ones it cannot.

    Available: `structure` done or needs_review, clause records exist, all of them made
    from the current text. `seqs` → those documents if available (others skipped with a
    reason); `all_documents` → every available document; neither → the available ones
    whose `stage` is pending or failed, or whose id `also_due` returns or `also_due_ids`
    holds, limited to `only` when given. `also_due` is a constant SQL query returning
    document ids; it runs without parameters, so it has no placeholders.
    """
    params = {"pending": State.PENDING, "structure": Stage.STRUCTURE}
    rows = [
        _ParseStatus(*row)
        for row in conn.execute(_STATUS + " ORDER BY d.seq", params).fetchall()
    ]

    def parsed(row: _ParseStatus) -> bool:
        return row.structure_state in _PARSED_STATES and row.has_clauses and not row.no_text

    def available(row: _ParseStatus) -> bool:
        return parsed(row) and not row.stale

    if seqs:
        by_seq = {row.seq: row for row in rows}
        missing = [seq for seq in seqs if seq not in by_seq]
        if missing:
            raise UserError(
                f"Документ {format_document_id(missing[0])} не найден — "
                "список документов: docreader list"
            )
        chosen: list[str] = []
        skipped: list[SkippedDocument] = []
        for seq in dict.fromkeys(seqs):
            row = by_seq[seq]
            if available(row):
                chosen.append(row.id)
            elif not parsed(row):
                skipped.append(
                    SkippedDocument(row.id, f"не разобран — выполните docreader parse {row.id}")
                )
            else:
                skipped.append(
                    SkippedDocument(row.id, f"разбор устарел — выполните docreader parse {row.id}")
                )
        return chosen, skipped
    ready = [row.id for row in rows if available(row)]
    if all_documents:
        return ready, []
    due = {
        doc_id
        for (doc_id,) in conn.execute(
            "SELECT document_id FROM stage_status WHERE stage = %s AND state = ANY(%s)",
            (stage, [State.PENDING, State.FAILED]),
        )
    }
    if also_due is not None:
        due |= {doc_id for (doc_id,) in conn.execute(also_due)}
    if also_due_ids is not None:
        due |= set(also_due_ids)
    # every document has a stage_status row per stage from intake (create_pending)
    return narrow_to([doc_id for doc_id in ready if doc_id in due], only), []
