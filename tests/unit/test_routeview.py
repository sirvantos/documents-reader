"""What the screen shows of a route and of a table answer (feature 12f, T007).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

research R-3, R-4; data-model.md «Данные для показа»; FR-002, FR-003, FR-008.

Interface of `docreader.routeview` (no Gradio):
- `SCREEN_NOTES: dict[str, str]` — screen words of the route note codes; `SCREEN_COUNTING`;
  `COLUMNS` — the column titles of a table answer, `COLUMN_FIELDS` — column → catalog field
  (`None` for «ID» and «Пункт»);
- `RouteLineView(line, notes, warnings, other_route)` with tuples of strings;
  `build_route_view(decision, notes, warnings) -> RouteLineView`;
- `TableRowView(document_id, number, customer, contractor, without_vat, with_vat, end_date,
  clause, removed)`, `.cells() -> tuple[str, ...]` in the order of `COLUMNS` (the id
  column carries «, удалён из реестра» for a removed contract, the clause column is "" when
  there is none);
- `TableView(head, condition, matched, other, heading, rows, shown, excluded, reason,
  refused_note, provenance, stale)`; `build_table_view(answer, list_rows, *,
  removed=frozenset(), stale=None) -> TableView`.
"""

from __future__ import annotations

import dataclasses
import sys
from datetime import date

import pytest

from docreader import render, routeview, routing
from docreader import table_query as tq
from docreader.checks import CellState
from docreader.table_answer import TableAnswer, TableOutcome
from tests.unit.test_table_render import PROVENANCE, answer, cell, query, row

CODES = ("default_route", "not_a_count", "several_documents", "second_part", "table_no_answer")


# --- the route line -------------------------------------------------------------------


def test_every_screen_note_code_has_screen_words() -> None:
    assert set(routeview.SCREEN_NOTES) == set(CODES)
    for text in [*routeview.SCREEN_NOTES.values(), routeview.SCREEN_COUNTING]:
        assert "docreader" not in text and "--" not in text, text


def test_route_view_of_cues() -> None:
    q = "Сколько договоров? И какие штрафы?"
    decision = routing.choose_route(q)
    notes = routing.route_notes(decision, passages=None, include_unreviewed=False,
                               table_outcome="answered")
    got = routeview.build_route_view(decision, notes, [])
    assert got.line == render.route_line(decision)
    assert got.notes == tuple(routeview.SCREEN_NOTES[code] for code in notes)
    assert got.warnings == () and got.other_route == "text"


def test_route_view_keeps_the_order_and_warnings() -> None:
    decision = routing.manual_route("text", "Сколько договоров?", None)
    got = routeview.build_route_view(
        decision, ["several_documents", "second_part"], [routeview.SCREEN_COUNTING])
    assert got.notes == (routeview.SCREEN_NOTES["several_documents"],
                         routeview.SCREEN_NOTES["second_part"])
    assert got.warnings == (routeview.SCREEN_COUNTING,)
    assert got.other_route == "table"
    assert got.line == "Маршрут: текст — выбран вручную; признаки 11.1"


def test_not_a_count_with_the_document_field_says_clear_it() -> None:
    q = "Сколько договоров дороже миллиона?"
    by_field = routeview.build_route_view(routing.choose_route(q, "D-0001"), ["not_a_count"], [])
    by_question = routeview.build_route_view(
        routing.choose_route("Сколько договоров дороже миллиона в D-0001?"), ["not_a_count"], [])
    assert by_question.notes == (routeview.SCREEN_NOTES["not_a_count"],)
    assert "«Выполнить по таблице»" in by_question.notes[0]
    (text,) = by_field.notes
    assert text != routeview.SCREEN_NOTES["not_a_count"]
    assert "очистите поле «Договор»" in text and "маршрутом «таблица»" in text
    assert "«Выполнить по таблице»" not in text


# --- the table answer -------------------------------------------------------------------


