"""`screenjob.ProcessJob`: processing of the screen in a thread (feature 12g, T004).

data-model.md «ProcessJob»; research R-1, R-3, R-4. The process function is a fake here:
it records the call, emits the events it is given and waits on a gate the test opens.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from docreader import pipeline, screenjob
from docreader.errors import UserError
from docreader.pipeline import IntakeDone, Outcome, ProcessRequest, ServicesChecked, StageFinished
from docreader.screenjob import JobState, ProcessJob
from docreader.stages import Stage


class FakeConn:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def result(**kwargs: Any) -> pipeline.ProcessResult:
    values: dict[str, Any] = {
        "intake": None, "unknown_ids": (), "services": ServicesChecked((), ()),
        "stage_runs": {}, "documents": (), "outcome": Outcome.DONE, "stop": None,
        "seconds": 1.0,
    }
    values.update(kwargs)
    return pipeline.ProcessResult(**values)


class FakeProcess:
    """A process function: emits `events`, then waits for `gate`, then returns or raises."""

    def __init__(self, events: list[pipeline.ProcessEvent] | None = None,
                 raises: BaseException | None = None) -> None:
        self.events = events or []
        self.raises = raises
        self.gate = threading.Event()
        self.started = threading.Event()
        self.calls: list[ProcessRequest] = []
        self.should_stop: Callable[[], bool] | None = None
        self.seen_uploads: list[bool] = []

    def __call__(self, conn, settings, request, on_event=None, should_stop=None):  # type: ignore[no-untyped-def]
        self.calls.append(request)
        self.should_stop = should_stop
        for event in self.events:
            assert on_event is not None
            on_event(event)
            self.seen_uploads.append(any(Path(p).exists() for p in request.paths))
        self.started.set()
        assert self.gate.wait(5)
        if self.raises is not None:
            raise self.raises
        stopped = should_stop is not None and should_stop()
        return result(outcome=Outcome.INTERRUPTED if stopped else Outcome.DONE,
                      stop_requested=stopped)


@pytest.fixture
def uploads(tmp_path: Path) -> list[Path]:
    made = []
    for n, name in enumerate(["Договор 1.pdf", "notes.txt"]):
        folder = tmp_path / "screen-tmp" / f"hash{n}"
        folder.mkdir(parents=True)
        path = folder / name
        path.write_bytes(b"%PDF-1.4 test")
        made.append(path)
    return made


def report_file(tmp_path: Path, uploads: list[Path]) -> Path:
    path = tmp_path / "intake-1.json"
    path.write_text(json.dumps({"run_id": 1, "interrupted": False, "files": [
        {"path": str(uploads[0]), "status": "added", "document_id": "D-0001"},
        {"path": str(uploads[1]), "status": "rejected", "reason_code": "unsupported",
         "reason": "формат не поддерживается"},
    ]}), encoding="utf-8")
    return path


def intake_event(report: Path) -> IntakeDone:
    return IntakeDone(run_id=1, added=1, existing=0,
                      rejected={"формат не поддерживается": 1},
                      report_path=str(report), interrupted=False)


def make_job(fake: FakeProcess, conns: list[FakeConn] | None = None) -> ProcessJob:
    made = conns if conns is not None else []

    def connect(settings):  # type: ignore[no-untyped-def]
        conn = FakeConn()
        made.append(conn)
        return conn

    return ProcessJob(settings=object(), process_fn=fake, connect=connect)  # type: ignore[arg-type]


def finish(job: ProcessJob, fake: FakeProcess) -> None:
    fake.gate.set()
    assert job.join(5)


def test_idle_before_any_start() -> None:
    job = make_job(FakeProcess())
    snap = job.snapshot()
    assert snap.state is JobState.IDLE
    assert snap.events == () and snap.result is None and snap.stage_version == 0


def test_start_runs_the_request_in_a_thread() -> None:
    fake = FakeProcess()
    job = make_job(fake)

    assert job.start(ProcessRequest(ids=("D-0001",))) is None
    assert fake.started.wait(5)
    assert job.snapshot().state is JobState.RUNNING
    assert job.running

    finish(job, fake)
    snap = job.snapshot()
    assert snap.state is JobState.FINISHED
    assert snap.result is not None and snap.result.outcome is Outcome.DONE
    assert fake.calls == [ProcessRequest(ids=("D-0001",))]
    assert not job.running


def test_second_start_while_running_is_refused() -> None:
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    assert fake.started.wait(5)

    refusal = job.start(ProcessRequest(ids=("D-0002",)))

    assert refusal == screenjob.BUSY_HERE
    assert refusal == "Обработка уже идёт — дождитесь её окончания или остановите"
    assert job.snapshot().state is JobState.RUNNING
    finish(job, fake)
    assert len(fake.calls) == 1


def test_refused_second_start_deletes_its_uploads(uploads) -> None:  # type: ignore[no-untyped-def]
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    assert fake.started.wait(5)

    job.start(ProcessRequest(paths=tuple(uploads)), uploads=uploads)

    assert not any(p.exists() for p in uploads)
    finish(job, fake)


def test_start_again_after_the_end() -> None:
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    finish(job, fake)

    fake2 = FakeProcess()
    job.process_fn = fake2
    assert job.start(ProcessRequest()) is None
    finish(job, fake2)
    assert job.snapshot().state is JobState.FINISHED


def test_request_stop_sets_stopping_and_should_stop() -> None:
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    assert fake.started.wait(5)
    assert fake.should_stop is not None and fake.should_stop() is False

    assert job.request_stop() is True
    snap = job.snapshot()
    assert snap.state is JobState.STOPPING and snap.stop_requested
    assert job.running
    assert fake.should_stop() is True

    finish(job, fake)
    final = job.snapshot()
    assert final.state is JobState.FINISHED
    assert final.result is not None and final.result.stop_requested


def test_request_stop_without_a_job_does_nothing() -> None:
    job = make_job(FakeProcess())
    assert job.request_stop() is False
    assert job.snapshot().state is JobState.IDLE


def test_user_error_is_a_refusal_with_its_text() -> None:
    fake = FakeProcess(raises=UserError(pipeline.BUSY))
    job = make_job(fake)
    job.start(ProcessRequest())
    finish(job, fake)

    snap = job.snapshot()
    assert snap.state is JobState.REFUSED
    assert snap.message == pipeline.BUSY


def test_other_exception_is_failed_without_its_message() -> None:
    fake = FakeProcess(raises=RuntimeError("текст договора из исключения"))
    job = make_job(fake)
    job.start(ProcessRequest())
    finish(job, fake)

    snap = job.snapshot()
    assert snap.state is JobState.FAILED
    assert snap.message is not None
    assert "RuntimeError" in snap.message
    assert "текст договора" not in snap.message
    assert snap.message == screenjob.failed_text(RuntimeError("x"))


def test_uploads_deleted_after_intake(tmp_path, uploads) -> None:  # type: ignore[no-untyped-def]
    report = report_file(tmp_path, uploads)
    fake = FakeProcess(events=[intake_event(report)])
    job = make_job(fake)

    job.start(ProcessRequest(paths=tuple(uploads)), uploads=uploads)
    assert fake.started.wait(5)

    assert fake.seen_uploads == [False]  # deleted on the IntakeDone event itself
    assert not any(p.parent.exists() for p in uploads)  # the empty hash folders too
    finish(job, fake)


@pytest.mark.parametrize("raises", [None, UserError(pipeline.BUSY), RuntimeError("x")])
def test_uploads_deleted_in_every_outcome(uploads, raises) -> None:  # type: ignore[no-untyped-def]
    fake = FakeProcess(raises=raises)  # no IntakeDone: refused or failed before intake
    job = make_job(fake)
    job.start(ProcessRequest(paths=tuple(uploads)), uploads=uploads)
    finish(job, fake)

    assert not any(p.exists() for p in uploads)


def test_rejected_files_by_name_from_the_report(tmp_path, uploads) -> None:  # type: ignore[no-untyped-def]
    report = report_file(tmp_path, uploads)
    fake = FakeProcess(events=[intake_event(report)])
    job = make_job(fake)
    job.start(ProcessRequest(paths=tuple(uploads)), uploads=uploads)
    finish(job, fake)

    snap = job.snapshot()
    assert snap.rejected_files == (("notes.txt", "формат не поддерживается"),)


def test_stage_version_grows_on_intake_stage_end_and_finish(tmp_path, uploads) -> None:  # type: ignore[no-untyped-def]
    report = report_file(tmp_path, uploads)
    events: list[pipeline.ProcessEvent] = [
        intake_event(report),
        StageFinished(Stage.READING, 2, {"done": 1}, None, False),
    ]
    fake = FakeProcess(events=events)
    job = make_job(fake)
    job.start(ProcessRequest(paths=tuple(uploads)), uploads=uploads)
    assert fake.started.wait(5)
    assert job.snapshot().stage_version == 2
    assert job.snapshot().events == tuple(events)

    finish(job, fake)
    assert job.snapshot().stage_version == 3


def test_connection_closed_when_the_thread_ends() -> None:
    conns: list[FakeConn] = []
    fake = FakeProcess(raises=RuntimeError("x"))
    job = make_job(fake, conns)
    job.start(ProcessRequest())
    finish(job, fake)

    assert len(conns) == 1 and conns[0].closed


def test_a_new_start_clears_the_previous_run() -> None:
    fake = FakeProcess(raises=UserError("отказ"))
    job = make_job(fake)
    job.start(ProcessRequest())
    finish(job, fake)

    fake2 = FakeProcess()
    job.process_fn = fake2
    job.start(ProcessRequest())
    snap = job.snapshot()
    assert snap.message is None and snap.result is None and not snap.stop_requested
    assert snap.events == () and snap.rejected_files == ()
    finish(job, fake2)


# --- T012: Ctrl+C of `docreader ui` with a running job (research R-8) ---------------------


def test_stop_on_exit_waits_for_a_running_job() -> None:
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    assert fake.started.wait(5)
    lines: list[str] = []

    def write(line: str) -> None:
        lines.append(line)
        fake.gate.set()  # the thread ends after the line is printed

    screenjob.stop_on_exit([job], write)

    assert lines == [screenjob.STOPPING_ON_EXIT]
    assert screenjob.STOPPING_ON_EXIT == (
        "Обработка останавливается после текущего документа — подождите; "
        "повторный Ctrl+C — выйти сразу"
    )
    assert fake.should_stop is not None and fake.should_stop() is True
    snap = job.snapshot()
    assert snap.state is JobState.FINISHED and not job.running


def test_stop_on_exit_without_a_running_job_prints_nothing() -> None:
    fake = FakeProcess()
    job = make_job(fake)
    job.start(ProcessRequest())
    finish(job, fake)
    lines: list[str] = []

    screenjob.stop_on_exit([job, make_job(FakeProcess())], lines.append)

    assert lines == []
