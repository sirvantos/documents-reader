"""Data of the «Документы» tab, built without Gradio and without the database (feature 12d).

Data model: specs/016-documents-and-fields/data-model.md («Типы `docview`»); research R-5,
R-7, R-9, R-10. The texts come from the functions of `render.py` that print `docreader
fields` and `show`, so the tab and the commands show the same data (12a FR-010, FR-009).
Every type holds tuples, never lists or dicts: Gradio hashes `gr.State` (12c, Б1).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from docreader import catalog, render
from docreader.checks import CellState
from docreader.decisions import Shown, allowed_actions
from docreader.errors import DocreaderError
from docreader.fields import FIELD_NAMES
from docreader.fieldview import FieldStatusView, FieldsView, FieldView
from docreader.questionview import Link
from docreader.stages import STAGES, State
from docreader.table_query import Cell, DocRow

# --- the field table (FR-003–FR-006) ------------------------------------------------------

STATUSES_STALE = "проверки не выполнены или устарели"
CLAUSE_GONE = "пункт не найден в разборе"
_ATTENTION = ("needs_review", "rejected")  # FR-005: shown with «⚠» and their reasons


@dataclass(frozen=True)
class FieldRow:
    """One field of the table as the analyst sees it."""

    field: str
    label: str
    value: str
    status: str
    reasons: str
    attention: bool
    decision: str
    quote: str
    where: str
    link: Link | None
    actions: tuple[str, ...] = ()  # decision actions open for the field (research R-6)
    shown: Shown | None = None  # the field as shown, for the decision check (R-4)


@dataclass(frozen=True)
class FieldGroup:
    title: str
    rows: tuple[FieldRow, ...]


@dataclass(frozen=True)
class FieldsTable:
    document_id: str
    header: str
    groups: tuple[FieldGroup, ...]
    message: str
    statuses_note: str


def _value(field: FieldView) -> str:
    if field.result == "found":
        return f"{field.value_normalized or ''} (как в тексте: «{field.value_text or ''}»)"
    if field.result == "not_found":
        return render.status_word("not_found")
    return field.reason or ""


def _where(field: FieldView) -> str:
    if field.result != "found":
        return ""
    if field.clause_id is None:
        return CLAUSE_GONE
    page = f", стр. {field.page}" if field.page is not None else ""
    return f"{field.clause_id}{page}"


def _link(document_id: str, field: FieldView, text_sha256: str, where: str) -> Link | None:
    """A button only for a found value with its quote's range (principle III)."""
    if field.result != "found" or field.quote_start is None or field.quote_end is None:
        return None
    if field.quote_end <= field.quote_start:
        return None
    return Link(document_id, field.quote_start, field.quote_end, text_sha256 or None, where)


def _row(document_id: str, field: FieldView, text_sha256: str,
         status: FieldStatusView | None) -> FieldRow:
    if status is None:  # checks not run or stale: the value is shown, its status not
        word, reasons, attention, decision = STATUSES_STALE, "", False, ""
    else:
        attention = status.status in _ATTENTION
        word = render.status_word(status.status)
        if attention:
            word = f"⚠ {word}"
        reasons = "; ".join(status.reasons)
        decision = render.field_decision_line(status) or ""
    actions: tuple[str, ...] = ()
    shown: Shown | None = None
    if status is not None:
        allowed = allowed_actions(
            status.status, field.result, decision=status.decision, stale=False
        )
        actions = tuple(sorted(a.value for a in allowed))
        if actions:
            shown = Shown(
                document_id, field.field, field.result, field.value_normalized, status.status,
                status.flags, status.decision, status.decision_normalized,
            )
    where = _where(field)
    return FieldRow(
        field=field.field,
        label=field.label,
        value=_value(field),
        status=word,
        reasons=reasons,
        attention=attention,
        decision=decision,
        quote=render.one_line(field.quote) if field.result == "found" and field.quote else "",
        where=where,
        link=_link(document_id, field, text_sha256, where),
        actions=actions,
        shown=shown,
    )


def build_fields_table(
    document_id: str,
    view: FieldsView | DocreaderError,
    statuses: Mapping[str, FieldStatusView] | None,
) -> FieldsTable:
    """The table of one contract's fields: catalog groups, statuses, decisions, links.

    `view` is what `fieldview.load_fields` returned, or the error it raised (not extracted,
    stale): the error's text replaces the table, as `docreader fields` prints it.
    `statuses is None`: checks not run or stale — the values are shown, the statuses not.
    """
    if isinstance(view, DocreaderError):
        return FieldsTable(document_id, "", (), str(view), "")
    rows: dict[str, list[FieldRow]] = {}
    for field in view.fields:
        status = statuses.get(field.field) if statuses is not None else None
        rows.setdefault(catalog.field(field.field).group, []).append(
            _row(document_id, field, view.text_sha256, status)
        )
    order = dict.fromkeys(f.group for f in catalog.ALL)
    groups = tuple(FieldGroup(title, tuple(rows[title])) for title in order if title in rows)
    note = "" if statuses is not None else render.NO_STATUSES_NOTE.format(id=document_id)
    return FieldsTable(document_id, render.fields_header(view), groups, "", note)


# --- the list of documents (FR-001, FR-002, FR-007) ---------------------------------------

LIST_HEADERS = (
    "ID", "Файл", "Номер", "Заказчик", "Подрядчик", "Распознавание", "Чтение",
    "Структура", "Извлечение", "Проверки", "Индексация",
)
_NO_VALUE = "—"
_NUMBER, _CUSTOMER, _CONTRACTOR = FIELD_NAMES[:3]


