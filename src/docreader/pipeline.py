"""The processing command: intake and every stage in order (feature 14).

`process` calls the functions of the separate stage commands, stage after stage, each
once, narrowing their own default selection with `only` (research R-1–R-3). It has no
stage logic of its own. Everything it returns or reports holds ids, stage names,
states, counts, times and reasons only — never file names or contract text (R-11).
"""

from __future__ import annotations

import contextlib
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import psycopg

from docreader import (
    checks,
    db,
    embedding,
    extraction,
    indexing,
    intake,
    llm,
    ocr_engines,
    parsing,
    reading,
    recognition,
    registry,
)
from docreader.config import Settings
from docreader.errors import EnvironmentProblem, UserError
from docreader.guards import CHECK_TIMEOUT_S, ModelsForbidden
from docreader.ids import format_document_id, parse_document_id
from docreader.stages import STAGES, Stage, State

FINISHED_STATES = (State.DONE, State.NEEDS_REVIEW)


class Outcome(StrEnum):
    DONE = "done"
    NOTHING_TO_DO = "nothing_to_do"
    SERVICES_UNAVAILABLE = "services_unavailable"
    STOPPED = "stopped"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class ProcessRequest:
    """Paths to take in and registry ids; both empty — the whole registry."""

    paths: tuple[Path, ...] = ()
    ids: tuple[str, ...] = ()
    label: str | None = None
    note: str | None = None  # the intake note of the documents taken in (12g: from the screen)
    source_prefix: str | None = None  # 12g: the source is «<prefix><file name>», not a path


@dataclass(frozen=True)
class ServiceProblem:
    stage: Stage
    service: str
    message: str


# --- events (research R-10) ----------------------------------------------------------------


@dataclass(frozen=True)
class IntakeDone:
    run_id: int
    added: int
    existing: int
    rejected: dict[str, int]  # reason → number of files; never file names
    report_path: str
    interrupted: bool


@dataclass(frozen=True)
class ServicesChecked:
    needed: tuple[str, ...]
    problems: tuple[ServiceProblem, ...]
    forbidden: tuple[str, ...] = ()  # not checked: models do not run on this machine


@dataclass(frozen=True)
class StageStarted:
    stage: Stage
    number: int
    total: int
    documents: int


@dataclass(frozen=True)
class DocumentStarted:
    stage: Stage
    document_id: str
    number: int
    total: int


@dataclass(frozen=True)
class StageFinished:
    stage: Stage
    run_id: int | None
    counts: dict[str, int]
    stopped: str | None
    interrupted: bool


ProcessEvent = IntakeDone | ServicesChecked | StageStarted | DocumentStarted | StageFinished


# --- the result ----------------------------------------------------------------------------


@dataclass(frozen=True)
class StageCell:
    """One stage of one document after the command.

    `reason` is the stored reason as it may be shown (`shown_reason`); `blocked_by` names
    the earlier stage that kept the document from this one (research R-3).
    """

    state: State
    reason: str | None
    ran: bool
    blocked_by: Stage | None = None


@dataclass(frozen=True)
class DocumentSummary:
    document_id: str
    stages: dict[Stage, StageCell]


@dataclass(frozen=True)
class Stop:
    """Why the command stopped early: a service gone or models forbidden here."""

    stage: Stage
    document_id: str | None
    reason: str


@dataclass(frozen=True)
class ProcessResult:
    intake: IntakeDone | None
    unknown_ids: tuple[str, ...]
    services: ServicesChecked
    stage_runs: dict[Stage, int]
    documents: tuple[DocumentSummary, ...]
    outcome: Outcome
    stop: Stop | None
    seconds: float
    events: tuple[ProcessEvent, ...] = field(default=(), compare=False)
    # the stop button of the screen (12g, research R-2): stopped on request, and the stage
    # whose next document was not started (None — right after intake)
    stop_requested: bool = False
    stop_stage: Stage | None = None


class StopRequested(KeyboardInterrupt):
    """Raised before a document when `should_stop()` is True.

    A KeyboardInterrupt, so every stage function closes its run as on Ctrl+C: the documents
    before are kept, the next one is not started (12g, research R-2).
    """


# --- rules ---------------------------------------------------------------------------------


def _order(doc_ids: Iterable[str]) -> list[str]:
    return sorted(doc_ids, key=parse_document_id)


