"""Parts of `render.py` made public for the screen (feature 12f, T003).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

research R-3, R-4; contracts/route-window.md §1: `route_line`, `table_head`,
`table_cell_text`, `excluded_line` give exactly the lines `render_route_lines` and
`render_table_text` print; the whole outputs stay as `tests/unit/test_table_render.py` and
`tests/unit/test_routing_render.py` fix them.
"""

from __future__ import annotations

import pytest

from docreader import render, routing
from docreader import table_query as tq
from docreader.checks import CellState
from tests.unit.test_table_render import answer, cell, query, row

QUESTIONS = (
    "Сколько договоров с ценой без НДС больше 500000?",
    "Какие штрафы предусмотрены за просрочку?",
    "Что в D-0003 про штрафы?",
    "Привет",
    "Сравни D-0001 и D-0002",
    "Сколько договоров? И какие штрафы?",
)


@pytest.mark.parametrize("question", QUESTIONS)
@pytest.mark.parametrize("document", [None, "D-0007"])
def test_route_line_is_the_first_line(question: str, document: str | None) -> None:
    if document and "D-0" in question:
        return  # two contracts: UserError, covered by test_routing.py
    decision = routing.choose_route(question, document)
    notes = routing.route_notes(decision, passages=None, include_unreviewed=False,
                               table_outcome=None)
    assert render.route_line(decision) == render.render_route_lines(decision, notes)[0]


def test_route_line_of_a_manual_route() -> None:
    q = "Сколько договоров?"
    assert render.route_line(routing.manual_route("table", q, None)) == (
        "Маршрут: таблица — выбран вручную; признаки 11.1"
    )
    assert render.route_line(routing.manual_route("text", q, "D-0002")) == (
        "Маршрут: текст — выбран вручную; признаки 11.1"
    )


def _answers() -> list:
    unreviewed = cell(CellState.UNREVIEWED, "900000.00", "D-0003/2.1")
    corrected = tq.Cell(CellState.EFFECTIVE, "1500000.00", "D-0004/2.1", ("human_corrected",))
    rows = [
        row(1), row(2, amount_with_vat=cell(CellState.NEEDS_REVIEW)),
        row(3, amount_without_vat=unreviewed), row(4, amount_without_vat=corrected),
        row(5, amount_without_vat=cell(CellState.REJECTED)),
    ]
    by_amount = query(action="count", field="amount_without_vat", op="gt", value="500000")
    return [
        answer(query(), rows),
        answer(by_amount, rows),
        answer(by_amount, rows, include_unreviewed=True),
        answer(query(value="ООО «Нет такого»"), rows),
    ]


@pytest.mark.parametrize("index", range(4))
def test_table_parts_are_the_printed_lines(index: int) -> None:
    got = _answers()[index]
    text = render.render_table_text(got, 20)
    lines = text.splitlines()
    assert render.table_head(got) == lines[0]
    assert got.result is not None
    excluded = render.excluded_line(got.result)
    if excluded is None:
        assert not any(line.startswith("Не учтено") for line in lines)
    else:
        assert excluded in lines
    for item in got.result.rows:
        for field, item_cell in item.row.cells.items():
            shown = item_cell.value
            if shown is not None and field.startswith("amount"):
                shown = tq.format_amount(shown)
            word = render.table_cell_text(item_cell, shown)
            assert word in text, (field, word)


def test_cell_words() -> None:
    assert render.table_cell_text(cell(CellState.EFFECTIVE, "x"), "x") == "x"
    corrected = tq.Cell(CellState.EFFECTIVE, "x", None, ("human_corrected",))
    assert render.table_cell_text(corrected, "x") == "x (исправлено аналитиком)"
    assert render.table_cell_text(cell(CellState.UNREVIEWED, "x"), "x") == "x, требует просмотра"
    assert render.table_cell_text(cell(CellState.REJECTED), None) == "—, отклонено"
