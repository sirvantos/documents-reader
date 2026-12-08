"""`pipeline.process(should_stop=…)`: the stop button of the screen (feature 12g, T002).

research.md R-2: before each document of each stage and once after intake the function asks
`should_stop()`; on True it stops as on Ctrl+C — the documents before are kept, the current
one is not started, the run of the stage is closed, the lock is free. Synthetic contracts
and the fakes of feature 14 only.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from docreader import pipeline, render
from docreader.config import load_settings
from docreader.pipeline import DocumentStarted, Outcome, ProcessRequest
from docreader.stages import Stage
from tests.integration.process_fixtures import install_fakes, make_folder
from tests.integration.test_process import cell, runs_of
from tests.integration.test_process_lock import lock_is_free

DOCS = ["D-0001", "D-0002"]


@pytest.fixture
def folder(cli, tmp_path, use_engine, use_model, use_embedder):
    """Two digital contracts (no scans: the first stage with work is reading)."""
    made = make_folder(tmp_path, scans=0, digital=2)
    install_fakes(use_engine, use_model, use_embedder, documents=2)
    return made


def stop_before(
    stage: Stage, number: int
) -> tuple[Callable[[], bool], Callable[[pipeline.ProcessEvent], None]]:
    """`should_stop` that turns True once the `number`-th document of `stage` is announced.

    The event comes before `should_stop` is asked for that document (R-2), so the stop
    falls exactly before it.
    """
    seen: dict[str, bool] = {"stop": False}

    def on_event(event: pipeline.ProcessEvent) -> None:
        if isinstance(event, DocumentStarted) and event.stage is stage and event.number == number:
            seen["stop"] = True

    return (lambda: seen["stop"]), on_event


def run(db, request: ProcessRequest, **kwargs) -> pipeline.ProcessResult:  # type: ignore[no-untyped-def]
    return pipeline.process(db, load_settings(), request, **kwargs)


def test_stop_before_a_document_keeps_the_ones_before(folder, db, database_url) -> None:  # type: ignore[no-untyped-def]
    should_stop, on_event = stop_before(Stage.EXTRACTION, 2)

    result = run(db, ProcessRequest(paths=(folder,)), on_event=on_event, should_stop=should_stop)

    assert result.outcome is Outcome.INTERRUPTED
    assert result.stop_requested is True
    assert result.stop_stage is Stage.EXTRACTION
    (extraction_run,) = runs_of(db, "extraction")
    finished = db.execute("SELECT finished_at FROM run WHERE id = %s", (extraction_run,))
    assert finished.fetchone()[0] is not None
    assert cell(db, "D-0001", "extraction")[0] == "done"
    assert cell(db, "D-0002", "extraction")[0] == "pending"  # not started
    assert runs_of(db, "checks") == [] and runs_of(db, "indexing") == []
    assert lock_is_free(database_url)


def test_stop_in_the_first_document_of_a_stage(folder, db) -> None:  # type: ignore[no-untyped-def]
    should_stop, on_event = stop_before(Stage.STRUCTURE, 1)

    result = run(db, ProcessRequest(paths=(folder,)), on_event=on_event, should_stop=should_stop)

    assert result.stop_requested and result.stop_stage is Stage.STRUCTURE
    assert all(cell(db, doc, "reading")[0] == "done" for doc in DOCS)
    assert all(cell(db, doc, "structure")[0] == "pending" for doc in DOCS)
    open_runs = db.execute("SELECT id FROM run WHERE finished_at IS NULL").fetchall()
    assert open_runs == []


def test_stop_right_after_intake(folder, db) -> None:  # type: ignore[no-untyped-def]
    result = run(db, ProcessRequest(paths=(folder,)), should_stop=lambda: True)

    assert result.outcome is Outcome.INTERRUPTED
    assert result.stop_requested is True
    assert result.stop_stage is None  # after intake, before any stage
    assert result.intake is not None and result.intake.added == 2
    assert result.stage_runs == {}
    assert runs_of(db, "reading") == []


def test_resume_after_a_stop_does_no_work_twice(folder, db) -> None:  # type: ignore[no-untyped-def]
    should_stop, on_event = stop_before(Stage.EXTRACTION, 2)
    run(db, ProcessRequest(paths=(folder,)), on_event=on_event, should_stop=should_stop)
    early = {stage: runs_of(db, stage) for stage in ("reading", "structure")}
    first_extraction = cell(db, "D-0001", "extraction")[2]

    resumed = run(db, ProcessRequest())

    assert resumed.outcome is Outcome.DONE
    assert resumed.stop_requested is False
    assert {stage: runs_of(db, stage) for stage in early} == early  # SC-003
    assert cell(db, "D-0001", "extraction")[2] == first_extraction
    assert all(cell(db, doc, "indexing")[0] == "done" for doc in DOCS)


def test_should_stop_false_changes_nothing(folder, db) -> None:  # type: ignore[no-untyped-def]
    result = run(db, ProcessRequest(paths=(folder,)), should_stop=lambda: False)

    assert result.outcome is Outcome.DONE
    assert result.stop_requested is False and result.stop_stage is None
    assert all(cell(db, doc, "indexing")[0] == "done" for doc in DOCS)


def test_summary_names_the_stage_of_the_stop(folder, db) -> None:  # type: ignore[no-untyped-def]
    should_stop, on_event = stop_before(Stage.EXTRACTION, 2)
    result = run(db, ProcessRequest(paths=(folder,)), on_event=on_event, should_stop=should_stop)

    assert "Остановлено по запросу на этапе «Извлечение»" in render.render_process_summary(result)


def test_summary_of_a_stop_after_intake(folder, db) -> None:  # type: ignore[no-untyped-def]
    result = run(db, ProcessRequest(paths=(folder,)), should_stop=lambda: True)

    assert "Остановлено по запросу после приёма" in render.render_process_summary(result)


def test_note_of_the_request_goes_to_intake(folder, db) -> None:  # type: ignore[no-untyped-def]
    run(db, ProcessRequest(paths=(folder,), note="загружен с экрана"), should_stop=lambda: True)

    notes = {note for (note,) in db.execute("SELECT note FROM document")}
    assert notes == {"загружен с экрана"}