def blocked_by(stage: Stage, doc_states: Mapping[Stage, State]) -> Stage | None:
    """The first stage before `stage` that is not done or needs_review, if any."""
    for earlier in STAGES[: STAGES.index(stage)]:
        if doc_states.get(earlier, State.PENDING) not in FINISHED_STATES:
            return earlier
    return None


def admitted(stage: Stage, table: Mapping[str, Mapping[Stage, State]]) -> list[str]:
    """Documents that may run `stage`: every earlier stage done or needs_review (R-3)."""
    return _order(doc_id for doc_id, doc in table.items() if blocked_by(stage, doc) is None)


# Stored reasons of these (stage, state) pairs may hold the first line of an exception
# message (`reading._error_reason`, `recognition._error_text`), which may quote the
# document: they are never shown, a fixed text is (research R-11, analyze C1).
_HIDDEN_REASONS: dict[tuple[Stage, State], str] = {
    (Stage.READING, State.FAILED): "ошибка чтения",
    (Stage.RECOGNITION, State.FAILED): "ошибка распознавания",
    (Stage.RECOGNITION, State.NEEDS_REVIEW): "есть страницы с ошибкой распознавания",
}


def shown_reason(doc_id: str, stage: Stage, state: State, reason: str | None) -> str | None:
    """The reason as `process` may print it."""
    if reason is None:
        return None
    fixed = _HIDDEN_REASONS.get((stage, state))
    if fixed is None:
        return reason
    return f"{fixed} — подробности: docreader show {doc_id}"


def split_arguments(
    items: Sequence[str], exists: Callable[[Path], bool]
) -> tuple[tuple[Path, ...], tuple[str, ...]]:
    """Paths and ids of the command line: a path on disk wins over the id form (R-6)."""
    paths: list[Path] = []
    ids: list[str] = []
    for item in items:
        path = Path(item)
        if exists(path):
            paths.append(path)
            continue
        try:
            seq = parse_document_id(item)
        except UserError:
            raise UserError(
                f"Путь не найден: {item} — укажите файл, папку или идентификатор вида D-0001"
            ) from None
        doc_id = format_document_id(seq)
        if doc_id not in ids:
            ids.append(doc_id)
    return tuple(paths), tuple(ids)


def scope(
    request: ProcessRequest, intake_ids: Collection[str], known_ids: Collection[str]
) -> set[str] | None:
    """Documents the command covers; `None` — the whole registry (no paths, no ids).

    Arguments that give no document give an empty set, never the registry (R-6).
    """
    if not request.paths and not request.ids:
        return None
    return set(intake_ids) | {doc_id for doc_id in request.ids if doc_id in known_ids}


def unknown_ids(request: ProcessRequest, known_ids: Collection[str]) -> tuple[str, ...]:
    return tuple(doc_id for doc_id in request.ids if doc_id not in known_ids)


_SERVICES: dict[Stage, str] = {
    Stage.RECOGNITION: "движок распознавания",
    Stage.EXTRACTION: "языковая модель",
    Stage.INDEXING: "модель поиска",
}


def needed_services(candidates: Mapping[Stage, bool]) -> list[tuple[Stage, str]]:
    """The services of the stages that have candidates, in stage order (R-4)."""
    return [
        (stage, _SERVICES[stage])
        for stage in STAGES
        if stage in _SERVICES and candidates.get(stage, False)
    ]


def exit_code(result: ProcessResult) -> int:
    """130 interrupted > 2 a service or models forbidden > 1 unknown ids > 0 (R-9)."""
    if result.outcome is Outcome.INTERRUPTED:
        return 130
    if result.outcome in (Outcome.SERVICES_UNAVAILABLE, Outcome.STOPPED):
        return 2
    if result.unknown_ids:
        return 1
    return 0


def intake_done(report: Mapping, report_path: str) -> IntakeDone:
    """The intake report reduced to counts; rejected files by reason, no names (R-11)."""
    files = report["files"]
    statuses = Counter(entry["status"] for entry in files)
    rejected = Counter(entry["reason"] for entry in files if entry["status"] == "rejected")
    return IntakeDone(
        run_id=report["run_id"],
        added=statuses["added"],
        existing=statuses["existing"],
        rejected=dict(rejected),
        report_path=report_path,
        interrupted=bool(report["interrupted"]),
    )