def answers() -> list[TableAnswer]:
    unreviewed = cell(CellState.UNREVIEWED, "900000.00", "D-0003/2.1")
    corrected = tq.Cell(CellState.EFFECTIVE, "1500000.00", "D-0004/2.1", ("human_corrected",))
    rows = [
        row(1), row(2, amount_with_vat=cell(CellState.NEEDS_REVIEW)),
        row(3, amount_without_vat=unreviewed), row(4, amount_without_vat=corrected),
        row(5, amount_without_vat=cell(CellState.REJECTED)),
        *[row(n) for n in range(6, 30)],
    ]
    by_amount = query(action="count", field="amount_without_vat", op="gt", value="500000")
    return [
        answer(query(), rows),                       # list, 29 rows
        answer(by_amount, rows),                     # count, with «не учтено»
        answer(query(value="ООО «Нет такого»"), rows),  # zero
        dataclasses.replace(answer(by_amount, rows), other="а также сроки"),
    ]


def no_answer(outcome: TableOutcome, reason: str | None) -> TableAnswer:
    return TableAnswer(
        question="Кто подписал?", outcome=outcome, result=None, reason=reason, other=None,
        retried=False, today=date(2026, 11, 28), provenance=PROVENANCE, seconds=1.0,
    )


def amount_text(item_cell: tq.Cell) -> str:
    shown = None if item_cell.value is None else tq.format_amount(item_cell.value)
    return render.table_cell_text(item_cell, shown)


@pytest.mark.parametrize("index", range(4))
def test_table_view_is_the_printed_answer(index: int) -> None:
    got_answer = answers()[index]
    text = render.render_table_text(got_answer, 20)
    view = routeview.build_table_view(got_answer, 20)
    result = got_answer.result
    assert result is not None
    assert view.head == render.table_head(got_answer)
    assert view.condition == f"Условие: {tq.describe(result.query)}"
    assert view.excluded == render.excluded_line(result)
    assert view.reason is None and view.refused_note is None and view.stale is None
    assert view.shown == 20 and len(view.rows) == result.count
    if result.count == 0:
        assert view.heading == "Таких договоров нет."
    elif result.query.action == "list":
        assert view.heading == f"Договоры ({result.count})"
    else:
        assert view.heading == f"Из каких договоров ({result.count})"
    if got_answer.other:
        assert view.other == f"Выполнен первый запрос; не выполнено: {got_answer.other}"
    else:
        assert view.other is None
    for line in (view.head, view.condition, view.matched, view.other, view.heading,
                 view.excluded, view.provenance):
        if line is not None:
            assert line in text, line
    assert view.provenance.startswith("Получено: ")
    for item, shown in zip(result.rows, view.rows, strict=True):
        cells = item.row.cells
        assert shown.document_id == item.row.document_id and shown.removed is False
        assert shown.number == render.table_cell_text(cells["contract_number"],
                                                      cells["contract_number"].value)
        assert shown.customer == render.table_cell_text(cells["customer_name_short"],
                                                        cells["customer_name_short"].value)
        assert shown.without_vat == amount_text(cells["amount_without_vat"])
        assert shown.with_vat == amount_text(cells["amount_with_vat"])
        assert shown.end_date == render.table_cell_text(cells["contract_end_date"],
                                                        cells["contract_end_date"].value)


def test_cell_words_of_rows() -> None:
    view = routeview.build_table_view(answers()[1], 20)
    by_id = {r.document_id: r for r in view.rows}
    assert by_id["D-0004"].without_vat == "1 500 000,00 (исправлено аналитиком)"
    assert by_id["D-0002"].with_vat == "—, требует просмотра"
    assert "D-0003" not in by_id  # unreviewed values are not counted (FR-014)


def test_clause_is_the_clause_of_the_condition_field() -> None:
    view = routeview.build_table_view(answers()[1], 20)
    assert view.rows[0].clause == f"{view.rows[0].document_id}/2.1"
    party = routeview.build_table_view(answers()[0], 20)
    assert party.rows[0].clause == f"{party.rows[0].document_id}/преамбула"


def test_matched_names() -> None:
    got_answer = answers()[0]
    assert got_answer.result is not None
    with_names = dataclasses.replace(
        got_answer, result=dataclasses.replace(got_answer.result, matched_names=("ООО «Альфа»",)))
    view = routeview.build_table_view(with_names, 20)
    assert view.matched == "Совпали наименования: ООО «Альфа»"
    assert view.matched in render.render_table_text(with_names, 20)
    assert routeview.build_table_view(answers()[1], 20).matched is None  # amount condition


def test_shown_is_list_rows_and_rows_are_all() -> None:
    view = routeview.build_table_view(answers()[0], 5)
    assert view.shown == 5 and len(view.rows) == 29


