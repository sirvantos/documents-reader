"""Pure rules of the processing command (feature 14, task T005).

Critical part (CLAUDE.md «Model routing»): which documents a stage may run for, the
scope of the command, which services are needed, which stored reasons may be shown and
the exit code. research.md R-3, R-4, R-6, R-9, R-11; data-model.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docreader import pipeline
from docreader.errors import UserError
from docreader.pipeline import (
    IntakeDone,
    Outcome,
    ProcessRequest,
    ProcessResult,
    ServicesChecked,
)
from docreader.stages import STAGES, Stage, State

DONE, REVIEW, PENDING, FAILED = State.DONE, State.NEEDS_REVIEW, State.PENDING, State.FAILED


def states(**by_stage: State) -> dict[Stage, State]:
    """Every stage pending unless given."""
    return {stage: by_stage.get(stage.value, PENDING) for stage in STAGES}


# --- admitted ------------------------------------------------------------------------------


def test_first_stage_admits_every_document() -> None:
    table = {"D-0002": states(), "D-0001": states(recognition=FAILED)}
    assert pipeline.admitted(Stage.RECOGNITION, table) == ["D-0001", "D-0002"]


def test_stage_admits_documents_whose_earlier_stages_are_done_or_need_review() -> None:
    table = {
        "D-0001": states(recognition=DONE, reading=DONE, structure=DONE),
        "D-0002": states(recognition=REVIEW, reading=REVIEW, structure=REVIEW),
        "D-0003": states(recognition=DONE, reading=DONE, structure=FAILED),
        "D-0004": states(recognition=DONE, reading=PENDING),
        "D-0010": states(recognition=DONE, reading=DONE, structure=DONE, extraction=DONE),
    }
    assert pipeline.admitted(Stage.EXTRACTION, table) == ["D-0001", "D-0002", "D-0010"]


def test_admitted_ignores_the_stage_itself_and_later_ones() -> None:
    table = {"D-0001": states(recognition=DONE, reading=FAILED, indexing=FAILED)}
    assert pipeline.admitted(Stage.READING, table) == ["D-0001"]
    assert pipeline.admitted(Stage.STRUCTURE, table) == []


def test_admitted_orders_by_number_not_by_text() -> None:
    table = {"D-0010": states(), "D-0009": states(), "D-0100": states()}
    assert pipeline.admitted(Stage.RECOGNITION, table) == ["D-0009", "D-0010", "D-0100"]


# --- blocked_by ----------------------------------------------------------------------------


def test_blocked_by_names_the_first_earlier_stage_not_done() -> None:
    doc = states(recognition=DONE, reading=FAILED, structure=PENDING)
    assert pipeline.blocked_by(Stage.EXTRACTION, doc) is Stage.READING
    assert pipeline.blocked_by(Stage.READING, doc) is None
    assert pipeline.blocked_by(Stage.RECOGNITION, doc) is None


def test_blocked_by_is_none_when_earlier_stages_are_done() -> None:
    doc = states(recognition=REVIEW, reading=DONE, structure=DONE)
    assert pipeline.blocked_by(Stage.EXTRACTION, doc) is None


# --- shown_reason (research R-11, analyze C1) ----------------------------------------------

SECRET = "СЕКРЕТНАЯ_СТРОКА_ДОГОВОРА"  # noqa: S105 — not a password: marker text that must stay out of the output


@pytest.mark.parametrize(
    ("stage", "state", "expected"),
    [
        (Stage.READING, FAILED, "ошибка чтения — подробности: docreader show D-0007"),
        (Stage.RECOGNITION, FAILED, "ошибка распознавания — подробности: docreader show D-0007"),
        (
            Stage.RECOGNITION,
            REVIEW,
            "есть страницы с ошибкой распознавания — подробности: docreader show D-0007",
        ),
    ],
)
def test_reasons_that_may_hold_exception_text_are_replaced(
    stage: Stage, state: State, expected: str
) -> None:
    shown = pipeline.shown_reason("D-0007", stage, state, f"ValueError: {SECRET}")
    assert shown == expected
    assert SECRET not in shown


@pytest.mark.parametrize(
    ("stage", "state"),
    [
        (Stage.READING, REVIEW),
        (Stage.STRUCTURE, FAILED),
        (Stage.EXTRACTION, FAILED),
        (Stage.CHECKS, REVIEW),
        (Stage.INDEXING, FAILED),
        (Stage.READING, PENDING),
    ],
)
def test_other_reasons_are_shown_as_stored(stage: Stage, state: State) -> None:
    assert pipeline.shown_reason("D-0001", stage, state, "полей требует просмотра: 1") == (
        "полей требует просмотра: 1"
    )


def test_no_reason_stays_none() -> None:
    assert pipeline.shown_reason("D-0001", Stage.READING, FAILED, None) is None
    assert pipeline.shown_reason("D-0001", Stage.CHECKS, DONE, None) is None


# --- split_arguments (research R-6) --------------------------------------------------------


def test_existing_paths_are_paths_and_ids_are_ids(tmp_path: Path) -> None:
    folder = tmp_path / "папка"
    folder.mkdir()
    paths, ids = pipeline.split_arguments([str(folder), "D-0002", "d-3"], Path.exists)
    assert paths == (folder,)
    assert ids == ("D-0002", "D-0003")


def test_an_existing_path_wins_over_the_id_form(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "D-0001").mkdir()
    paths, ids = pipeline.split_arguments(["D-0001"], Path.exists)
    assert paths == (Path("D-0001"),)
    assert ids == ()


def test_repeated_ids_are_kept_once() -> None:
    _, ids = pipeline.split_arguments(["D-0002", "D-2", "D-0001"], lambda _: False)
    assert ids == ("D-0002", "D-0001")


def test_neither_path_nor_id_is_a_user_error() -> None:
    with pytest.raises(UserError) as err:
        pipeline.split_arguments(["нет/такого"], lambda _: False)
    assert str(err.value) == (
        "Путь не найден: нет/такого — укажите файл, папку или идентификатор вида D-0001"
    )
    assert err.value.exit_code == 1


def test_no_arguments() -> None:
    assert pipeline.split_arguments([], Path.exists) == ((), ())


# --- scope (research R-6) ------------------------------------------------------------------


def test_no_paths_and_no_ids_is_the_whole_registry() -> None:
    assert pipeline.scope(ProcessRequest(), intake_ids=(), known_ids={"D-0001"}) is None


def test_scope_joins_intake_documents_and_known_ids() -> None:
    request = ProcessRequest(paths=(Path("a"),), ids=("D-0003", "D-0042"))
    got = pipeline.scope(request, intake_ids=("D-0001", "D-0002"), known_ids={"D-0003"})
    assert got == {"D-0001", "D-0002", "D-0003"}


@pytest.mark.parametrize(
    ("request_", "intake_ids"),
    [
        (ProcessRequest(paths=(Path("пустая"),)), ()),  # empty folder or all files rejected
        (ProcessRequest(ids=("D-0042",)), ()),  # only unknown ids
    ],
)
def test_arguments_without_documents_give_an_empty_scope_not_the_registry(
    request_: ProcessRequest, intake_ids: tuple[str, ...]
) -> None:
    assert pipeline.scope(request_, intake_ids=intake_ids, known_ids={"D-0001"}) == set()


def test_unknown_ids_in_given_order() -> None:
    request = ProcessRequest(ids=("D-0042", "D-0001", "D-0007"))
    assert pipeline.unknown_ids(request, known_ids={"D-0001"}) == ("D-0042", "D-0007")


# --- needed_services (research R-4) --------------------------------------------------------


def test_services_follow_the_stages_with_candidates() -> None:
    candidates = {stage: True for stage in STAGES}
    assert pipeline.needed_services(candidates) == [
        (Stage.RECOGNITION, "движок распознавания"),
        (Stage.EXTRACTION, "языковая модель"),
        (Stage.INDEXING, "модель поиска"),
    ]


def test_stages_without_models_need_no_service() -> None:
    candidates = {Stage.READING: True, Stage.STRUCTURE: True, Stage.CHECKS: True}
    assert pipeline.needed_services(candidates) == []


def test_a_stage_without_candidates_needs_no_service() -> None:
    candidates = {Stage.RECOGNITION: False, Stage.EXTRACTION: False, Stage.INDEXING: True}
    assert pipeline.needed_services(candidates) == [(Stage.INDEXING, "модель поиска")]


# --- exit_code (research R-9) --------------------------------------------------------------


def result(outcome: Outcome, unknown: tuple[str, ...] = ()) -> ProcessResult:
    return ProcessResult(
        intake=None,
        unknown_ids=unknown,
        services=ServicesChecked(needed=(), problems=()),
        stage_runs={},
        documents=(),
        outcome=outcome,
        stop=None,
        seconds=0.0,
    )


@pytest.mark.parametrize(
    ("outcome", "unknown", "code"),
    [
        (Outcome.DONE, (), 0),
        (Outcome.NOTHING_TO_DO, (), 0),
        (Outcome.DONE, ("D-0042",), 1),
        (Outcome.NOTHING_TO_DO, ("D-0042",), 1),
        (Outcome.SERVICES_UNAVAILABLE, (), 2),
        (Outcome.STOPPED, ("D-0042",), 2),
        (Outcome.INTERRUPTED, ("D-0042",), 130),
    ],
)
def test_exit_code_order(outcome: Outcome, unknown: tuple[str, ...], code: int) -> None:
    assert pipeline.exit_code(result(outcome, unknown)) == code


# --- intake summary ------------------------------------------------------------------------


def test_intake_done_counts_rejected_files_by_reason_without_names() -> None:
    report = {
        "run_id": 7,
        "interrupted": False,
        "files": [
            {"path": "/x/Договор_Ромашка.pdf", "status": "added", "document_id": "D-0001"},
            {"path": "/x/Старый.pdf", "status": "existing", "document_id": "D-0002"},
            {"path": "/x/Смета.txt", "status": "rejected", "reason": "формат не поддерживается"},
            {"path": "/x/Пусто.pdf", "status": "rejected", "reason": "пустой файл"},
            {"path": "/x/Пусто2.pdf", "status": "rejected", "reason": "пустой файл"},
        ],
    }
    done = pipeline.intake_done(report, "/data/reports/add.json")
    assert done == IntakeDone(
        run_id=7,
        added=1,
        existing=1,
        rejected={"формат не поддерживается": 1, "пустой файл": 2},
        report_path="/data/reports/add.json",
        interrupted=False,
    )
    assert pipeline.intake_ids(report) == ("D-0001", "D-0002")