def intake_ids(report: Mapping) -> tuple[str, ...]:
    """Ids of the files added or already in the registry, in report order, each once."""
    ids = [
        entry["document_id"]
        for entry in report["files"]
        if entry["status"] in ("added", "existing")
    ]
    return tuple(dict.fromkeys(ids))


# --- the command (research R-2–R-10) -------------------------------------------------------

OnEvent = Callable[[ProcessEvent], None]
OnDocument = Callable[[str, int, int], None]
ShouldStop = Callable[[], bool]


def _run_stage(
    stage: Stage,
    conn: psycopg.Connection,
    settings: Settings,
    only: set[str],
    label: str | None,
    on_document: OnDocument,
) -> tuple[bool, Stop | None]:
    """Run one stage through the function of its command; (interrupted, stop).

    Called through the module attributes, so test fakes and spies apply.
    """
    common: dict[str, Any] = {"label": label, "only": only, "on_document": on_document}
    if stage is Stage.RECOGNITION:
        recognized = recognition.recognize_documents(conn, settings, None, **common)
        return recognized.interrupted, None
    if stage is Stage.READING:
        read = reading.read_documents(conn, settings, None, **common)
        return bool(read["interrupted"]), None
    if stage is Stage.STRUCTURE:
        parsed = parsing.parse_documents(conn, settings, None, **common)
        return parsed.interrupted, None
    if stage is Stage.EXTRACTION:
        extracted = extraction.extract_documents(conn, settings, None, **common)
        stopped = extracted.stopped
        stop = Stop(stage, stopped.document_id, stopped.reason) if stopped else None
        return extracted.interrupted, stop
    if stage is Stage.CHECKS:
        checks.run_checks(conn, settings, None, all_=False, again=False, **common)
        return False, None  # an interrupt of checks propagates as KeyboardInterrupt
    indexed = indexing.index_documents(conn, settings, None, **common)
    stopped_index = indexed.stopped
    stop = Stop(stage, stopped_index.document_id, stopped_index.reason) if stopped_index else None
    return indexed.interrupted, stop


def _last_run_id(conn: psycopg.Connection) -> int:
    row = conn.execute("SELECT coalesce(max(id), 0) FROM run").fetchone()
    return int(row[0]) if row else 0


def _stage_run_since(conn: psycopg.Connection, stage: Stage, after: int) -> int | None:
    row = conn.execute(
        "SELECT max(id) FROM run WHERE stage = %s AND id > %s", (stage, after)
    ).fetchone()
    return row[0] if row else None


_StateRows = dict[str, dict[Stage, tuple[State, str | None, int | None]]]


def _load_states(conn: psycopg.Connection, docs: set[str] | None) -> _StateRows:
    """`stage_status` of the documents in scope (`None` — every document)."""
    query = "SELECT document_id, stage, state, reason, run_id FROM stage_status"
    params: tuple = ()
    if docs is not None:
        query += " WHERE document_id = ANY(%s)"
        params = (sorted(docs),)
    rows: _StateRows = {}
    for doc_id, stage, state, reason, run_id in conn.execute(query, params):
        rows.setdefault(doc_id, {})[Stage(stage)] = (State(state), reason, run_id)
    return rows


def _states_only(rows: _StateRows) -> dict[str, dict[Stage, State]]:
    return {
        doc: {stage: cell[0] for stage, cell in by_stage.items()}
        for doc, by_stage in rows.items()
    }


def _counts(conn: psycopg.Connection, stage: Stage, run_id: int) -> dict[str, int]:
    return {
        state: count
        for state, count in conn.execute(
            "SELECT state, count(*) FROM stage_status WHERE stage = %s AND run_id = %s"
            " GROUP BY state ORDER BY state",
            (stage, run_id),
        )
    }


def _summaries(
    conn: psycopg.Connection, docs: set[str] | None, stage_runs: Mapping[Stage, int]
) -> tuple[DocumentSummary, ...]:
    rows = _load_states(conn, docs)
    summaries = []
    for doc_id in _order(rows):
        by_stage = rows[doc_id]
        states = {stage: cell[0] for stage, cell in by_stage.items()}
        cells: dict[Stage, StageCell] = {}
        for stage in STAGES:
            state, reason, run_id = by_stage.get(stage, (State.PENDING, None, None))
            ran = stage in stage_runs and run_id == stage_runs[stage]
            blocker = blocked_by(stage, states) if state is State.PENDING else None
            cells[stage] = StageCell(
                state, shown_reason(doc_id, stage, state, reason), ran, blocker
            )
        summaries.append(DocumentSummary(doc_id, cells))
    return tuple(summaries)


