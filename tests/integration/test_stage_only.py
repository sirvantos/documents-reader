"""`only`, `on_document` and the checks `label` of the six stage functions (feature 14, T003).

`only` narrows a stage's own default selection; it never adds a document the stage would
not take by itself (research R-2). `on_document` reports each chosen document before it
is written (R-10). The stage functions are called directly, as `pipeline` calls them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from docreader import checks, extraction, indexing, parsing, reading, recognition
from docreader.config import load_settings
from docreader.stages import Stage
from tests.integration.process_fixtures import install_fakes, make_folder

DOCS = ("D-0001", "D-0002", "D-0003")  # two digital contracts, then the scan

COMMANDS = {
    Stage.RECOGNITION: "recognize",
    Stage.READING: "read",
    Stage.STRUCTURE: "parse",
    Stage.EXTRACTION: "extract",
    Stage.CHECKS: "check",
    Stage.INDEXING: "index",
}


def call(stage: Stage, conn, settings, **kwargs: Any) -> Any:
    """The stage function of `stage` with its default selection plus `kwargs`."""
    if stage is Stage.RECOGNITION:
        return recognition.recognize_documents(conn, settings, None, **kwargs)
    if stage is Stage.READING:
        return reading.read_documents(conn, settings, None, **kwargs)
    if stage is Stage.STRUCTURE:
        return parsing.parse_documents(conn, settings, None, **kwargs)
    if stage is Stage.EXTRACTION:
        return extraction.extract_documents(conn, settings, None, **kwargs)
    if stage is Stage.CHECKS:
        return checks.run_checks(conn, settings, None, all_=False, again=False, **kwargs)
    return indexing.index_documents(conn, settings, None, **kwargs)


def run_id_of(result: Any) -> int | None:
    return result["run_id"] if isinstance(result, dict) else result.run_id


def stage_row(db, doc_id: str, stage: Stage) -> tuple:
    return db.execute(
        "SELECT state, run_id FROM stage_status WHERE document_id = %s AND stage = %s",
        (doc_id, stage),
    ).fetchone()


def runs_of(db, stage: Stage) -> int:
    return db.execute("SELECT count(*) FROM run WHERE stage = %s", (stage,)).fetchone()[0]


@pytest.fixture
def three(cli, db, tmp_path, use_engine, use_model, use_embedder):
    """Three documents added; `upto(stage)` runs the separate commands before `stage`."""
    folder = make_folder(tmp_path, scans=1, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=3)
    assert cli("add", folder).exit_code == 0

    def upto(stage: Stage, *, including: bool = False) -> None:
        for earlier, command in COMMANDS.items():
            if earlier is stage and not including:
                return
            result = cli(command)
            assert result.exit_code == 0, (command, result.stdout, result.stderr)
            if earlier is stage:
                return

    return upto


@pytest.mark.parametrize("stage", list(COMMANDS))
def test_only_narrows_the_default_selection(three, db, stage: Stage) -> None:
    three(stage)
    before = runs_of(db, stage)
    untouched = stage_row(db, "D-0002", stage)

    result = call(stage, db, load_settings(), only={"D-0001", "D-0003"})

    run_id = run_id_of(result)
    assert run_id is not None
    assert runs_of(db, stage) == before + 1
    for doc_id in ("D-0001", "D-0003"):
        state, row_run = stage_row(db, doc_id, stage)
        assert (state, row_run) != ("pending", None), doc_id
        assert row_run == run_id, doc_id
    assert stage_row(db, "D-0002", stage) == untouched


@pytest.mark.parametrize("stage", list(COMMANDS))
def test_on_document_reports_each_chosen_document_before_writing(
    three, db, stage: Stage
) -> None:
    three(stage)
    seen: list[tuple[str, int, int]] = []
    rows_at_call: list[tuple] = []

    def on_document(doc_id: str, number: int, total: int) -> None:
        seen.append((doc_id, number, total))
        rows_at_call.append(stage_row(db, doc_id, stage))

    call(stage, db, load_settings(), only={"D-0003", "D-0001"}, on_document=on_document)

    assert seen == [("D-0001", 1, 2), ("D-0003", 2, 2)]
    assert rows_at_call == [("pending", None), ("pending", None)]


@pytest.mark.parametrize("stage", list(COMMANDS))
def test_only_never_adds_a_document_the_stage_would_not_take(three, db, stage: Stage) -> None:
    three(stage, including=True)  # the stage is done for every document
    before = runs_of(db, stage)
    rows = {doc_id: stage_row(db, doc_id, stage) for doc_id in DOCS}

    result = call(stage, db, load_settings(), only=set(DOCS))

    assert run_id_of(result) is None
    assert runs_of(db, stage) == before
    assert {doc_id: stage_row(db, doc_id, stage) for doc_id in DOCS} == rows


@pytest.mark.parametrize("stage", list(COMMANDS))
def test_empty_only_runs_nothing(three, db, stage: Stage) -> None:
    three(stage)
    before = runs_of(db, stage)
    assert run_id_of(call(stage, db, load_settings(), only=set())) is None
    assert runs_of(db, stage) == before


def test_index_takes_a_document_parsed_again_as_by_default(three, cli, db) -> None:
    three(Stage.INDEXING, including=True)
    assert cli("parse", "D-0001").exit_code == 0  # passages now come from an older parse run

    result = indexing.index_documents(db, load_settings(), None, only={"D-0001", "D-0002"})

    assert [doc.document_id for doc in result.documents] == ["D-0001"]


ExplicitCall = Callable[[Any, Any], Any]
EXPLICIT: list[tuple[str, ExplicitCall]] = [
    ("recognize seqs", lambda c, s: recognition.recognize_documents(c, s, [1], only={"D-0001"})),
    ("recognize all", lambda c, s: recognition.recognize_documents(
        c, s, None, all_documents=True, only={"D-0001"})),
    ("read seqs", lambda c, s: reading.read_documents(c, s, [1], only={"D-0001"})),
    ("read all", lambda c, s: reading.read_documents(
        c, s, None, all_documents=True, only={"D-0001"})),
    ("parse seqs", lambda c, s: parsing.parse_documents(c, s, [1], only={"D-0001"})),
    ("parse all", lambda c, s: parsing.parse_documents(
        c, s, None, all_documents=True, only={"D-0001"})),
    ("extract seqs", lambda c, s: extraction.extract_documents(c, s, [1], only={"D-0001"})),
    ("extract all", lambda c, s: extraction.extract_documents(
        c, s, None, all_documents=True, only={"D-0001"})),
    ("check ids", lambda c, s: checks.run_checks(
        c, s, ["D-0001"], all_=False, again=False, only={"D-0001"})),
    ("check all", lambda c, s: checks.run_checks(
        c, s, None, all_=True, again=False, only={"D-0001"})),
    ("check again", lambda c, s: checks.run_checks(
        c, s, None, all_=False, again=True, only={"D-0001"})),
    ("index seqs", lambda c, s: indexing.index_documents(c, s, [1], only={"D-0001"})),
    ("index all", lambda c, s: indexing.index_documents(
        c, s, None, all_documents=True, only={"D-0001"})),
]


@pytest.mark.parametrize(("name", "explicit"), EXPLICIT, ids=[name for name, _ in EXPLICIT])
def test_only_with_an_explicit_selection_is_a_programming_error(
    three, db, name: str, explicit: ExplicitCall
) -> None:
    with pytest.raises(ValueError, match="only"):
        explicit(db, load_settings())


def test_checks_run_carries_the_label(three, db) -> None:
    three(Stage.CHECKS)
    report = checks.run_checks(db, load_settings(), None, all_=False, again=False, label="б4")
    assert report.run_id is not None
    label = db.execute("SELECT label FROM run WHERE id = %s", (report.run_id,)).fetchone()[0]
    assert label == "б4"
