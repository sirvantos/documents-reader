"""Data of the «Документы» tab, built without Gradio and without the database (12d).

T010: `build_fields_table` — what the analyst sees as checked (critical; research R-5, R-7,
R-9; FR-003, FR-005, FR-006). Later tasks add the list (T013), the details (T015) and the
filter (T017). Synthetic values only, built by hand. Written by the main session; the
implementer must not edit, weaken, skip or delete these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from docreader import docview, render
from docreader.errors import UserError
from docreader.fields import FIELD_NAMES, PROTOTYPE_FIELDS
from docreader.fieldview import FieldStatusView, FieldsView, FieldView
from docreader.questionview import Link

DOC = "D-0001"
SHA = "a" * 64
NUMBER, CUSTOMER, CONTRACTOR, NET, GROSS, END = FIELD_NAMES
LABELS = {f.name: f.label for f in PROTOTYPE_FIELDS}
GROUPS = ("Реквизиты договора", "Стороны", "Цена", "Сроки")
STALE = "проверки не выполнены или устарели"


def found(name: str, value: str, *, start: int = 10, clause: str | None = "D-0001/2.2",
          page: int = 2) -> FieldView:
    return FieldView(
        field=name, label=LABELS[name], result="found", value_text=f"текст {value}",
        value_normalized=value, quote=f"Цитата\nдля {value}", quote_start=start,
        quote_end=start + 20, clause_id=clause, clause_missing=clause is None, page=page,
        pages=[page], low_quality=False, reason=None, proposed_value=None,
        proposed_quote=None, proposed_clause=None,
    )


def not_found(name: str) -> FieldView:
    return FieldView(
        field=name, label=LABELS[name], result="not_found", value_text=None,
        value_normalized=None, quote=None, quote_start=None, quote_end=None, clause_id=None,
        clause_missing=False, page=None, pages=None, low_quality=False, reason=None,
        proposed_value=None, proposed_quote=None, proposed_clause=None,
    )


def rejected(name: str, reason: str = "цитата не найдена в тексте") -> FieldView:
    return FieldView(
        field=name, label=LABELS[name], result="rejected", value_text=None,
        value_normalized=None, quote=None, quote_start=None, quote_end=None, clause_id=None,
        clause_missing=False, page=None, pages=None, low_quality=False, reason=reason,
        proposed_value="предложено", proposed_quote=None, proposed_clause=None,
    )


def view(**over: FieldView) -> FieldsView:
    fields = {
        NUMBER: found(NUMBER, "12/34", start=0, clause="D-0001/преамбула", page=1),
        CUSTOMER: found(CUSTOMER, "Альфа", start=40),
        CONTRACTOR: found(CONTRACTOR, "Бета", start=80),
        NET: rejected(NET),
        GROSS: found(GROSS, "1200000.00", start=120, clause=None),
        END: not_found(END),
    }
    fields.update(over)
    return FieldsView(
        document_id=DOC, state="done", reason=None, run_id=7,
        run_started_at=datetime(2026, 11, 30, 14, 5), model="m", prompt_version="05.1",
        fields=[fields[n] for n in FIELD_NAMES], text_sha256=SHA,
    )


def status(value: str = "accepted", reasons: tuple[str, ...] = (), decision: str | None = None,
           decision_value: str | None = None, holds: bool = True) -> FieldStatusView:
    return FieldStatusView(value, reasons, decision, decision_value, holds)


def statuses(**over: FieldStatusView) -> dict[str, FieldStatusView]:
    base = {n: status() for n in FIELD_NAMES}
    base[NET] = status("rejected", ("значение отклонено",))
    base[END] = status("not_found")
    base.update(over)
    return base


def rows_by_field(table: docview.FieldsTable) -> dict[str, docview.FieldRow]:
    return {row.field: row for group in table.groups for row in group.rows}


# --- the module ---------------------------------------------------------------------------


def test_module_uses_neither_gradio_nor_the_database() -> None:
    out = subprocess.run(
        [sys.executable, "-c", "import sys, docreader.docview; print('gradio' in sys.modules)"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert out == "False"
    tree = ast.parse(Path(docview.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
    assert not {"psycopg", "docreader.db", "docreader.screen", "gradio"} & imported


# --- groups and order (FR-003, clarification 2026-12-01) ---------------------------------


def test_groups_are_catalog_groups_of_the_extracted_fields_in_order() -> None:
    table = docview.build_fields_table(DOC, view(), statuses())
    assert tuple(g.title for g in table.groups) == GROUPS
    assert [[r.field for r in g.rows] for g in table.groups] == [
        [NUMBER], [CUSTOMER, CONTRACTOR], [NET, GROSS], [END],
    ]
    assert table.document_id == DOC and table.message == "" and table.statuses_note == ""


def test_header_is_the_header_of_fields() -> None:
    v = view()
    table = docview.build_fields_table(DOC, v, statuses())
    assert table.header == render.render_fields_text(v, statuses()).splitlines()[0]


# --- values, quotes and links (FR-004, research R-5) -------------------------------------


def test_found_value_with_quote_place_and_link() -> None:
    row = rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[CUSTOMER]
    assert row.label == LABELS[CUSTOMER]
    assert row.value == "Альфа (как в тексте: «текст Альфа»)"
    assert row.where == "D-0001/2.2, стр. 2"
    assert row.quote == "Цитата для Альфа"
    assert row.link == Link(DOC, 40, 60, SHA, "D-0001/2.2, стр. 2")


def test_found_value_whose_clause_is_gone_keeps_its_link() -> None:
    row = rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[GROSS]
    assert row.where == "пункт не найден в разборе"
    assert row.link == Link(DOC, 120, 140, SHA, "пункт не найден в разборе")


def test_not_found_has_no_quote_and_no_link() -> None:
    row = rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[END]
    assert (row.value, row.quote, row.where, row.link) == ("не найдено", "", "", None)


def test_rejected_shows_the_reason_and_has_no_link() -> None:
    row = rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[NET]
    assert row.value == "цитата не найдена в тексте"
    assert (row.quote, row.link) == ("", None)


# --- statuses (FR-005) --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "word", "attention"),
    [("accepted", "принято", False), ("needs_review", "⚠ требует просмотра", True),
     ("rejected", "⚠ отклонено", True), ("not_found", "не найдено", False)],
)
def test_status_words_and_attention(value: str, word: str, attention: bool) -> None:
    table = docview.build_fields_table(
        DOC, view(), statuses(**{NUMBER: status(value, ("причина один", "причина два"))})
    )
    row = rows_by_field(table)[NUMBER]
    assert row.status == word
    assert row.attention is attention
    assert row.reasons == "причина один; причина два"


def test_no_reasons_is_an_empty_string() -> None:
    assert rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[NUMBER].reasons == ""


def test_without_statuses_every_status_says_so() -> None:
    table = docview.build_fields_table(DOC, view(), None)
    assert all(r.status == STALE and not r.attention for r in rows_by_field(table).values())
    assert table.statuses_note == (
        "Статусы: проверки не выполнены или устарели — docreader check D-0001"
    )


# --- decisions (FR-006, research R-7) -----------------------------------------------------


@pytest.mark.parametrize(
    "decision",
    [status(decision="confirm"),
     status("needs_review", decision="correct", decision_value="Гамма", holds=False),
     status("not_found", decision="absent")],
)
def test_decision_line_is_the_line_of_fields(decision: FieldStatusView) -> None:
    rows = rows_by_field(docview.build_fields_table(DOC, view(), statuses(**{CUSTOMER: decision})))
    assert rows[CUSTOMER].decision == render.field_decision_line(decision)
    assert rows[CUSTOMER].decision != ""


def test_no_decision_shows_nothing() -> None:
    row = rows_by_field(docview.build_fields_table(DOC, view(), statuses()))[CUSTOMER]
    assert row.decision == ""


def test_system_value_stays_beside_the_decision() -> None:
    decided = status(decision="correct", decision_value="Гамма")
    rows = rows_by_field(docview.build_fields_table(DOC, view(), statuses(**{CUSTOMER: decided})))
    assert rows[CUSTOMER].value.startswith("Альфа")
    assert "Гамма" in rows[CUSTOMER].decision


# --- messages instead of the table (research R-9) ----------------------------------------


def test_error_of_load_fields_replaces_the_table() -> None:
    error = UserError("Поля D-0001 не извлекались — выполните docreader extract D-0001")
    table = docview.build_fields_table(DOC, error, None)
    assert table.message == str(error)
    assert table.groups == () and table.header == "" and table.statuses_note == ""


# --- Gradio state (research R-10) ---------------------------------------------------------


def test_the_table_can_be_hashed_by_gradio() -> None:
    from gradio import utils

    def build() -> docview.FieldsTable:
        decided = status(decision="correct", decision_value="Гамма")
        return docview.build_fields_table(DOC, view(), statuses(**{CUSTOMER: decided}))

    assert utils.deep_hash(build()) == utils.deep_hash(build())
    assert hash(build())  # every part is a tuple of frozen dataclasses


# --- T013: the list (FR-001, FR-002, FR-007; data-model.md «PartyCell», «DocListRow») -----

from docreader.checks import CellState  # noqa: E402
from docreader.stages import STAGES  # noqa: E402
from docreader.table_query import Cell, DocRow  # noqa: E402

LIST_HEADERS = ("ID", "Файл", "Номер", "Заказчик", "Подрядчик", "Распознавание", "Чтение",
                "Структура", "Извлечение", "Проверки", "Индексация")


def listed(doc_id: str, name: str, **stages: tuple[str, str | None]) -> dict:
    return {
        "id": doc_id, "original_name": name, "page_count": 2, "added_at": "2026-12-01T10:00:00",
        "page_kinds": {"text": 2, "scan": 0, "scan_with_text": 0},
        "stages": {
            s: {"state": st, "reason": reason, "run": None} for s, (st, reason) in stages.items()
        },
    }


def cells(doc_id: str, **over: Cell) -> DocRow:
    base = {n: Cell(CellState.EFFECTIVE, f"{n}-value", None, ()) for n in FIELD_NAMES}
    base.update(over)
    return DocRow(doc_id, base)


def test_list_headers() -> None:
    assert docview.LIST_HEADERS == LIST_HEADERS


def test_rows_keep_the_order_and_names() -> None:
    docs = [listed("D-0002", "b.pdf"), listed("D-0001", "a.pdf")]
    rows = docview.build_rows(docs, [cells("D-0001"), cells("D-0002")])
    assert [(r.document_id, r.name) for r in rows] == [("D-0002", "b.pdf"), ("D-0001", "a.pdf")]


@pytest.mark.parametrize(
    ("cell", "text", "mark"),
    [(Cell(CellState.EFFECTIVE, "12/34", None, ()), "12/34", ""),
     (Cell(CellState.EFFECTIVE, "Гамма", None, ("human_corrected",)), "Гамма", ""),
     (Cell(CellState.UNREVIEWED, "12/34", None, ()), "12/34", "требует просмотра"),
     (Cell(CellState.NEEDS_REVIEW, None, None, ()), "—", "требует просмотра"),
     (Cell(CellState.REJECTED, None, None, ()), "—", "отклонено"),
     (Cell(CellState.NOT_FOUND, None, None, ()), "—", "не найдено"),
     (Cell(CellState.NO_EXTRACTION, None, None, ()), "—", "поля не извлечены"),
     (Cell(CellState.CHECKS_STALE, None, None, ()), "—", "проверки не выполнены или устарели")],
)
def test_party_cells_follow_the_table_of_feature_10(cell: Cell, text: str, mark: str) -> None:
    (row,) = docview.build_rows([listed("D-0001", "a.pdf")], [cells("D-0001", **{NUMBER: cell,
                                CUSTOMER: cell, CONTRACTOR: cell})])
    for party in (row.number, row.customer, row.contractor):
        assert party == docview.PartyCell(text, mark)


def test_stage_words_reasons_and_missing_stages() -> None:
    doc = listed("D-0001", "a.pdf", reading=("done", None),
                 structure=("needs_review", "пропуск номера"), extraction=("pending", None),
                 checks=("failed", "ошибка правил"))
    (row,) = docview.build_rows([doc], [cells("D-0001")])
    by_stage = {stage: (word, reason) for stage, word, reason in row.stages}
    assert [s for s, _, _ in row.stages] == list(STAGES)
    assert by_stage["reading"] == ("готово", "")
    assert by_stage["structure"] == ("требует просмотра", "пропуск номера")
    assert by_stage["extraction"] == ("ожидает", "")
    assert by_stage["checks"] == ("ошибка", "ошибка правил")
    assert by_stage["recognition"] == ("—", "")


def test_table_cells_put_value_and_mark_in_one_cell() -> None:
    doc = listed("D-0001", "a.pdf", reading=("done", None))
    row_cells = cells("D-0001",
                      **{NUMBER: Cell(CellState.EFFECTIVE, "12/34", None, ()),
                         CUSTOMER: Cell(CellState.UNREVIEWED, "Альфа", None, ()),
                         CONTRACTOR: Cell(CellState.NO_EXTRACTION, None, None, ())})
    (line,) = docview.table_cells(docview.build_rows([doc], [row_cells]))
    assert len(line) == len(LIST_HEADERS)
    assert line[:5] == ["D-0001", "a.pdf", "12/34", "Альфа ⚠ требует просмотра",
                        "— (поля не извлечены)"]
    assert line[6] == "готово" and line[5] == "—"


def test_review_line_names_the_stages_and_reasons() -> None:
    doc = listed("D-0001", "a.pdf", reading=("needs_review", "низкое качество"),
                 structure=("needs_review", "пропуск номера"), extraction=("done", None))
    (row,) = docview.build_rows([doc], [cells("D-0001")])
    assert docview.review_line(row) == (
        "Требует просмотра: Чтение — низкое качество; Структура — пропуск номера"
    )
    (clean,) = docview.build_rows([listed("D-0002", "b.pdf", reading=("done", None))],
                                  [cells("D-0002")])
    assert docview.review_line(clean) == ""


def test_rows_can_be_hashed_by_gradio() -> None:
    from gradio import utils

    rows = docview.build_rows([listed("D-0001", "a.pdf", reading=("done", None))],
                              [cells("D-0001")])
    assert utils.deep_hash(rows) and hash(rows)


# --- T015: the details of a document (FR-010–FR-012; data-model.md «DetailsView») -------


def shown(**over: object) -> dict:
    doc = listed("D-0001", "a.pdf", reading=("done", None), structure=("needs_review", "пропуск"))
    doc["stages"]["reading"]["run"] = {
        "id": 5, "started_at": "2026-11-30T14:05:00", "code_version": "abc1234", "label": "б4",
    }
    doc.update(
        sha256="f" * 64, copy_path="/data/originals/f.pdf", source_path="/in/a.pdf",
        size_bytes=1234, note=None, intake_run_id=1,
        pages=[
            {"page_number": 1, "kind": "text", "char_count": 900, "image_coverage": 0.0,
             "invisible_text_share": None, "recognition": None},
            {"page_number": 2, "kind": "scan", "char_count": 0, "image_coverage": 0.98,
             "invisible_text_share": None,
             "recognition": {"engine": "tesseract", "engine_version": "5.5.4", "dpi": 300,
                             "turn": 0, "quality": 0.91, "ink_share": 0.1,
                             "recognized_at": "2026-11-30T14:06:00", "run_id": 4,
                             "error": None}},
        ],
    )
    doc.update(over)
    return doc


def test_details_lines_are_the_lines_of_show_before_the_pages() -> None:
    doc = shown()
    text = render.render_show_text(doc).splitlines()
    head = text[: text.index("Страницы:") - 1]  # without the blank line and «Страницы:»
    assert docview.build_details(doc, "ok").lines == tuple(head)
    assert any("(запуск 5, 2026-11-30 14:05, версия abc1234, метка б4)" in ln for ln in head)


@pytest.mark.parametrize(
    ("state", "text"),
    [("ok", "на месте"), ("missing", "копия не найдена в папке данных"),
     ("changed", "копия изменена (SHA-256 не совпадает); проверить: docreader verify")],
)
def test_copy_state_words(state: str, text: str) -> None:
    assert docview.build_details(shown(), state).copy == text


def test_pages_one_line_each_with_the_recognition_of_show() -> None:
    doc = shown()
    pages = docview.build_details(doc, "ok").pages
    assert [p.number for p in pages] == [1, 2]
    assert pages[0].kind == render.KIND_LABELS["text"] and pages[0].recognition == ""
    assert pages[1].kind == render.KIND_LABELS["scan"]
    assert pages[1].chars == 0 and pages[1].image_share == "98%"
    assert pages[1].recognition == render.recognition_text(doc["pages"][1]["recognition"])
    assert pages[1].recognition in render.render_show_text(doc)


def test_details_can_be_hashed_by_gradio() -> None:
    from gradio import utils

    details = docview.build_details(shown(), "ok")
    assert utils.deep_hash(details) and hash(details)


# --- T017: the filter (FR-008; research R-6; clarification 2026-12-01, U1) ---------------


def filter_rows_fixture() -> tuple[docview.DocListRow, ...]:
    docs = [
        listed("D-0001", "Alpha-contract.pdf", reading=("done", None)),
        listed("D-0002", "beta.pdf", reading=("needs_review", "низкое качество")),
        listed("D-0003", "gamma.pdf", reading=("failed", "файл повреждён")),
    ]
    rows = [
        cells("D-0001", **{NUMBER: Cell(CellState.EFFECTIVE, "12/34", None, ()),
                           CUSTOMER: Cell(CellState.EFFECTIVE, "ООО Ромашка", None, ())}),
        cells("D-0002", **{NUMBER: Cell(CellState.UNREVIEWED, "К-21", None, ()),
                           CUSTOMER: Cell(CellState.EFFECTIVE, "АО Василёк", None, ())}),
        cells("D-0003", **{NUMBER: Cell(CellState.NO_EXTRACTION, None, None, ()),
                           CUSTOMER: Cell(CellState.NO_EXTRACTION, None, None, ())}),
    ]
    return docview.build_rows(docs, rows)


@pytest.mark.parametrize(
    ("text", "ids"),
    [("d-0002", ["D-0002"]), ("ALPHA", ["D-0001"]), ("12/3", ["D-0001"]),
     ("ромашк", ["D-0001"]), ("ВАСИЛЁК", ["D-0002"]),
     ("требует просмотра", ["D-0002"]), ("ошибка", ["D-0003"]),
     ("поля не извлечены", ["D-0003"]), ("нет такого", [])],
)
def test_filter_searches_the_whole_shown_row(text: str, ids: list[str]) -> None:
    assert [r.document_id for r in docview.filter_rows(filter_rows_fixture(), text)] == ids


# None: Gradio sends a Textbox that was never typed in as None on page load (quickstart Б1)
@pytest.mark.parametrize("text", ["", "   ", None])
def test_empty_filter_keeps_every_row_in_order(text: str | None) -> None:
    rows = filter_rows_fixture()
    assert docview.filter_rows(rows, text) == rows


def test_filter_returns_a_tuple() -> None:
    assert isinstance(docview.filter_rows(filter_rows_fixture(), "d-"), tuple)


# --- feature 12e: the decision actions of a row (T008; research R-10) -----------------------


def test_actions_and_shown_of_rows() -> None:
    from docreader.decisions import Shown

    table = docview.build_fields_table(DOC, view(), statuses(
        **{GROSS: FieldStatusView("needs_review", ("НДС не сходится",), None, None, True,
                                  ("document_needs_review",), None),
           CUSTOMER: FieldStatusView("accepted", (), "correct", "Гамма", True,
                                     ("human_corrected",), "Гамма")},
    ))
    rows = rows_by_field(table)
    assert rows[GROSS].actions == ("absent", "confirm", "correct")
    assert rows[GROSS].shown == Shown(DOC, GROSS, "found", "1200000.00", "needs_review",
                                      ("document_needs_review",), None, None)
    assert rows[NET].actions == ("absent", "correct")  # rejected: nothing to confirm
    assert rows[NET].shown == Shown(DOC, NET, "rejected", None, "rejected", (), None, None)
    assert rows[CUSTOMER].actions == ("absent", "confirm", "correct", "undo")
    assert rows[CUSTOMER].shown == Shown(DOC, CUSTOMER, "found", "Альфа", "accepted",
                                         ("human_corrected",), "correct", "Гамма")
    for name in (NUMBER, CONTRACTOR, END):  # accepted / not found without a decision
        assert rows[name].actions == () and rows[name].shown is None, name


def test_no_actions_without_statuses() -> None:
    table = docview.build_fields_table(DOC, view(), None)
    for row in rows_by_field(table).values():
        assert row.actions == () and row.shown is None


# --- the row a click in the document list chose (12e, Mac check Б1: IndexError) ---


def _list_row(doc: str) -> docview.DocListRow:
    empty = docview.PartyCell("—", "")
    return docview.DocListRow(doc, f"{doc}.pdf", empty, empty, empty, ())


def test_pick_row_by_the_id_in_the_clicked_row() -> None:
    rows = (_list_row("D-0001"), _list_row("D-0002"), _list_row("D-0003"))
    # the table was sorted in the browser: the index is not the place in `rows`
    assert docview.pick_row(rows, [0, 1], ["D-0003", "x.pdf"]) is rows[2]


def test_pick_row_without_the_clicked_document() -> None:
    rows = (_list_row("D-0001"),)
    # the rows kept for the tab are empty or stale (the screen was restarted): no guess
    assert docview.pick_row((), [5, 0], ["D-0009"]) is None
    assert docview.pick_row(rows, [0, 0], ["D-0009"]) is None


def test_pick_row_by_index_only_without_a_row_value() -> None:
    rows = (_list_row("D-0001"), _list_row("D-0002"))
    assert docview.pick_row(rows, [1, 0], None) is rows[1]
    assert docview.pick_row(rows, 0, []) is rows[0]
    assert docview.pick_row(rows, [2, 0], None) is None
    assert docview.pick_row(rows, [-1, 0], None) is None
