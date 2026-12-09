"""F-015 (feature 15): one choice of documents for the stages after parsing.

`stages.select_parsed_documents` replaces the copies in `extraction.py` and `indexing.py`;
`stages.check_selection` replaces the checks repeated at the top of `parse`, `extract`
and `index`; `stages.SkippedDocument` is the one record of a skipped document. Written
by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import pytest

from docreader import extraction, indexing, parsing, stages
from docreader.errors import UserError
from docreader.stages import (
    SkippedDocument,
    Stage,
    State,
    check_selection,
    select_parsed_documents,
)
from tests.integration.test_index_store import docs  # noqa: F401 — the fixture
from tests.integration.test_read import add_files
from tests.synthetic import make_pdfs as mk

STAGES = [Stage.EXTRACTION, Stage.INDEXING]


def _seq(doc: str) -> int:
    return int(doc.split("-")[1])


def _set(db, doc: str, stage: Stage, state: State) -> None:
    # failed and needs_review need a reason (CHECK stage_status_reason_required)
    reason = "x" if state in (State.FAILED, State.NEEDS_REVIEW) else None
    db.execute(
        "UPDATE stage_status SET state = %s, reason = %s WHERE document_id = %s AND stage = %s",
        (state, reason, doc, stage),
    )


# --- one record of a skipped document ---------------------------------------------------


def test_one_skipped_document_class() -> None:
    assert extraction.SkippedDocument is stages.SkippedDocument
    assert indexing.SkippedDocument is stages.SkippedDocument
    assert parsing.SkippedDocument is stages.SkippedDocument


# --- check_selection ----------------------------------------------------------------------


def test_all_with_numbers_is_a_user_error() -> None:
    with pytest.raises(UserError, match="Нельзя указать --all вместе с идентификаторами"):
        check_selection([1], True, None)


def test_only_with_an_explicit_selection_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="only cannot be combined"):
        check_selection([1], False, ["D-0001"])
    with pytest.raises(ValueError, match="only cannot be combined"):
        check_selection(None, True, ["D-0001"])


def test_a_plain_selection_passes() -> None:
    check_selection(None, False, None)
    check_selection([1, 2], False, None)
    check_selection(None, True, None)
    check_selection(None, False, ["D-0001"])


# --- select_parsed_documents --------------------------------------------------------------


@pytest.mark.parametrize("stage", STAGES)
def test_default_takes_pending_and_failed_of_the_stage(db, docs, stage: Stage) -> None:  # noqa: F811
    first, second = docs
    assert select_parsed_documents(db, None, False, stage=stage) == ([first, second], [])
    _set(db, first, stage, State.DONE)
    assert select_parsed_documents(db, None, False, stage=stage) == ([second], [])
    _set(db, first, stage, State.FAILED)
    assert select_parsed_documents(db, None, False, stage=stage) == ([first, second], [])
    _set(db, first, stage, State.NEEDS_REVIEW)
    assert select_parsed_documents(db, None, False, stage=stage) == ([second], [])


@pytest.mark.parametrize("stage", STAGES)
def test_other_stages_do_not_count(db, docs, stage: Stage) -> None:  # noqa: F811
    first, second = docs
    other = Stage.INDEXING if stage is Stage.EXTRACTION else Stage.EXTRACTION
    _set(db, first, other, State.DONE)
    assert select_parsed_documents(db, None, False, stage=stage) == ([first, second], [])


@pytest.mark.parametrize("stage", STAGES)
def test_all_takes_every_available_document(db, docs, stage: Stage) -> None:  # noqa: F811
    for doc in docs:
        _set(db, doc, stage, State.DONE)
    assert select_parsed_documents(db, None, True, stage=stage) == (docs, [])


@pytest.mark.parametrize("stage", STAGES)
def test_only_narrows_the_default(db, docs, stage: Stage) -> None:  # noqa: F811
    _, second = docs
    assert select_parsed_documents(db, None, False, [second], stage=stage) == ([second], [])


def test_also_due_adds_documents_of_the_stage(db, docs) -> None:  # noqa: F811
    _, second = docs
    for doc in docs:
        _set(db, doc, Stage.INDEXING, State.DONE)
    assert select_parsed_documents(db, None, False, stage=Stage.INDEXING) == ([], [])
    due_query = "SELECT id FROM document WHERE seq = " + str(_seq(second))
    chosen = select_parsed_documents(db, None, False, stage=Stage.INDEXING, also_due=due_query)
    assert chosen == ([second], [])


@pytest.mark.parametrize("stage", STAGES)
def test_named_documents_in_order_with_skip_reasons(cli, db, docs, tmp_path, stage) -> None:  # noqa: F811
    first, second = docs
    (third,) = add_files(cli, tmp_path / "more", [mk.make_structured_contract])
    assert cli("read", third).exit_code == 0  # read, not parsed
    seqs = [_seq(second), _seq(third), _seq(first), _seq(second)]
    chosen, skipped = select_parsed_documents(db, seqs, False, stage=stage)
    assert chosen == [second, first]  # in the given order, each once
    assert skipped == [SkippedDocument(third, f"не разобран — выполните docreader parse {third}")]

    db.execute("UPDATE document_text SET text_sha256 = %s WHERE document_id = %s",
               ("b" * 64, first))
    chosen, skipped = select_parsed_documents(db, [_seq(first)], False, stage=stage)
    assert chosen == []
    assert skipped == [
        SkippedDocument(first, f"разбор устарел — выполните docreader parse {first}")
    ]


@pytest.mark.parametrize("stage", STAGES)
def test_parsed_without_clauses_is_not_parsed(db, docs, stage: Stage) -> None:  # noqa: F811
    # Before feature 15 `extract` called this «разбор устарел» and `index` «не разобран»;
    # the one rule says «не разобран»: there is nothing stale to parse again.
    first, _ = docs
    db.execute("DELETE FROM clause WHERE document_id = %s", (first,))
    chosen, skipped = select_parsed_documents(db, [_seq(first)], False, stage=stage)
    assert chosen == []
    assert skipped == [SkippedDocument(first, f"не разобран — выполните docreader parse {first}")]


def test_unknown_document_is_a_user_error(db, docs) -> None:  # noqa: F811
    with pytest.raises(UserError, match="D-0099"):
        select_parsed_documents(db, [99], False, stage=Stage.EXTRACTION)