@dataclass(frozen=True)
class PartyCell:
    """A value (or «—») of the list and the mark of why it is doubtful or missing."""

    text: str
    mark: str


@dataclass(frozen=True)
class DocListRow:
    document_id: str
    name: str
    number: PartyCell
    customer: PartyCell
    contractor: PartyCell
    stages: tuple[tuple[str, str, str], ...]  # (stage, state word, reason or "")


def _party(cell: Cell) -> PartyCell:
    if cell.state is CellState.EFFECTIVE:
        return PartyCell(cell.value if cell.value is not None else _NO_VALUE, "")
    mark = render.table_state_word(cell.state)
    if cell.state is CellState.UNREVIEWED and cell.value is not None:
        return PartyCell(cell.value, mark)
    return PartyCell(_NO_VALUE, mark)


def _stages(document: Mapping[str, Any]) -> tuple[tuple[str, str, str], ...]:
    result = []
    for stage in STAGES:
        info = document["stages"].get(stage)
        if info is None:
            result.append((stage, _NO_VALUE, ""))
            continue
        word = render.STATE_LABELS.get(info["state"], info["state"])
        result.append((stage, word, info["reason"] or ""))
    return tuple(result)


def build_rows(
    documents: Sequence[Mapping[str, Any]], cells: Sequence[DocRow]
) -> tuple[DocListRow, ...]:
    """The list rows in the order of `documents`; party cells matched by document id."""
    by_id = {row.document_id: row.cells for row in cells}
    rows = []
    for doc in documents:
        parties = by_id[doc["id"]]
        rows.append(DocListRow(
            document_id=doc["id"],
            name=doc["original_name"],
            number=_party(parties[_NUMBER]),
            customer=_party(parties[_CUSTOMER]),
            contractor=_party(parties[_CONTRACTOR]),
            stages=_stages(doc),
        ))
    return tuple(rows)


def _party_text(cell: PartyCell) -> str:
    if cell.text == _NO_VALUE:
        return f"{_NO_VALUE} ({cell.mark})" if cell.mark else _NO_VALUE
    return f"{cell.text} ⚠ {cell.mark}" if cell.mark else cell.text


def pick_row(
    rows: Sequence[DocListRow], index: object, row_value: Sequence[object] | None
) -> DocListRow | None:
    """The row a click in the document list chose, or None when it is not in `rows`.

    The clicked row's own ID (first cell) decides: the index is the place in the browser's
    table, which may be sorted there or newer than the rows kept for the tab (a restarted
    screen). Only without a row value the index is used, and only when it is in range.
    """
    if row_value:
        doc = str(row_value[0])
        return next((row for row in rows if row.document_id == doc), None)
    place = index[0] if isinstance(index, list | tuple) and index else index
    if isinstance(place, int) and 0 <= place < len(rows):
        return rows[place]
    return None


def table_cells(rows: Sequence[DocListRow]) -> list[list[str]]:
    """The rows of `gr.Dataframe`: a value and its mark share one cell."""
    return [
        [row.document_id, row.name, _party_text(row.number), _party_text(row.customer),
         _party_text(row.contractor), *(word for _, word, _ in row.stages)]
        for row in rows
    ]


def filter_rows(rows: Sequence[DocListRow], text: str | None) -> tuple[DocListRow, ...]:
    """Rows whose shown text contains `text` (case-insensitive).

    Blank or `None` text (Gradio passes `None` on page load) keeps every row.
    """
    needle = (text or "").strip().casefold()
    if not needle:
        return tuple(rows)
    shown = table_cells(rows)
    return tuple(
        row for row, cells in zip(rows, shown, strict=True)
        if needle in "\n".join(cells).casefold()
    )


def review_line(row: DocListRow) -> str:
    """«Требует просмотра: <stage> — <reason>; …» for the stages that need review, or «»."""
    needs = render.STATE_LABELS[State.NEEDS_REVIEW]
    parts = [
        f"{render.stage_name(stage)} — {reason}" if reason else render.stage_name(stage)
        for stage, word, reason in row.stages if word == needs
    ]
    return f"Требует просмотра: {'; '.join(parts)}" if parts else ""


# --- the details of a document (FR-010–FR-012) ---------------------------------------------

COPY_WORDS = {
    "ok": "на месте",
    "missing": "копия не найдена в папке данных",
    "changed": "копия изменена (SHA-256 не совпадает); проверить: docreader verify",
}
PAGE_HEADERS = ("Стр.", "Вид", "Символов", "Изображение", "Распознавание")


@dataclass(frozen=True)
class PageLine:
    number: int
    kind: str
    chars: int
    image_share: str
    recognition: str


@dataclass(frozen=True)
class DetailsView:
    lines: tuple[str, ...]
    pages: tuple[PageLine, ...]
    copy: str


def build_details(document: Mapping[str, Any], copy: str) -> DetailsView:
    """The details block: the lines `show` prints before the pages, the pages, the copy state."""
    doc = dict(document)
    pages = tuple(
        PageLine(
            number=page["page_number"],
            kind=render.KIND_LABELS[page["kind"]],
            chars=page["char_count"],
            image_share=f"{page['image_coverage'] * 100:.0f}%",
            recognition=render.recognition_text(page["recognition"])
            if page.get("recognition") else "",
        )
        for page in doc["pages"]
    )
    return DetailsView(tuple(render.show_head_lines(doc)), pages, COPY_WORDS[copy])


def page_cells(pages: Sequence[PageLine]) -> list[list[str]]:
    """The rows of the pages `gr.Dataframe`."""
    return [[str(p.number), p.kind, str(p.chars), p.image_share, p.recognition] for p in pages]
