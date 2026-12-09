"""Text and JSON Lines output of `docreader process` (feature 14, task T006).

contracts/process-cli.md «Текстовый вывод», «`--json`»; FR-007–FR-009; research R-10,
R-11. The output holds ids, stages, states, reasons, counts and time only.
"""

from __future__ import annotations

import json

import pytest

from docreader import pipeline
from docreader.pipeline import (
    DocumentStarted,
    DocumentSummary,
    IntakeDone,
    Outcome,
    ProcessResult,
    ServiceProblem,
    ServicesChecked,
    StageCell,
    StageFinished,
    StageStarted,
    Stop,
)
from docreader.render import (
    process_event_json,
    render_process_progress,
    render_process_summary,
)
from docreader.stages import STAGES, Stage, State

FILE_NAMES = ("Договор_Ромашка_2024.pdf", "Договор_Ромашка_2024", "Смета_Василёк.txt")
SECRET = "СЕКРЕТНАЯ_СТРОКА_ДОГОВОРА"  # noqa: S105 — not a password: marker text that must stay out of the output

INTAKE = IntakeDone(
    run_id=40,
    added=3,
    existing=0,
    rejected={"формат не поддерживается": 1},
    report_path="/data/reports/add-1.json",
    interrupted=False,
)
SERVICES = ServicesChecked(needed=("движок распознавания", "языковая модель"), problems=())


def cells(**given: StageCell) -> dict[Stage, StageCell]:
    done = StageCell(State.DONE, None, ran=True)
    return {stage: given.get(stage.value, done) for stage in STAGES}


def result(
    documents: tuple[DocumentSummary, ...] = (),
    outcome: Outcome = Outcome.DONE,
    **overrides,
) -> ProcessResult:
    values = {
        "intake": INTAKE,
        "unknown_ids": (),
        "services": SERVICES,
        "stage_runs": {stage: 41 + i for i, stage in enumerate(STAGES)},
        "documents": documents,
        "outcome": outcome,
        "stop": None,
        "seconds": 751.2,
    }
    values.update(overrides)
    return ProcessResult(**values)


FULL = result(
    documents=(
        DocumentSummary("D-0001", cells(
            checks=StageCell(State.NEEDS_REVIEW, "полей требует просмотра: 1", ran=True),
        )),
        DocumentSummary("D-0002", cells(
            structure=StageCell(State.FAILED, "ошибка разбора: ValueError", ran=True),
            extraction=StageCell(State.PENDING, None, ran=False, blocked_by=Stage.STRUCTURE),
            checks=StageCell(State.PENDING, None, ran=False, blocked_by=Stage.STRUCTURE),
            indexing=StageCell(State.PENDING, None, ran=False, blocked_by=Stage.STRUCTURE),
        )),
        DocumentSummary("D-0003", cells(
            reading=StageCell(
                State.NEEDS_REVIEW, "страницы с низким качеством распознавания: 2", ran=True
            ),
            indexing=StageCell(State.PENDING, None, ran=False),
        )),
    )
)


# --- progress ------------------------------------------------------------------------------


def test_progress_lines() -> None:
    assert render_process_progress(INTAKE) == "Приём: добавлено 3, уже было 0, отклонено 1"
    assert render_process_progress(SERVICES) == (
        "Службы: движок распознавания, языковая модель — доступны"
    )
    assert render_process_progress(ServicesChecked(needed=(), problems=())) == (
        "Службы: не нужны"
    )
    assert render_process_progress(StageStarted(Stage.RECOGNITION, 1, 6, 1)) == (
        "[1/6] Распознавание: 1 документ"
    )
    assert render_process_progress(StageStarted(Stage.READING, 2, 6, 3)) == (
        "[2/6] Чтение: 3 документа"
    )
    assert render_process_progress(StageStarted(Stage.EXTRACTION, 4, 6, 5)) == (
        "[4/6] Извлечение: 5 документов"
    )
    assert render_process_progress(DocumentStarted(Stage.STRUCTURE, "D-0002", 2, 5)) == (
        "[3/6] Структура: D-0002 (2 из 5)"
    )