def test_cells_follow_the_columns() -> None:
    view = routeview.build_table_view(answers()[1], 20)
    first = view.rows[0]
    assert routeview.COLUMNS == ("ID", "Номер", "Заказчик", "Подрядчик", "Без НДС", "С НДС",
                                 "Окончание", "Пункт")
    assert first.cells() == (first.document_id, first.number, first.customer, first.contractor,
                             first.without_vat, first.with_vat, first.end_date, first.clause)
    assert routeview.COLUMN_FIELDS == {
        "ID": None, "Номер": "contract_number", "Заказчик": "customer_name_short",
        "Подрядчик": "contractor_name_short", "Без НДС": "amount_without_vat",
        "С НДС": "amount_with_vat", "Окончание": "contract_end_date", "Пункт": None,
    }


def test_removed_contracts_are_marked() -> None:
    view = routeview.build_table_view(answers()[1], 20, removed=frozenset({"D-0001"}))
    by_id = {r.document_id: r for r in view.rows}
    assert by_id["D-0001"].removed is True
    assert by_id["D-0001"].cells()[0] == "D-0001, удалён из реестра"
    assert by_id["D-0002"].removed is False and by_id["D-0002"].cells()[0] == "D-0002"


def test_stale_mark_is_kept() -> None:
    mark = "Ответ получен по прежним данным"
    assert routeview.build_table_view(answers()[1], 20, stale=mark).stale == mark


@pytest.mark.parametrize("outcome", [TableOutcome.REFUSED, TableOutcome.CLARIFY,
                                     TableOutcome.UNSUPPORTED, TableOutcome.REJECTED,
                                     TableOutcome.FAILED])
def test_no_answer(outcome: TableOutcome) -> None:
    got_answer = no_answer(outcome, "нет таких сведений")
    text = render.render_table_text(got_answer, 20)
    view = routeview.build_table_view(got_answer, 20)
    assert view.head == render.table_head(got_answer)
    assert view.reason == "Причина: нет таких сведений" and view.reason in text
    assert view.rows == () and view.heading is None and view.condition is None
    assert view.excluded is None and view.provenance in text
    if outcome is TableOutcome.REFUSED:
        assert view.refused_note == "Поиск по тексту не подставляется"
        assert view.refused_note in text
    else:
        assert view.refused_note is None


def test_no_reason() -> None:
    assert routeview.build_table_view(no_answer(TableOutcome.FAILED, None), 20).reason is None


def test_module_does_not_import_gradio() -> None:
    sys.modules.pop("docreader.routeview", None)
    before = "gradio" in sys.modules
    import docreader.routeview  # noqa: F401
    assert before or "gradio" not in sys.modules


# --- T014 (US3): which contract and field a click in the answer opens ------------------
# research R-5; FR-006, FR-007.


@pytest.mark.parametrize("column", ["ID", "Пункт"])
def test_cell_target_of_id_and_clause(column: str) -> None:
    value = ["D-0004", "К-4/2026", "a", "b", "1", "2", "2026-03-31", "D-0004/2.1"]
    assert routeview.cell_target(value, column) == ("D-0004", None)


@pytest.mark.parametrize("column, field", [
    ("Номер", "contract_number"), ("Заказчик", "customer_name_short"),
    ("Подрядчик", "contractor_name_short"), ("Без НДС", "amount_without_vat"),
    ("С НДС", "amount_with_vat"), ("Окончание", "contract_end_date"),
])
def test_cell_target_of_a_value(column: str, field: str) -> None:
    value = ["D-0012", "", "", "", "", "", "", ""]
    assert routeview.cell_target(value, column) == ("D-0012", field)


def test_cell_target_of_a_removed_contract() -> None:
    value = ["D-0003, удалён из реестра", "", "", "", "", "", "", ""]
    assert routeview.cell_target(value, "С НДС") == ("D-0003", "amount_with_vat")


@pytest.mark.parametrize("value", [None, [], [""]])
def test_cell_target_without_a_row(value) -> None:  # type: ignore[no-untyped-def]
    assert routeview.cell_target(value, "ID") is None


def test_cell_target_of_an_unknown_column() -> None:
    assert routeview.cell_target(["D-0001"], "Сумма") == ("D-0001", None)
