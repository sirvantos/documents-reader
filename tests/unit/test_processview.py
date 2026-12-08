"""`processview.build_job_view`: progress and summary of the screen (feature 12g, T006).

data-model.md «JobView»; research R-6. The words are those of `docreader process`
(`render.render_process_progress`, `render.render_process_summary`, FR-013).
"""

from __future__ import annotations

from typing import Any

from docreader import pipeline, processview, render
from docreader.pipeline import (
    DocumentStarted,
    IntakeDone,
    Outcome,
    ServicesChecked,
    StageFinished,
    StageStarted,
)
from docreader.processview import build_job_view
from docreader.screenjob import JobSnapshot, JobState
from docreader.stages import Stage


def result(**kwargs: Any) -> pipeline.ProcessResult:
    values: dict[str, Any] = {
        "intake": None, "unknown_ids": (), "services": ServicesChecked((), ()),
        "stage_runs": {Stage.READING: 2}, "documents": (), "outcome": Outcome.DONE,
        "stop": None, "seconds": 61.0,
    }
    values.update(kwargs)
    return pipeline.ProcessResult(**values)


INTAKE = IntakeDone(run_id=1, added=2, existing=0, rejected={"формат не поддерживается": 1},
                    report_path="/data/reports/intake-1.json", interrupted=False)
EVENTS: tuple[pipeline.ProcessEvent, ...] = (
    INTAKE,
    ServicesChecked(needed=("языковая модель",), problems=()),
    StageStarted(Stage.READING, 2, 6, 2),
    DocumentStarted(Stage.READING, "D-0001", 1, 2),
    DocumentStarted(Stage.READING, "D-0002", 2, 2),
    StageFinished(Stage.READING, 2, {"done": 2}, None, False),
    StageStarted(Stage.STRUCTURE, 3, 6, 2),
    DocumentStarted(Stage.STRUCTURE, "D-0001", 1, 2),
)


def expected_progress(events: tuple[pipeline.ProcessEvent, ...]) -> tuple[str, ...]:
    lines = [render.render_process_progress(e) for e in events]
    return tuple(line for line in lines if line is not None)


def test_idle() -> None:
    view = build_job_view(JobSnapshot())
    assert view.status == "Обработки нет"
    assert view.progress == () and view.summary == "" and view.rejected == ()
    assert view.running is False


def test_running_names_the_stage_and_lists_progress() -> None:
    view = build_job_view(JobSnapshot(state=JobState.RUNNING, events=EVENTS))
    assert view.status == "Идёт обработка: этап 3 из 6 — Структура"
    assert view.progress == expected_progress(EVENTS)
    assert view.summary == ""
    assert view.running is True


def test_running_before_the_first_stage() -> None:
    view = build_job_view(JobSnapshot(state=JobState.RUNNING, events=(INTAKE,)))
    assert view.status == "Идёт обработка"
    assert view.running is True


def test_progress_keeps_the_last_twenty_lines() -> None:
    many = tuple(DocumentStarted(Stage.READING, f"D-{n:04d}", n, 30) for n in range(1, 31))
    view = build_job_view(JobSnapshot(state=JobState.RUNNING, events=many))
    assert len(view.progress) == processview.PROGRESS_LINES == 20
    assert view.progress == expected_progress(many)[-20:]


def test_stopping() -> None:
    view = build_job_view(
        JobSnapshot(state=JobState.STOPPING, events=EVENTS, stop_requested=True)
    )
    assert view.status == "Останавливается после текущего документа…"
    assert view.running is True


def test_finished_shows_the_summary_of_process() -> None:
    done = result(intake=INTAKE)
    view = build_job_view(JobSnapshot(state=JobState.FINISHED, events=EVENTS, result=done))
    assert view.status == "Обработка закончена"
    assert view.summary == render.render_process_summary(done)
    assert view.running is False


def test_finished_after_a_stop() -> None:
    stopped = result(outcome=Outcome.INTERRUPTED, stop_requested=True,
                     stop_stage=Stage.STRUCTURE)
    view = build_job_view(JobSnapshot(state=JobState.FINISHED, result=stopped,
                                      stop_requested=True))
    assert view.status == "Остановлено"
    assert view.summary == render.render_process_summary(stopped)


def test_finished_with_services_unavailable_or_nothing_to_do() -> None:
    for outcome in (Outcome.SERVICES_UNAVAILABLE, Outcome.NOTHING_TO_DO):
        done = result(outcome=outcome, stage_runs={})
        view = build_job_view(JobSnapshot(state=JobState.FINISHED, result=done))
        assert view.status == "Обработка закончена"
        assert view.summary == render.render_process_summary(done)


def test_refused_and_failed_show_the_message() -> None:
    for state in (JobState.REFUSED, JobState.FAILED):
        view = build_job_view(JobSnapshot(state=state, message="Обработка уже идёт…"))
        assert view.status == "Обработка уже идёт…"
        assert view.running is False
        assert view.summary == ""


def test_rejected_files_one_line_each() -> None:
    snap = JobSnapshot(
        state=JobState.FINISHED, result=result(intake=INTAKE),
        rejected_files=(("notes.txt", "формат не поддерживается"),
                        ("Договор 2.pdf", "уже в реестре")),
    )
    view = build_job_view(snap)
    assert view.rejected == (
        "notes.txt — формат не поддерживается",
        "Договор 2.pdf — уже в реестре",
    )


def test_no_upload_path_in_any_field() -> None:
    snap = JobSnapshot(
        state=JobState.FINISHED, events=EVENTS, result=result(intake=INTAKE),
        rejected_files=(("notes.txt", "формат не поддерживается"),),
    )
    view = build_job_view(snap)
    text = "\n".join([view.status, *view.progress, view.summary, *view.rejected])
    assert "screen/tmp" not in text