def test_services_forbidden_on_this_machine_are_not_called_available() -> None:
    forbidden = ServicesChecked(
        needed=("языковая модель", "модель поиска"),
        problems=(),
        forbidden=("языковая модель", "модель поиска"),
    )
    assert render_process_progress(forbidden) == (
        "Службы: языковая модель, модель поиска — не запускаются на этой машине "
        "(DOCREADER_FORBID_MODELS)"
    )
    mixed = ServicesChecked(
        needed=("движок распознавания", "языковая модель"),
        problems=(),
        forbidden=("языковая модель",),
    )
    assert render_process_progress(mixed) == (
        "Службы: движок распознавания — доступны; языковая модель — не запускаются на этой "
        "машине (DOCREADER_FORBID_MODELS)"
    )
    assert json.loads(process_event_json(mixed))["forbidden"] == ["языковая модель"]


def test_stage_finished_and_unavailable_services_print_no_progress_line() -> None:
    finished = StageFinished(Stage.READING, 42, {"done": 3}, None, False)
    assert render_process_progress(finished) is None
    problems = ServicesChecked(
        needed=("языковая модель",),
        problems=(ServiceProblem(Stage.EXTRACTION, "языковая модель", "запустите сервер"),),
    )
    assert render_process_progress(problems) is None


# --- summary -------------------------------------------------------------------------------


def test_summary_header_table_and_reasons() -> None:
    text = render_process_summary(FULL)
    lines = text.splitlines()
    assert lines[0] == "Обработка: запуски 41–46, 3 документа, 0:12:31"
    header = lines[1].split()
    assert header == ["ID", "Распозн.", "Чтение", "Структура", "Извлеч.", "Проверки", "Индекс."]
    ok = "готово"
    assert lines[2].split() == ["D-0001", ok, ok, ok, ok, "просм.", ok]
    assert lines[3].split() == ["D-0002", ok, ok, "ошибка", "—", "—", "—"]
    assert lines[4].split() == ["D-0003", ok, "просм.", ok, ok, ok, "ожидает"]
    assert "Причины:" in lines
    assert "  D-0001 Проверки: полей требует просмотра: 1" in lines
    assert "  D-0002 Структура: ошибка разбора: ValueError" in lines
    assert "  D-0002 Извлечение, Проверки, Индексация: не выполнен этап «Структура»" in lines
    assert "  D-0003 Чтение: страницы с низким качеством распознавания: 2" in lines
    assert (
        "Отклонено при приёме: формат не поддерживается — 1 (отчёт: /data/reports/add-1.json)"
        in lines
    )


def _starts(line: str) -> list[int]:
    return [i for i, ch in enumerate(line) if ch != " " and (i == 0 or line[i - 1] == " ")]


def test_summary_columns_line_up() -> None:
    header, *rows = render_process_summary(FULL).splitlines()[1:5]
    for row in rows:
        assert _starts(row) == _starts(header), row


def test_one_run_and_no_runs_in_the_header() -> None:
    one = result(documents=FULL.documents[:1], stage_runs={Stage.INDEXING: 50})
    assert render_process_summary(one).splitlines()[0] == (
        "Обработка: запуск 50, 1 документ, 0:12:31"
    )


def test_nothing_to_do() -> None:
    text = render_process_summary(result(outcome=Outcome.NOTHING_TO_DO, stage_runs={},
                                         intake=None, documents=FULL.documents))
    assert text.splitlines()[0] == "Делать нечего: все этапы выбранных документов выполнены"
    assert "docreader process ПАПКА" not in text


def test_nothing_to_do_on_an_empty_registry_gives_a_hint() -> None:
    text = render_process_summary(result(outcome=Outcome.NOTHING_TO_DO, stage_runs={},
                                         intake=None, documents=()))
    assert text.splitlines() == [
        "Делать нечего: все этапы выбранных документов выполнены",
        "Добавить документы и обработать их: docreader process ПАПКА",
    ]


def test_services_unavailable() -> None:
    problems = ServicesChecked(
        needed=("языковая модель", "модель поиска"),
        problems=(
            ServiceProblem(
                Stage.EXTRACTION,
                "языковая модель",
                "Модель недоступна по адресу http://127.0.0.1:8080/v1 — запустите сервер модели",
            ),
            ServiceProblem(
                Stage.INDEXING, "модель поиска", "Модель поиска недоступна — запустите сервер"
            ),
        ),
    )
    text = render_process_summary(result(outcome=Outcome.SERVICES_UNAVAILABLE, services=problems,
                                         stage_runs={}))
    lines = text.splitlines()
    assert lines[0] == "Нельзя начать: недоступны службы"
    assert lines[1] == (
        "  языковая модель: Модель недоступна по адресу http://127.0.0.1:8080/v1 — "
        "запустите сервер модели"
    )
    assert lines[2] == "  модель поиска: Модель поиска недоступна — запустите сервер"