def _has_state(
    conn: psycopg.Connection, stage: Stage, docs: set[str] | None, states: Sequence[State]
) -> bool:
    query = "SELECT 1 FROM stage_status WHERE stage = %s AND state = ANY(%s)"
    params: list[Any] = [stage, list(states)]
    if docs is not None:
        query += " AND document_id = ANY(%s)"
        params.append(sorted(docs))
    return conn.execute(query + " LIMIT 1", params).fetchone() is not None


def _candidates(
    conn: psycopg.Connection, docs: set[str] | None
) -> dict[Stage, bool]:
    """Stages that have work in scope by the states before the run (research R-4)."""
    todo = (State.PENDING, State.FAILED)
    return {
        Stage.RECOGNITION: recognition.needs_engine(conn, docs),
        Stage.EXTRACTION: _has_state(conn, Stage.EXTRACTION, docs, todo)
        or bool(extraction.backfill_due(conn, docs)),
        Stage.INDEXING: _has_state(conn, Stage.INDEXING, docs, todo)
        or bool(indexing.select_documents(conn, None, False, only=docs)[0]),
    }


def _check_one(stage: Stage, settings: Settings) -> None:
    """Load the service of `stage` as its stage does; raises when it is not available.

    Through the module attributes, so the fakes of the tests apply.
    """
    if stage is Stage.RECOGNITION:
        ocr_engines.load_engine(settings.recognition, settings.data_dir)
    elif stage is Stage.EXTRACTION:
        llm.load_client(settings.extraction).check(timeout_s=CHECK_TIMEOUT_S)
    elif stage is Stage.INDEXING:
        embedding.load_embedder(settings.embedding).check(timeout_s=CHECK_TIMEOUT_S)


def check_services(
    conn: psycopg.Connection, settings: Settings, docs: set[str] | None
) -> ServicesChecked:
    """The services the stages with work need, and the unavailable ones (research R-4).

    All problems are collected, not only the first. `ModelsForbidden` is not a problem:
    on this machine the stage stops at it once it has work (spec Edge Cases).
    """
    needed = needed_services(_candidates(conn, docs))
    problems: list[ServiceProblem] = []
    forbidden: list[str] = []
    for stage, service in needed:
        try:
            _check_one(stage, settings)
        except ModelsForbidden:
            forbidden.append(service)
            continue
        except EnvironmentProblem as exc:  # ModelUnavailable is one too
            problems.append(ServiceProblem(stage, service, str(exc)))
    return ServicesChecked(
        needed=tuple(service for _, service in needed),
        problems=tuple(problems),
        forbidden=tuple(forbidden),
    )


# The session-level advisory lock «one processing command at a time» (research R-8):
# PostgreSQL drops it with the connection, also when the process holding it dies.
PROCESS_LOCK_KEY = 0x646F_6372_7072_6F63  # "docrproc"
BUSY = "Обработка уже идёт в другой команде — дождитесь её окончания"


def process(
    conn: psycopg.Connection,
    settings: Settings,
    request: ProcessRequest,
    on_event: OnEvent | None = None,
    should_stop: ShouldStop | None = None,
) -> ProcessResult:
    """Take in the paths and run every stage in order for the documents in scope.

    Raises UserError (another processing command runs; a path not found) before anything
    is done; every other outcome is in `ProcessResult.outcome` (research R-9).
    `should_stop` (the screen, 12g) is asked after intake and before each document; on True
    the processing stops as on Ctrl+C, with `stop_requested` in the result.
    """
    with processing_lock(conn):
        return _process(conn, settings, request, on_event, should_stop)


