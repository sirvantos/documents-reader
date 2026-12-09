"""What the «Приём» tab shows of the processing (feature 12g, data-model.md «JobView»).

Pure: a `screenjob.JobSnapshot` in, texts out. The words are those of `docreader process`
(`render.render_process_progress`, `render.render_process_summary`). Nothing here holds
contract text or the paths of the temporary copies.
"""

from __future__ import annotations

from dataclasses import dataclass

from docreader import pipeline, render
from docreader.screenjob import REPORT_UNREADABLE, JobSnapshot, JobState

PROGRESS_LINES = 20

IDLE = "Обработки нет"
RUNNING = "Идёт обработка"
STOPPING = "Останавливается после текущего документа…"
FINISHED = "Обработка закончена"
STOPPED = "Остановлено"


@dataclass(frozen=True)
class JobView:
    status: str
    progress: tuple[str, ...]
    summary: str
    rejected: tuple[str, ...]
    running: bool


def _running_status(snapshot: JobSnapshot) -> str:
    for event in reversed(snapshot.events):
        if isinstance(event, pipeline.StageStarted):
            name = render.stage_name(event.stage)
            return f"{RUNNING}: этап {event.number} из {event.total} — {name}"
    return RUNNING


def _status(snapshot: JobSnapshot) -> str:
    state = snapshot.state
    if state is JobState.RUNNING:
        return _running_status(snapshot)
    if state is JobState.STOPPING:
        return STOPPING
    if state is JobState.FINISHED:
        result = snapshot.result
        stopped = result.stop_requested if result is not None else snapshot.stop_requested
        return STOPPED if stopped else FINISHED
    if state in (JobState.REFUSED, JobState.FAILED):
        return snapshot.message or ""
    return IDLE


def _rejected_line(name: str, reason: str) -> str:
    if name == REPORT_UNREADABLE:
        return f"{name}: {reason}"
    return f"{name} — {reason}"


def build_job_view(snapshot: JobSnapshot) -> JobView:
    lines = (render.render_process_progress(event) for event in snapshot.events)
    progress = tuple(line for line in lines if line is not None)[-PROGRESS_LINES:]
    summary = ""
    if snapshot.state is JobState.FINISHED and snapshot.result is not None:
        summary = render.render_process_summary(snapshot.result)
    return JobView(
        status=_status(snapshot),
        progress=progress,
        summary=summary,
        rejected=tuple(_rejected_line(name, reason) for name, reason in snapshot.rejected_files),
        running=snapshot.running,
    )