@pytest.mark.parametrize(
    ("stop", "line"),
    [
        (Stop(Stage.INDEXING, "D-0002", "модель поиска не ответила"),
         "Остановлено на этапе «Индексация», D-0002: модель поиска не ответила"),
        (Stop(Stage.EXTRACTION, None,
              "На этой машине языковая модель не запускается (DOCREADER_FORBID_MODELS)"),
         "Остановлено на этапе «Извлечение»: На этой машине языковая модель не запускается "
         "(DOCREADER_FORBID_MODELS)"),
    ],
)
def test_stopped(stop: Stop, line: str) -> None:
    text = render_process_summary(result(documents=FULL.documents, outcome=Outcome.STOPPED,
                                         stop=stop))
    assert line in text.splitlines()
    assert "Причины:" in text  # the table and reasons are still printed


def test_unknown_ids() -> None:
    text = render_process_summary(result(documents=FULL.documents, unknown_ids=("D-0042",)))
    assert "D-0042: не найден — список документов: docreader list" in text.splitlines()


# --- JSON Lines ----------------------------------------------------------------------------


def test_every_event_is_one_json_line() -> None:
    events = [
        INTAKE,
        SERVICES,
        StageStarted(Stage.READING, 2, 6, 3),
        DocumentStarted(Stage.READING, "D-0001", 1, 3),
        StageFinished(Stage.READING, 42, {"done": 2, "needs_review": 1}, None, False),
        FULL,
    ]
    lines = [process_event_json(event) for event in events]
    assert all("\n" not in line for line in lines)
    parsed = [json.loads(line) for line in lines]
    assert [p["event"] for p in parsed] == [
        "intake_done", "services_checked", "stage_started", "document_started",
        "stage_finished", "summary",
    ]
    assert parsed[0] == {
        "event": "intake_done", "run_id": 40, "added": 3, "existing": 0,
        "rejected": {"формат не поддерживается": 1},
        "report_path": "/data/reports/add-1.json", "interrupted": False,
    }
    assert parsed[2] == {"event": "stage_started", "stage": "reading", "number": 2, "total": 6,
                         "documents": 3}
    assert parsed[3] == {"event": "document_started", "stage": "reading",
                         "document_id": "D-0001", "number": 1, "total": 3}
    assert parsed[4]["counts"] == {"done": 2, "needs_review": 1}
    summary = parsed[5]
    assert summary["outcome"] == "done"
    assert summary["stage_runs"]["recognition"] == 41
    doc2 = summary["documents"][1]
    assert doc2["document_id"] == "D-0002"
    assert doc2["stages"]["structure"] == {
        "state": "failed",
        "reason": "ошибка разбора: ValueError",
        "ran": True,
        "blocked_by": None,
    }
    assert doc2["stages"]["indexing"]["blocked_by"] == "structure"


# --- privacy (research R-11) ---------------------------------------------------------------


def test_no_file_name_anywhere() -> None:
    texts = [render_process_summary(FULL), process_event_json(FULL), process_event_json(INTAKE)]
    texts += [render_process_progress(INTAKE) or ""]
    for text in texts:
        for name in FILE_NAMES:
            assert name not in text


def test_hidden_reasons_are_shown_as_fixed_texts() -> None:
    def summary_with(stage: Stage, state: State) -> DocumentSummary:
        stored = f"ValueError: {SECRET}"
        cell = StageCell(state, pipeline.shown_reason("D-0005", stage, state, stored), ran=True)
        return DocumentSummary("D-0005", cells(**{stage.value: cell}))

    docs = (
        summary_with(Stage.READING, State.FAILED),
        summary_with(Stage.RECOGNITION, State.FAILED),
        summary_with(Stage.RECOGNITION, State.NEEDS_REVIEW),
    )
    res = result(documents=docs)
    for text in (render_process_summary(res), process_event_json(res)):
        assert SECRET not in text
        assert "ошибка чтения — подробности: docreader show D-0005" in text
        assert "ошибка распознавания — подробности: docreader show D-0005" in text
        assert (
            "есть страницы с ошибкой распознавания — подробности: docreader show D-0005" in text
        )