@contextlib.contextmanager
def processing_lock(conn: psycopg.Connection) -> Iterator[None]:
    """«One processing command at a time» (research R-8; F-034): `process`, every stage
    command, `add` and `remove` hold it while they run.

    Raises UserError(BUSY) at once when another command holds it. The lock belongs to the
    connection's session, so a nested take on the same connection (`process` calling the
    stage functions) does not block; PostgreSQL drops it when the connection goes.
    """
    locked = db.fetch_row(
        conn.execute("SELECT pg_try_advisory_lock(%s)", (PROCESS_LOCK_KEY,))
    )[0]
    if not locked:
        raise UserError(BUSY)
    try:
        yield
    finally:
        # a dead connection has already dropped the lock; keep the first error
        with contextlib.suppress(psycopg.OperationalError):
            conn.execute("SELECT pg_advisory_unlock(%s)", (PROCESS_LOCK_KEY,))


def _process(
    conn: psycopg.Connection,
    settings: Settings,
    request: ProcessRequest,
    on_event: OnEvent | None,
    should_stop: ShouldStop | None = None,
) -> ProcessResult:
    started = time.monotonic()
    events: list[ProcessEvent] = []

    def emit(event: ProcessEvent) -> None:
        events.append(event)
        if on_event is not None:
            on_event(event)

    intake_event: IntakeDone | None = None
    services = ServicesChecked(needed=(), problems=())
    stage_runs: dict[Stage, int] = {}
    stop: Stop | None = None
    docs: set[str] | None = set()
    unknown: tuple[str, ...] = ()
    requested: dict[str, Any] = {"on": False, "stage": None}

    def check_stop(stage: Stage | None) -> None:
        if should_stop is not None and should_stop():
            requested["on"], requested["stage"] = True, stage
            raise StopRequested

    def finish(outcome: Outcome) -> ProcessResult:
        if outcome is Outcome.DONE and not stage_runs:
            outcome = Outcome.NOTHING_TO_DO
        return ProcessResult(
            intake=intake_event,
            unknown_ids=unknown,
            services=services,
            stage_runs=dict(stage_runs),
            documents=_summaries(conn, docs, stage_runs),
            outcome=outcome,
            stop=stop,
            seconds=round(time.monotonic() - started, 3),
            events=tuple(events),
            stop_requested=requested["on"],
            stop_stage=requested["stage"],
        )

    from_intake: tuple[str, ...] = ()
    if request.paths:
        taken = intake.run_intake(
            conn, settings, list(request.paths), note=request.note, label=request.label,
            source_prefix=request.source_prefix,
        )
        intake_event = intake_done(taken.report, str(taken.report_path))
        from_intake = intake_ids(taken.report)
        emit(intake_event)
        if taken.interrupted:
            docs = set(from_intake)
            return finish(Outcome.INTERRUPTED)

    known = set(registry.document_ids(conn))
    unknown = unknown_ids(request, known)
    docs = scope(request, from_intake, known)

    try:
        check_stop(None)
    except StopRequested:
        return finish(Outcome.INTERRUPTED)

    services = check_services(conn, settings, docs)
    emit(services)
    if services.problems:
        return finish(Outcome.SERVICES_UNAVAILABLE)

    try:
        for number, stage in enumerate(STAGES, start=1):
            only = set(admitted(stage, _states_only(_load_states(conn, docs))))

            def on_document(doc_id: str, index: int, total: int, *,
                            stage: Stage = stage, number: int = number) -> None:
                if index == 1:
                    emit(StageStarted(stage, number, len(STAGES), total))
                emit(DocumentStarted(stage, doc_id, index, total))
                check_stop(stage)

            before = _last_run_id(conn)
            try:
                interrupted, stop = _run_stage(
                    stage, conn, settings, only, request.label, on_document
                )
            except EnvironmentProblem as exc:  # a service gone or models forbidden here
                interrupted, stop = False, Stop(stage, None, str(exc))
            except KeyboardInterrupt:  # checks let it through after closing their run
                interrupted, stop = True, None
            run_id = _stage_run_since(conn, stage, before)
            if run_id is not None:
                stage_runs[stage] = run_id
                emit(StageFinished(
                    stage, run_id, _counts(conn, stage, run_id),
                    stop.reason if stop else None, interrupted,
                ))
            if interrupted:
                return finish(Outcome.INTERRUPTED)
            if stop is not None:
                return finish(Outcome.STOPPED)
    except KeyboardInterrupt:
        return finish(Outcome.INTERRUPTED)
    return finish(Outcome.DONE)
