"""Processing started from the screen, in a thread of the screen process (feature 12g).

One `ProcessJob` per screen process: it runs `pipeline.process` — the function of the
`process` command, with its own order of stages, its own lock and its own checks of the
services — in a daemon thread with a connection of its own (research R-1). Every tab of the
browser reads the same `snapshot()`; closing a tab does not touch the thread (FR-009).

The copies of the files chosen in the browser live in the temporary folder of the screen
inside the data folder (12a) and are deleted right after intake and again whatever the
outcome (FR-002, research R-3). Nothing here holds or shows contract text: events, the
result and the names of files rejected at intake only (FR-013).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from docreader import db, pipeline
from docreader.config import Settings
from docreader.errors import DocreaderError

BUSY_HERE = "Обработка уже идёт — дождитесь её окончания или остановите"
UPLOAD_NOTE = "загружен с экрана"
UPLOAD_SOURCE = "загружен с экрана: "  # + the file name; the temp copy is gone after intake
STOPPING_ON_EXIT = (
    "Обработка останавливается после текущего документа — подождите; "
    "повторный Ctrl+C — выйти сразу"
)


def failed_text(exc: BaseException) -> str:
    """The text of an unexpected error: its type only — its message may hold contract text."""
    return (
        f"Ошибка программы при обработке ({type(exc).__name__}) — запустите обработку снова; "
        "если повторится, запустите docreader process в терминале"
    )


class JobState(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    STOPPING = "stopping"
    FINISHED = "finished"
    REFUSED = "refused"
    FAILED = "failed"


ACTIVE = (JobState.RUNNING, JobState.STOPPING)


@dataclass(frozen=True)
class JobSnapshot:
    state: JobState = JobState.IDLE
    events: tuple[pipeline.ProcessEvent, ...] = ()
    result: pipeline.ProcessResult | None = None
    message: str | None = None
    stage_version: int = 0
    started_at: float | None = None
    stop_requested: bool = False
    rejected_files: tuple[tuple[str, str], ...] = ()

    @property
    def running(self) -> bool:
        return self.state in ACTIVE


ProcessFn = Callable[..., pipeline.ProcessResult]
Connect = Callable[[Settings], Any]


def delete_uploads(paths: Sequence[Path]) -> None:
    """Delete the copies and the folders Gradio made for them, once they are empty."""
    for path in paths:
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()  # Gradio keeps each upload in a folder of its own (R-3)
        except OSError:  # noqa: DR302 — folder not empty or already gone: nothing left to clean
            pass


def upload_request(uploads: Sequence[Path]) -> pipeline.ProcessRequest:
    """The request for files chosen in the browser: their copies, with the intake note."""
    return pipeline.ProcessRequest(
        paths=tuple(uploads), note=UPLOAD_NOTE, source_prefix=UPLOAD_SOURCE
    )


REPORT_UNREADABLE = "отчёт приёма не читается"  # name of the pair shown as «<it>: <file>»


def rejected_from_report(report_path: str) -> tuple[tuple[str, str], ...]:
    """(file name, reason) of the files rejected at intake; base names only, no paths.

    An unreadable or missing report gives one pair (REPORT_UNREADABLE, report base name).
    """
    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
        return tuple(
            (Path(entry["path"]).name, str(entry.get("reason") or ""))
            for entry in report.get("files", [])
            if entry.get("status") == "rejected"
        )
    except (OSError, ValueError, AttributeError, KeyError, TypeError):  # not a report's shape
        return ((REPORT_UNREADABLE, Path(report_path).name),)


@dataclass
class ProcessJob:
    """The one processing of the screen; data-model.md «ProcessJob»."""

    settings: Settings
    process_fn: ProcessFn = pipeline.process
    connect: Connect = db.connect
    _snap: JobSnapshot = field(default_factory=JobSnapshot, init=False)
    _uploads: tuple[Path, ...] = field(default=(), init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)

    @property
    def running(self) -> bool:
        return self.snapshot().running

    def snapshot(self) -> JobSnapshot:
        with self._lock:
            return self._snap

    def start(
        self, request: pipeline.ProcessRequest, uploads: Sequence[Path] = ()
    ) -> str | None:
        """Start the processing; the text of a refusal, or None when it started."""
        with self._lock:
            refused = self._snap.state in ACTIVE
            if not refused:
                self._stop.clear()
                self._uploads = tuple(uploads)
                self._snap = JobSnapshot(
                    state=JobState.RUNNING,
                    stage_version=self._snap.stage_version,
                    started_at=time.monotonic(),
                )
                self._thread = threading.Thread(
                    target=self._run, args=(request,), name="docreader-process", daemon=True
                )
        if refused:
            delete_uploads(list(uploads))
            return BUSY_HERE
        assert self._thread is not None
        self._thread.start()
        return None

    def request_stop(self) -> bool:
        """Ask the processing to stop after the current document; False — nothing runs."""
        with self._lock:
            if self._snap.state is not JobState.RUNNING:
                return self._snap.state is JobState.STOPPING
            self._stop.set()
            self._update(state=JobState.STOPPING, stop_requested=True)
            return True

    def join(self, timeout: float | None = None) -> bool:
        """Wait for the thread; True when it has ended (or never started)."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    # --- the thread ----------------------------------------------------------------------

    def _update(self, **changes: Any) -> None:
        """Replace the snapshot; the caller holds the lock."""
        values = {name: getattr(self._snap, name) for name in JobSnapshot.__dataclass_fields__}
        values.update(changes)
        self._snap = JobSnapshot(**values)

    def _on_event(self, event: pipeline.ProcessEvent) -> None:
        rejected: tuple[tuple[str, str], ...] | None = None
        if isinstance(event, pipeline.IntakeDone):
            self._drop_uploads()
            rejected = rejected_from_report(event.report_path)
        with self._lock:
            changes: dict[str, Any] = {"events": (*self._snap.events, event)}
            if isinstance(event, pipeline.IntakeDone | pipeline.StageFinished):
                changes["stage_version"] = self._snap.stage_version + 1
            if rejected is not None:
                changes["rejected_files"] = rejected
            self._update(**changes)

    def _drop_uploads(self) -> None:
        with self._lock:
            uploads, self._uploads = self._uploads, ()
        delete_uploads(uploads)

    def _run(self, request: pipeline.ProcessRequest) -> None:
        final: dict[str, Any]
        conn = None
        try:
            conn = self.connect(self.settings)
            result = self.process_fn(
                conn, self.settings, request, self._on_event, should_stop=self._stop.is_set
            )
            final = {"state": JobState.FINISHED, "result": result}
        except DocreaderError as exc:  # «Обработка уже идёт», a path, the database
            final = {"state": JobState.REFUSED, "message": str(exc)}
        # Broad on purpose: the thread must always end with a state, even on KeyboardInterrupt
        # or SystemExit; otherwise the screen would show «running» for ever.
        except BaseException as exc:
            final = {"state": JobState.FAILED, "message": failed_text(exc)}
        finally:
            self._drop_uploads()
            if conn is not None:
                conn.close()
        with self._lock:
            self._update(**final, stage_version=self._snap.stage_version + 1)


def stop_on_exit(jobs: Iterable[ProcessJob], write: Callable[[str], None]) -> None:
    """Ctrl+C of `docreader ui`: stop the running jobs after their document and wait (R-8).

    One line is written when any job runs; a second Ctrl+C interrupts the wait and the
    process ends at once (the run stays unfinished, as after a crashed command).
    """
    running = [job for job in jobs if job.request_stop()]
    if not running:
        return
    write(STOPPING_ON_EXIT)
    for job in running:
        job.join()
