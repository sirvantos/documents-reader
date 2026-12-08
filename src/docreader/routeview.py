"""What the screen shows of a route and of a table answer (feature 12f, research R-3, R-4).

No Gradio: plain data built from `routing` decisions and `table_answer` answers; the words
of the cells and lines come from `render.py`, so the screen says what the command line says.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from docreader import render
from docreader import table_query as tq
from docreader.routing import RouteDecision
from docreader.table_answer import TableAnswer, TableOutcome

SCREEN_NOTES: dict[str, str] = {
    "default_route": ("Маршрут выбран по умолчанию: в вопросе нет признаков подсчёта или "
                      "перечня; по таблице — «Выполнить по таблице»"),
    "not_a_count": ("Похоже на вопрос по таблице: ответ по тексту — не подсчёт по всем "
                    "договорам; по таблице — «Выполнить по таблице»"),
    "several_documents": ("В вопросе несколько договоров — поиск не ограничен; укажите один "
                          "в поле «Договор»"),
    "second_part": "Вторая часть вопроса не выполнена — задайте её отдельно",
    "table_no_answer": "По таблице ответа нет; по тексту — «Выполнить по тексту»",
}
SCREEN_NOT_A_COUNT_FIELD = (
    "Похоже на вопрос по таблице: ответ по тексту — не подсчёт по всем договорам; "
    "по таблице — очистите поле «Договор» и задайте вопрос с маршрутом «таблица»"
)
SCREEN_COUNTING = (
    "Вопрос похож на подсчёт договоров — ответ по тексту не считает договоры по всему "
    "набору; по таблице — «Выполнить по таблице»"
)

COLUMNS = ("ID", "Номер", "Заказчик", "Подрядчик", "Без НДС", "С НДС", "Окончание", "Пункт")
COLUMN_FIELDS: dict[str, str | None] = {
    "ID": None, "Номер": "contract_number", "Заказчик": "customer_name_short",
    "Подрядчик": "contractor_name_short", "Без НДС": "amount_without_vat",
    "С НДС": "amount_with_vat", "Окончание": "contract_end_date", "Пункт": None,
}
REMOVED_MARK = ", удалён из реестра"
REFUSED_NOTE = "Поиск по тексту не подставляется"


@dataclass(frozen=True)
class RouteLineView:
    line: str
    notes: tuple[str, ...]
    warnings: tuple[str, ...]
    other_route: str  # table | text


def build_route_view(
    decision: RouteDecision, notes: Iterable[str], warnings: Iterable[str],
) -> RouteLineView:
    texts = []
    for code in notes:
        if code == "not_a_count" and decision.document_source == "parameter":
            texts.append(SCREEN_NOT_A_COUNT_FIELD)
        else:
            texts.append(SCREEN_NOTES[code])
    return RouteLineView(
        line=render.route_line(decision),
        notes=tuple(texts),
        warnings=tuple(warnings),
        other_route="text" if decision.route == "table" else "table",
    )


@dataclass(frozen=True)
class TableRowView:
    document_id: str
    number: str
    customer: str
    contractor: str
    without_vat: str
    with_vat: str
    end_date: str
    clause: str
    removed: bool

    def cells(self) -> tuple[str, ...]:
        id_cell = self.document_id + (REMOVED_MARK if self.removed else "")
        return (id_cell, self.number, self.customer, self.contractor, self.without_vat,
                self.with_vat, self.end_date, self.clause)


@dataclass(frozen=True)
class TableView:
    head: str
    condition: str | None
    matched: str | None
    other: str | None
    heading: str | None
    rows: tuple[TableRowView, ...]
    shown: int
    excluded: str | None
    reason: str | None
    refused_note: str | None
    provenance: str
    stale: str | None


def _row_view(item: tq.ResultRow, query: tq.TableQuery, removed: bool) -> TableRowView:
    cells = item.row.cells

    def plain(field: str) -> str:
        return render.table_cell_text(cells[field], cells[field].value)

    def amount(field: str) -> str:
        value = cells[field].value
        return render.table_cell_text(cells[field], None if value is None
                                      else tq.format_amount(value))

    return TableRowView(
        document_id=item.row.document_id,
        number=plain("contract_number"),
        customer=plain("customer_name_short"),
        contractor=plain("contractor_name_short"),
        without_vat=amount("amount_without_vat"),
        with_vat=amount("amount_with_vat"),
        end_date=plain("contract_end_date"),
        clause=render.table_row_clause(item, query) or "",
        removed=removed,
    )


def build_table_view(
    answer: TableAnswer, list_rows: int, *,
    removed: frozenset[str] = frozenset(), stale: str | None = None,
) -> TableView:
    result = answer.result
    answered = answer.outcome is TableOutcome.ANSWERED and result is not None
    condition = matched = other = heading = excluded = reason = refused_note = None
    rows: tuple[TableRowView, ...] = ()
    if answered and result is not None:
        query = result.query
        condition = f"Условие: {tq.describe(query)}"
        if result.matched_names:
            matched = f"Совпали наименования: {', '.join(result.matched_names)}"
        if answer.other:
            other = f"Выполнен первый запрос; не выполнено: {answer.other}"
        if result.count == 0:
            heading = "Таких договоров нет."
        else:
            word = "Договоры" if query.action == "list" else "Из каких договоров"
            heading = f"{word} ({result.count})"
        rows = tuple(_row_view(item, query, item.row.document_id in removed)
                     for item in result.rows)
        excluded = render.excluded_line(result)
    else:
        if answer.reason:
            reason = f"Причина: {answer.reason}"
        if answer.outcome is TableOutcome.REFUSED:
            refused_note = REFUSED_NOTE
    return TableView(
        head=render.table_head(answer), condition=condition, matched=matched, other=other,
        heading=heading, rows=rows, shown=list_rows, excluded=excluded, reason=reason,
        refused_note=refused_note, provenance=render.table_provenance_line(answer),
        stale=stale,
    )


def cell_target(
    row_value: Sequence[object] | None, column: str
) -> tuple[str, str | None] | None:
    """The document and the field a click on a cell of the answer list leads to.

    None without a row or with an empty first cell; the field is None for the «ID» and
    «Пункт» columns and for a column the list does not have (research R-5).
    """
    if not row_value or not str(row_value[0]):
        return None
    document = str(row_value[0]).removesuffix(REMOVED_MARK)
    return document, COLUMN_FIELDS.get(column)
