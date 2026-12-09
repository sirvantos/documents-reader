"""Rendering of the `docreader add` intake report (pure functions, no I/O).

The report dict has the shape described in specs/001-document-intake/contracts/cli.md.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import PurePath
from typing import TYPE_CHECKING

from docreader import table_query as tq
from docreader.answer_check import AnswerOutcome, ClaimStatus
from docreader.check_queue import CheckLoadReport, QueueBuilt
from docreader.checks import CHECKS_VERSION, CellState, CheckReport, CheckSummary, FieldStatus
from docreader.evaluation import CheckReportRecord
from docreader.fields import Result
from docreader.fields import spec as field_spec
from docreader.gold import GoldPath, LoadKind
from docreader.quality import FLAG_NAMES, FLAG_ORDER
from docreader.routing import RouteDecision
from docreader.stages import STAGES, Stage, StageDoc, StageRun, State

if TYPE_CHECKING:

    from docreader import pipeline
    from docreader.answer import Answer
    from docreader.answer_check import CheckedClaim, ShownPassage
    from docreader.blind import BlindReport
    from docreader.blind import PickReport as BlindPickReport
    from docreader.clauseview import ClauseView, Outline, OutlineRecord
    from docreader.decisions import UndoResult
    from docreader.evaluation import (
        CompareReport,
        ExportReport,
        FieldsRecord,
        ResultRow,
        SearchReport,
        ShownCase,
        ShownRecord,
    )
    from docreader.extraction import ExtractedDocument, ExtractRun
    from docreader.fieldview import FieldStatusView, FieldsView, FieldView
    from docreader.gold import FieldCounts, LoadReport, ParsedGold
    from docreader.indexing import IndexedDocument, IndexRun
    from docreader.outcomes import CaseChange, FieldTotals, OutcomeCounts
    from docreader.parsing import ParsedDocument, ParseRun
    from docreader.passageview import PassageView
    from docreader.questions import (
        ClausesReport,
        GenerateReport,
        QuestionsReport,
    )
    from docreader.review import ReviewBuilt
    from docreader.search import Hit, SearchResult
    from docreader.table_answer import TableAnswer


_KIND_LABELS = (
    ("text", "текст"),
    ("scan", "скан"),
    ("scan_with_text", "скан с текстом"),
)
_MIN_NAME_WIDTH = 20
_INTERRUPTED_LINE = (
    "Прервано: уже добавленные документы сохранены, "
    "повторный запуск добавит остальные"
)


def render_intake_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


def render_intake_text(report: dict, report_path: str) -> str:
    lines = [_header(report), ""]

    files = report["files"]
    groups = (
        ("added", "Добавлено", _added_lines),
        ("existing", "Уже есть", _existing_lines),
        ("rejected", "Не добавлено", _rejected_lines),
    )
    for status, title, render_group in groups:
        entries = [entry for entry in files if entry["status"] == status]
        if not entries:
            continue
        lines.append(f"{title}: {len(entries)}")
        lines.extend(render_group(entries))

    lines.append("")
    lines.append(_footer(report, report_path))
    if report.get("interrupted"):
        lines.append(_INTERRUPTED_LINE)
    return "\n".join(lines) + "\n"


def _header(report: dict) -> str:
    started = datetime.fromisoformat(report["started_at"])
    return (
        f"Запуск {report['run_id']}, {started.strftime('%Y-%m-%d %H:%M')}, "
        f"версия {report['code_version']}"
    )


def _footer(report: dict, report_path: str) -> str:
    totals = report["totals"]
    return (
        f"Всего файлов: {totals['files']}, время {_elapsed(report)}. "
        f"Отчёт: {report_path}"
    )


def _elapsed(report: dict) -> str:
    if report.get("finished_at") is None:
        return "—"
    started = datetime.fromisoformat(report["started_at"])
    finished = datetime.fromisoformat(report["finished_at"])
    seconds = (finished - started).total_seconds()
    return f"{seconds:.1f}".replace(".", ",") + " с"


def _name(entry: dict) -> str:
    return PurePath(entry["path"]).name


def _name_width(entries: list[dict]) -> int:
    return max([_MIN_NAME_WIDTH] + [len(_name(entry)) for entry in entries])


def _kind_text(page_kinds: dict) -> str:
    return ", ".join(
        f"{label} {page_kinds[key]}"
        for key, label in _KIND_LABELS
        if page_kinds.get(key, 0)
    )


def _added_lines(entries: list[dict]) -> list[str]:
    width = _name_width(entries)
    lines: list[str] = []
    for entry in entries:
        line = (
            f"  {entry['document_id']}  {_name(entry).ljust(width)} "
            f"{entry['page_count']:>3} стр."
        )
        kinds = _kind_text(entry.get("page_kinds", {}))
        if kinds:
            line += f"  {kinds}"
        lines.append(line)
        for warning in entry.get("warnings", []):
            lines.append(f"          ! {warning['message']}")
    return lines


def _existing_lines(entries: list[dict]) -> list[str]:
    width = _name_width(entries)
    lines: list[str] = []
    for entry in entries:
        lines.append(f"  {_name(entry).ljust(width)} → {entry['document_id']}")
        for warning in entry.get("warnings", []):
            lines.append(f"          ! {warning['message']}")
    return lines


def _rejected_lines(entries: list[dict]) -> list[str]:
    width = _name_width(entries)
    return [f"  {_name(entry).ljust(width)} {entry['reason']}" for entry in entries]


# --- reclassify, page-kinds-check ----------------------------------------------------------

_KIND_NAMES = {
    "text": "готовый текст",
    "scan": "скан",
    "scan_with_text": "скан со встроенным текстом",
}
_KIND_CODES = ("text", "scan", "scan_with_text")


def _percent(share: float) -> str:
    return f"{share * 100:.1f}".replace(".", ",") + "%"


def render_reclassify_text(result: dict) -> str:
    lines = [
        f"Запуск {result['run_id']}: проверено документов {result['documents_checked']}, "
        f"страниц {result['pages_checked']}; изменили вид: {result['pages_changed']} стр."
    ]
    for doc in result["documents"]:
        changes = ", ".join(
            f"стр. {p['page_number']}: {_KIND_NAMES[p['old_kind']]} → {_KIND_NAMES[p['new_kind']]}"
            for p in doc["pages"]
        )
        lines.append(f"  {doc['document_id']}: {changes}")
    return "\n".join(lines) + "\n"


def render_page_kinds_text(result: dict) -> str:
    lines = [
        f"Страниц: {result['total']}, верно: {result['correct']}, "
        f"точность: {_percent(result['accuracy'])}",
        "",
        "Матрица ошибок (строки — разметка, столбцы — система):",
    ]
    width = max(len(code) for code in _KIND_CODES)
    lines.append(" " * width + "  " + "  ".join(code.rjust(width) for code in _KIND_CODES))
    for labelled in _KIND_CODES:
        cells = "  ".join(str(result["matrix"][labelled][s]).rjust(width) for s in _KIND_CODES)
        lines.append(f"{labelled.ljust(width)}  {cells}")
    if result["mismatches"]:
        lines += ["", "Несовпадения:"]
        for m in result["mismatches"]:
            invisible = m["invisible_text_share"]
            lines.append(
                f"  {m['document_id']} стр. {m['page_number']}: разметка {m['labelled']}, "
                f"система {m['stored']}; символов {m['char_count']}, "
                f"доля картинок {m['image_coverage']:.2f}, "
                f"доля невидимого текста {'—' if invisible is None else f'{invisible:.2f}'}"
            )
    return "\n".join(lines) + "\n"


# --- list, show, verify --------------------------------------------------------------

STATE_LABELS = {
    State.PENDING: "ожидает",
    State.DONE: "готово",
    State.NEEDS_REVIEW: "требует просмотра",
    State.FAILED: "ошибка",
}
KIND_LABELS = {
    "text": "готовый текст",
    "scan": "скан",
    "scan_with_text": "скан со встроенным текстом",
}
_STAGE_NAMES = {
    Stage.RECOGNITION: "Распознавание",
    Stage.READING: "Чтение",
    Stage.STRUCTURE: "Структура",
    Stage.EXTRACTION: "Извлечение",
    Stage.CHECKS: "Проверки",
    Stage.INDEXING: "Индексация",
}


def stage_name(stage: str) -> str:
    """The stage's name as `show` prints it."""
    return _STAGE_NAMES[Stage(stage)]


_LIST_HEADER = [
    "ID", "Имя", "Стр.", "Текст", "Скан", "Скан+т",
    "Распозн.", "Чтение", "Структура", "Извлеч.", "Проверки", "Индекс.",
]
_LIST_NUMERIC_COLUMNS = {2, 3, 4, 5}
_LIST_NAME_LIMIT = 40
_PROBLEM_TEXT = {
    "missing": "копия отсутствует",
    "mismatch": "копия изменена (SHA-256 не совпадает)",
    "outside": "путь копии вне папки копий — копия не открыта",
}


def _truncate_name(name: str) -> str:
    if len(name) > _LIST_NAME_LIMIT:
        return name[: _LIST_NAME_LIMIT - 1] + "…"
    return name


def _state_label(stages: dict, stage: str) -> str:
    info = stages.get(stage)
    if info is None:
        return "—"
    return STATE_LABELS.get(info["state"], info["state"])


def render_list_text(docs: list[dict]) -> str:
    if not docs:
        return "Реестр пуст"
    rows = [_LIST_HEADER]
    for doc in docs:
        kinds = doc["page_kinds"]
        row = [
            doc["id"],
            _truncate_name(doc["original_name"]),
            str(doc["page_count"]),
            str(kinds.get("text", 0)),
            str(kinds.get("scan", 0)),
            str(kinds.get("scan_with_text", 0)),
        ]
        row += [_state_label(doc["stages"], stage) for stage in STAGES]
        rows.append(row)
    widths = [max(len(row[col]) for row in rows) for col in range(len(_LIST_HEADER))]
    lines = []
    for row in rows:
        cells = [
            cell.rjust(width) if col in _LIST_NUMERIC_COLUMNS else cell.ljust(width)
            for col, (cell, width) in enumerate(zip(row, widths, strict=True))
        ]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def _minute_text(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")


def _decimal_text(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def recognition_text(rec: dict) -> str:
    if rec["error"]:
        return f"ошибка распознавания: {rec['error']}"
    quality = "—" if rec["quality"] is None else _decimal_text(rec["quality"])
    return (
        f"распознано {rec['engine']} {rec['engine_version']}, {rec['dpi']} dpi, "
        f"{_minute_text(rec['recognized_at'])}, оценка {quality}"
    )


def _share_text(share: float | None) -> str:
    return "—" if share is None else f"{share * 100:.0f}%"


def show_head_lines(doc: dict) -> list[str]:
    """The lines of `show` before the blank line and «Страницы:» (document and stages)."""
    kinds = doc["page_kinds"]
    lines = [
        f"{doc['id']}  {doc['original_name']}",
        f"SHA-256: {doc['sha256']}",
        f"Копия: {doc['copy_path']}",
        f"Источник: {doc['source_path']}",
        f"Размер: {doc['size_bytes']} байт",
        f"Добавлен: {_minute_text(doc['added_at'])}",
        f"Заметка: {doc['note'] or '—'}",
        f"Запуск добавления: {doc['intake_run_id']}",
        "Виды страниц: "
        + ", ".join(f"{label} {kinds.get(kind, 0)}" for kind, label in KIND_LABELS.items()),
        "",
        "Этапы:",
    ]
    for stage in STAGES:
        info = doc["stages"].get(stage)
        if info is None:
            lines.append(f"  {_STAGE_NAMES[stage]}: —")
            continue
        line = f"  {_STAGE_NAMES[stage]}: {STATE_LABELS.get(info['state'], info['state'])}"
        if info["reason"]:
            line += f" — {info['reason']}"
        run = info.get("run")
        if run:
            label = f", метка {run['label']}" if run["label"] else ""
            line += (
                f" (запуск {run['id']}, {_minute_text(run['started_at'])},"
                f" версия {run['code_version']}{label})"
            )
        lines.append(line)
    return lines


def render_show_text(doc: dict) -> str:
    lines = [*show_head_lines(doc), "", "Страницы:"]
    for page in doc["pages"]:
        lines.append(
            f"  {page['page_number']}  {KIND_LABELS[page['kind']]}"
            f"  символов {page['char_count']}"
            f"  изображения {page['image_coverage'] * 100:.0f}%"
            f"  невидимый текст {_share_text(page['invisible_text_share'])}"
            + (f"  {recognition_text(page['recognition'])}" if page.get("recognition") else "")
        )
    return "\n".join(lines)


def render_verify_text(result: dict) -> str:
    problems = result["problems"]
    if not problems:
        return f"Копии в порядке: {result['checked']}"
    lines = [
        f"{p['document_id']}  {p['copy_path']}  — {_PROBLEM_TEXT[p['problem']]}"
        for p in problems
    ]
    lines.append(f"Проверено: {result['checked']}, с ошибками: {len(problems)}")
    return "\n".join(lines)


# --- read, text, text --page ---------------------------------------------------------

_READ_STATE_WORDS = {
    State.DONE: "готово",
    State.NEEDS_REVIEW: "требует просмотра",
    State.FAILED: "ошибка",
}


def _documents_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "документ"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "документа"
    return "документов"


def render_read_text(result: dict) -> str:
    documents = result["documents"]
    count = len(documents)
    lines = [f"Чтение, запуск {result['run_id']}: {count} {_documents_word(count)}"]
    for doc in documents:
        line = (
            f"{doc['id']}  {doc['pages']:>2} стр.  "
            f"{_READ_STATE_WORDS.get(doc['state'], doc['state'])}"
        )
        if doc["reason"]:
            line += f": {doc['reason']}"
        lines.append(line)
    changed = [doc["id"] for doc in documents if doc["text_changed"]]
    if changed:
        lines.append("Текст изменился, следующие этапы сброшены: " + ", ".join(changed))
    totals = result["totals"]
    lines.append(
        f"Итого: готово {totals[State.DONE]}, требует просмотра {totals[State.NEEDS_REVIEW]}, "
        f"ошибка {totals[State.FAILED]}"
    )
    return "\n".join(lines)


def _flag_lines(flags: list[dict]) -> list[str]:
    return [
        f"! {FLAG_NAMES.get(flag['code'], flag['code'])}: {flag['reason']}"
        for flag in flags
    ]


def render_document_text(view: dict) -> str:
    lines: list[str] = []
    for page in view["pages"]:
        lines.append(f"── стр. {page['page']} ──")
        lines.extend(_flag_lines(page["flags"]))
        text = page["text"]
        lines.append(text if text.strip() else "(нет текста)")
    return "\n".join(lines)


_ROLE_WORDS = {
    "body": "текст",
    "header": "колонтитул",
    "footer": "нижний колонтитул",
    "page_number": "номер стр.",
    "rotated": "повёрнут",
}


def _line_marker(line: dict) -> str:
    """Column or table-cell mark; table indices are 0-based in storage, shown 1-based."""
    table = line["table"]
    if table is not None:
        return f"табл. {table['t'] + 1} стр. {table['row'] + 1} яч. {table['cell'] + 1}"
    if line["column"] is not None:
        return f"кол. {line['column']}"
    return ""


def _page_line_rows(page_lines: list[dict]) -> list[str]:
    """One aligned row per line: index, role word, optional marker, confidence, text."""
    roles = [_ROLE_WORDS.get(line["role"], line["role"]) for line in page_lines]
    markers = [_line_marker(line) for line in page_lines]
    role_width = max((len(role) for role in roles), default=0)
    marker_width = max((len(marker) for marker in markers), default=0)
    rows: list[str] = []
    for line, role, marker in zip(page_lines, roles, markers, strict=True):
        cells = [f"{line['i']:>3}", role.ljust(role_width)]
        if marker_width:
            cells.append(marker.ljust(marker_width))
        if "confidence" in line:
            cells.append(_decimal_text(line["confidence"]))
        cells.append(line["text"])
        rows.append("  ".join(cells).rstrip())
    return rows


def _source_line(page: dict) -> str:
    if page.get("source") != "recognized":
        return "Источник: текстовый слой PDF"
    quality = page.get("quality")
    score = "—" if quality is None else _decimal_text(quality)
    return (
        f"Источник: распознано ({page.get('engine')} {page.get('engine_version')}, "
        f"оценка {score})"
    )


def render_page_text(view: dict) -> str:
    blocks: list[str] = []
    for page in view["pages"]:
        lines = [f"{view['id']}, стр. {page['page']}"]
        lines.extend(_flag_lines(page["flags"]) or ["Флаги: нет"])
        if "source" in page and page["lines"]:  # a page without lines has no source to name
            lines.append(_source_line(page))
        if page["has_table"]:
            lines.append("Таблица: есть")
        if not page["lines"]:
            lines.append("(строк нет)")
        lines.extend(_page_line_rows(page["lines"]))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_find_text(view: dict) -> str:
    """Matches of `text --find`; each match carries a `context` string."""
    if not view["matches"]:
        return "Не найдено"
    return "\n".join(
        f"стр. {m['page']}, строка {m['line']}, {m['role']}: …{m['context']}…"
        for m in view["matches"]
    )


# --- reading report ------------------------------------------------------------------

_REPORT_HEADER = [
    "ID", "Имя", "Стр.", "Прочит.", "Скан", "Распозн.", "Нечит.", "Не рус.",
    "Пустые", "Порядок", "Низк. кач.", "Без текста", "Таблицы", "Состояние",
]
_REPORT_TOTAL_LABEL = "Итого"
NO_READ_DOCUMENTS = "Нет прочитанных документов — выполните docreader read"


def _report_rows(report: dict) -> list[list[str]]:
    """Header, one row per document and the totals row, all as strings."""
    rows = [list(_REPORT_HEADER)]
    for doc in report["documents"]:
        rows.append(
            [
                doc["id"],
                doc["name"],
                str(doc["pages"]),
                str(doc["read"]),
                *(str(doc["flags"][code]) for code in FLAG_ORDER),
                str(doc["tables"]),
                _READ_STATE_WORDS.get(doc["state"], doc["state"]),
            ]
        )
    totals = report["totals"]
    rows.append(
        [
            _REPORT_TOTAL_LABEL,
            "",
            str(totals["pages"]),
            str(totals["read"]),
            *(str(totals["flags"][code]) for code in FLAG_ORDER),
            str(totals["tables"]),
            "",
        ]
    )
    return rows


def render_read_report_text(report: dict) -> str:
    rows = _report_rows(report)
    widths = [max(len(row[col]) for row in rows) for col in range(len(_REPORT_HEADER))]
    lines = []
    for row in rows:
        cells = [
            cell.ljust(width) if col in (0, 1, 11) else cell.rjust(width)
            for col, (cell, width) in enumerate(zip(row, widths, strict=True))
        ]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def render_read_report_csv(report: dict) -> str:
    """CSV text (`;` separated, CRLF); the writer adds the BOM through `utf-8-sig`."""
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";").writerows(_report_rows(report))
    return buffer.getvalue()


# --- recognize (contracts/cli.md) ------------------------------------------------------

_RECOGNIZE_FLAG_LABELS = (
    ("low_recognition_quality", "низкое качество"),
    ("scan_no_text", "без текста"),
    ("empty", "пустых"),
)


def _scans_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "скан"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "скана"
    return "сканов"


def _decimal(value: float) -> str:
    """One decimal place with a decimal comma: 3.8 → «3,8»."""
    return f"{value:.1f}".replace(".", ",")


def render_recognize_progress(
    doc_id: str, page: int, done: int, total: int, seconds: float
) -> str:
    """One stderr line per recognised page: `D-0003 стр. 87 (1/52)  3,8 с`.

    `page` is the page number; `done` of `total` counts the pages of this run only.
    """
    return f"{doc_id} стр. {page} ({done}/{total})  {_decimal(seconds)} с"


def _recognize_head(doc: dict) -> str:
    """Document id, scan count and, when there are scans, the statistics."""
    head = f"{doc['id']}  {doc['scan_pages']:>2} {_scans_word(doc['scan_pages'])}"
    if not doc["scan_pages"]:
        return head
    flags = doc["flags"]
    parts = [
        f"распознано {doc['recognized']}",
        f"ошибок {doc['errors']}",
        *(f"{label} {len(flags.get(code, []))}" for code, label in _RECOGNIZE_FLAG_LABELS),
        f"{round(doc['seconds'])} с",
    ]
    return "  ".join([head, *parts])


def render_recognize_text(data: dict) -> str:
    documents = data["documents"]
    count = len(documents)
    run = f"запуск {data['run_id']}"
    if data["engine"] is None:
        header = f"Распознавание, {run}"
    else:
        engine = f"{data['engine']} {data['engine_version']}, {data['dpi']} dpi"
        header = f"Распознавание, {run} ({engine})"
    lines = [f"{header}: {count} {_documents_word(count)}"]

    heads = [_recognize_head(doc) for doc in documents]
    # rows without scans are padded so that their state lines up with the others
    width = max(
        (len(head) for doc, head in zip(documents, heads, strict=True) if doc["scan_pages"]),
        default=0,
    )
    for doc, head in zip(documents, heads, strict=True):
        state = STATE_LABELS.get(doc["state"], doc["state"])
        if doc["reason"]:
            state += f": {doc['reason']}"
        padded = head if doc["scan_pages"] else head.ljust(width)
        lines.append(f"{padded}  {state}")

    reset = [doc["id"] for doc in documents if doc["reading_reset"]]
    if reset:
        lines.append(
            "Чтение сброшено (распознанный текст изменён): "
            f"{', '.join(reset)} — выполните docreader read"
        )

    totals = data["totals"]
    total_line = (
        f"Итого: страниц {totals['pages']}, распознано {totals['recognized']}, "
        f"ошибок {totals['errors']}, "
        f"низкое качество {totals['flags'].get('low_recognition_quality', 0)}"
    )
    # F-038: named only when the detector failed, so the usual line stays as it was
    if totals.get("orientation_failed"):
        total_line += f", сбой определения поворота {totals['orientation_failed']}"
    if totals["pages"]:
        average = totals["seconds"] / totals["pages"]
        total_line += (
            f"; {round(totals['seconds'])} с, в среднем {_decimal(average)} с/стр."
        )
    lines.append(total_line)
    return "\n".join(lines)


# --- recognize-eval (contracts/cli.md) -----------------------------------------------

_EVAL_VALUE_LABELS = (
    ("inn", "ИНН"),
    ("kpp", "КПП"),
    ("ogrn", "ОГРН"),
    ("amount", "суммы"),
    ("date", "даты"),
    ("clause", "пункты"),
)


def _pages_word(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "страница"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return "страницы"
    return "страниц"


def render_recognize_eval_text(data: dict, report_path: str, *, with_diff: bool = False) -> str:
    """Numbers of `recognize-eval`; the contract text appears only with `with_diff`."""
    totals = data["totals"]
    lines = []
    head = (
        f"Замер распознавания: {totals['pages']} {_pages_word(totals['pages'])} "
        f"из {totals['documents']} {_documents_word(totals['documents'])}"
    )
    if data["engine"] is not None:
        head += f"; {data['engine']} {data['engine_version']}, {data['dpi']} dpi"
    lines.append(head)

    if totals["char_accuracy"] is None:
        lines.append("Верных знаков: нет распознанных страниц")
    else:
        per_page = sorted(p["char_accuracy"] for p in data["pages"])
        middle = len(per_page) // 2
        median = per_page[middle] if len(per_page) % 2 else (
            (per_page[middle - 1] + per_page[middle]) / 2
        )
        lines.append(
            f"Верных знаков: {_percent(totals['char_accuracy'])} "
            f"(по страницам: мин. {_percent(per_page[0])}, медиана {_percent(median)})"
        )

    if totals["values_share"] is None:
        lines.append("Реквизиты и числа без ошибок: в проверенных текстах значений нет")
    else:
        parts = [
            f"{label} {totals['values'][kind][0]}/{totals['values'][kind][1]}"
            for kind, label in _EVAL_VALUE_LABELS
            if kind in totals["values"]
        ]
        lines.append(
            f"Реквизиты и числа без ошибок: {_percent(totals['values_share'])} "
            f"({', '.join(parts)})"
        )

    control = data["control"]
    if control["share"] is None:
        lines.append("Контрольные строки: нет (нет файла control.csv или он пуст)")
    else:
        lines.append(
            f"Контрольные строки: {_percent(control['share'])} "
            f"({control['found']} из {control['total']})"
        )
    lines.append(
        f"Пропущено строк: {totals['missing_lines']}; повторено строк: {totals['repeated_lines']}"
    )
    flags = data.get("flags")
    if flags is None:
        lines.append("Флаг «низкое качество»: нет (нет файла flags.csv или он пуст)")
    else:
        lines.append(
            f"Флаг «низкое качество»: верен в {_percent(flags['accuracy'])} "
            f"(ложных {flags['false_positive']}, "
            f"пропущено {flags['false_negative']} из {flags['checked']})"
        )
    not_recognized = data["not_recognized"]
    if not_recognized:
        listed = ", ".join(f"{item['id']} стр. {item['page']}" for item in not_recognized)
        lines.append(f"Не распознаны: {listed}")
    else:
        lines.append("Не распознаны: нет")
    lines.append(f"Результат сохранён: {report_path}")

    if with_diff:
        lines.append("")
        lines.append("Расхождения (страница; ожидалось; распознано):")
        for item in data["diffs"]:
            got = item["recognised"] if item["recognised"] is not None else "(строки нет)"
            lines.append(f"{item['id']} стр. {item['page']}; {item['expected']}; {got}")
    return "\n".join(lines)


# --- recognize-report (contracts/cli.md, US7, FR-018) ----------------------------------

_RECOGNITION_HEADER = [
    "ID", "Имя", "Сканы", "Распозн.", "Ошибки", "Низк. кач.", "Без текста", "Пустые",
    "Ср. оценка", "Время, с", "Состояние",
]
_RECOGNITION_LEFT_COLUMNS = (0, 1, 10)
_RECOGNITION_TOTAL_LABEL = "Итого"
NO_SCAN_DOCUMENTS = "Нет документов со страницами-сканами"
NO_REVIEW_PAGES = "Нет страниц на просмотр"
_REVIEW_HEADER = ["ID", "Стр.", "Проблема", "Причина", "Оценка"]
_RECOGNITION_ERROR_CODE = "recognition_error"
_RECOGNITION_ERROR_NAME = "ошибка распознавания"


def _quality_cell(value: float | None) -> str:
    return "—" if value is None else _decimal_text(value)


def _aligned(rows: list[list[str]], left_columns: tuple[int, ...]) -> str:
    """Columns padded to the widest cell; numbers right-aligned, text left-aligned."""
    widths = [max(len(row[col]) for row in rows) for col in range(len(rows[0]))]
    lines = []
    for row in rows:
        cells = [
            cell.ljust(width) if col in left_columns else cell.rjust(width)
            for col, (cell, width) in enumerate(zip(row, widths, strict=True))
        ]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def _csv_text(rows: list[list[str]]) -> str:
    """CSV text (`;` separated); the writer adds the BOM through `utf-8-sig`."""
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";").writerows(rows)
    return buffer.getvalue()


def _recognition_stats(label: str, name: str, data: dict, state: str) -> list[str]:
    flags = data["flags"]
    return [
        label,
        name,
        str(data["scan_pages"]),
        str(data["recognized"]),
        str(data["errors"]),
        str(flags["low_recognition_quality"]),
        str(flags["scan_no_text"]),
        str(flags["empty"]),
        _quality_cell(data["mean_quality"]),
        str(round(data["seconds"])),
        state,
    ]


def _recognition_rows(report: dict) -> list[list[str]]:
    """Header, one row per document and the totals row, all as strings."""
    rows = [list(_RECOGNITION_HEADER)]
    for doc in report["documents"]:
        state = STATE_LABELS.get(doc["state"], doc["state"])
        rows.append(_recognition_stats(doc["id"], doc["name"], doc, state))
    rows.append(_recognition_stats(_RECOGNITION_TOTAL_LABEL, "", report["totals"], ""))
    return rows


def render_recognition_table(report: dict) -> str:
    """Text table of `recognize-report` (the report dict is `RecognitionReport.to_json()`)."""
    return _aligned(_recognition_rows(report), _RECOGNITION_LEFT_COLUMNS)


def render_recognition_csv(report: dict) -> str:
    return _csv_text(_recognition_rows(report))


def _problem_name(code: str) -> str:
    if code == _RECOGNITION_ERROR_CODE:
        return _RECOGNITION_ERROR_NAME
    return FLAG_NAMES[code]


def render_review_text(pages: list[dict]) -> str:
    """One line per page to review: `D-0005  стр. 17  <problem>  <reason>`."""
    return "\n".join(
        f"{p['id']}  стр. {p['page']}  {_problem_name(p['code'])}  {p['reason']}"
        for p in pages
    )


def render_review_csv(pages: list[dict]) -> str:
    rows = [list(_REVIEW_HEADER)]
    rows += [
        [
            p["id"],
            str(p["page"]),
            _problem_name(p["code"]),
            p["reason"],
            _quality_cell(p["quality"]),
        ]
        for p in pages
    ]
    return _csv_text(rows)


_PARSE_STATE_WORDS = {
    "done": "готово",
    "needs_review": "требует просмотра",
    "failed": "ошибка",
}
_PARSE_STATE_WIDTH = 17
_PARSE_FAILED_WORD = "ошибка"


def _page_text(page: int | None) -> str:
    return "—" if page is None else str(page)


def _parse_document_line(doc: ParsedDocument) -> str:
    if doc.state == "failed":
        line = f"{doc.document_id}  {_PARSE_FAILED_WORD:<{_PARSE_STATE_WIDTH}}  "
        return line + doc.reason if doc.reason else line.rstrip()
    word = _PARSE_STATE_WORDS.get(doc.state, doc.state)
    line = (
        f"{doc.document_id}  {word:<{_PARSE_STATE_WIDTH}}  "
        f"разделов {doc.sections}, пунктов {doc.clauses}, "
        f"стр. {_page_text(doc.first_page)}–{_page_text(doc.last_page)}"
    )
    return _with_reason(line, doc.reason)


def _empty_run(result: StageRun[StageDoc]) -> bool:
    """Nothing was done and nothing was skipped or stopped: the output says «nothing to do»."""
    return not result.documents and not result.skipped and result.stopped is None


def _with_reason(line: str, reason: str | None) -> str:
    return line if reason is None else f"{line} — {reason}"


def _run_text(
    result: StageRun[StageDoc], document_line: Callable[[StageDoc], str], total: str, details: str
) -> str:
    """The text every stage output shares: documents, skipped ones, the stopped one, the total.

    `details` is added to the total in brackets once the run has a number.
    """
    lines = [document_line(doc) for doc in result.documents]
    lines += [f"{item.document_id}  пропущен           {item.reason}" for item in result.skipped]
    if result.stopped is not None:
        lines.append(f"Остановлено на {result.stopped.document_id}: {result.stopped.reason}")
    lines.append(f"{total} ({details})" if result.run_id is not None else total)
    return "\n".join(lines)


def render_parse_text(result: ParseRun) -> str:
    """Text of `docreader parse` (contracts/cli.md); no text of the contracts."""
    totals = result.totals
    total = (
        f"Итого: разобрано {totals['parsed']}, требует просмотра {totals['needs_review']}, "
        f"ошибок {totals['failed']}, пропущено {totals['skipped']}"
    )
    return _run_text(result, _parse_document_line, total, f"запуск {result.run_id}")


NOTHING_TO_EXTRACT = (
    "Нечего извлекать: поля всех договоров заполнены (заново: docreader extract --all)"
)
_EXTRACT_STATE_WORDS = {
    "done": "готово",
    "needs_review": "требует просмотра",
    "failed": "ошибка",
}
_EXTRACT_STATE_WIDTH = 17
_EXTRACT_FAILED_WORD = "ошибка"


def _field_labels(names: list[str]) -> str:
    return ", ".join(field_spec(name).label for name in names)


def _extract_document_line(doc: ExtractedDocument) -> str:
    if doc.state == "failed":
        line = f"{doc.document_id}  {_EXTRACT_FAILED_WORD:<{_EXTRACT_STATE_WIDTH}}  "
        return line + doc.reason if doc.reason else line.rstrip()
    word = _EXTRACT_STATE_WORDS.get(doc.state, doc.state)
    not_found = f" ({_field_labels(doc.not_found_fields)})" if doc.not_found_fields else ""
    rejected = f" ({_field_labels(doc.rejected_fields)})" if doc.rejected_fields else ""
    line = (
        f"{doc.document_id}  {word:<{_EXTRACT_STATE_WIDTH}}  "
        f"найдено {doc.found}, не найдено {doc.not_found}{not_found}, "
        f"отклонено {doc.rejected}{rejected}"
    )
    return _with_reason(line, doc.reason)


def render_extract_text(result: ExtractRun) -> str:
    """Text of `docreader extract` (contracts/cli.md «docreader extract»).

    Field values and quotes are never printed: the result carries none of them.
    """
    if _empty_run(result):
        return NOTHING_TO_EXTRACT
    totals = result.totals
    total = (
        f"Итого: извлечено {totals['extracted']}, требует просмотра {totals['needs_review']}, "
        f"ошибок {totals['failed']}, пропущено {totals['skipped']}; "
        f"полей найдено {totals['fields_found']}, не найдено {totals['fields_not_found']}, "
        f"отклонено {totals['fields_rejected']}"
    )
    details = (
        f"запуск {result.run_id}, модель {result.model}, "
        f"подсказка {result.prompt_version}"
    )
    return _run_text(result, _extract_document_line, total, details)

_OUTLINE_STATE_WORDS: dict[str, str] = {
    State.DONE: "готово",
    State.NEEDS_REVIEW: "требует просмотра",
    State.FAILED: "ошибка",
    State.PENDING: "ожидает",
}
_RECOGNIZED_MARK = " [распознано]"
_LOW_QUALITY_MARK = " [низкое качество распознавания]"
_UNREAD_LABEL = "—"


def pages_text(first: int, last: int) -> str:
    return f"стр. {first}" if first == last else f"стр. {first}–{last}"


def _outline_number_cell(record: OutlineRecord) -> str:
    """The printed number indented by depth; a section also shows its title after the number."""
    number = record.number_printed or ""
    if record.kind == "section" and record.title:
        number = f"{number} {record.title}" if number else record.title
    return " " * (2 * max(record.depth - 1, 0)) + number


def _head_without_number(record: OutlineRecord) -> str:
    """The head after the number, which the number column already shows (contracts/cli.md)."""
    number = record.number_printed
    if number and record.head.startswith(number):
        return record.head[len(number) :].lstrip()
    return record.head


def render_outline_text(outline: Outline) -> str:
    """Text of `docreader outline` (contracts/cli.md «docreader outline»)."""
    state_word = _OUTLINE_STATE_WORDS.get(outline.state, outline.state)
    header = (
        f"{outline.document_id} — разбор от {outline.parsed_at} "
        f"(запуск {outline.run_id}), {state_word}"
    )
    if outline.reason is not None:
        header += f" — {outline.reason}"
    records = outline.records
    id_width = max((len(r.id) for r in records), default=0) + 2
    cells = [_outline_number_cell(r) for r in records]
    cell_width = max((len(c) for c in cells), default=0) + 2
    pages = [pages_text(r.first_page, r.last_page) for r in records]
    page_width = max((len(p) for p in pages), default=0) + 2

    # an unread page goes after the last record that ends before it
    unread_after: dict[int, list[int]] = {}
    for page in sorted(outline.unread_pages):
        anchor = max((i for i, r in enumerate(records) if r.last_page < page), default=-1)
        unread_after.setdefault(anchor, []).append(page)

    def unread_lines(anchor: int) -> list[str]:
        return [
            _UNREAD_LABEL.ljust(id_width) + f"страница {page} не прочитана"
            for page in unread_after.get(anchor, [])
        ]

    lines = [header, *unread_lines(-1)]
    for i, record in enumerate(records):
        text = "" if record.kind == "section" else _head_without_number(record)
        line = (
            record.id.ljust(id_width) + cells[i].ljust(cell_width) + pages[i].ljust(page_width)
            + text
        ).rstrip()
        if record.recognized:
            line += _RECOGNIZED_MARK
        if record.low_quality:
            line += _LOW_QUALITY_MARK
        lines.append(line)
        lines.extend(unread_lines(i))
    return "\n".join(lines)


def render_clause_text(view: ClauseView) -> str:
    """Text of `docreader clause` (contracts/cli.md «docreader clause»)."""
    header = view.id
    if view.section_title:
        header += f" — {view.section_title}"
    header += f", {pages_text(view.first_page, view.last_page)}"
    if view.recognized:
        header += _RECOGNIZED_MARK
    if not view.records:
        return header
    # each part is stored with its number and a final newline; parts follow one another
    parts = [part.text.rstrip("\n") for part in view.records]
    return "\n".join([header, "", *parts])


_FIELDS_STATE_WORDS: dict[str, str] = {
    State.DONE: "готово",
    State.NEEDS_REVIEW: "требует просмотра",
    State.FAILED: "ошибка",
    State.PENDING: "ожидает",
}
_FIELDS_RESULT_WORDS: dict[str, str] = {
    Result.FOUND: "найдено",
    Result.NOT_FOUND: "не найдено",
    Result.REJECTED: "отклонено",
    Result.FAILED: "ошибка",
}
_FIELDS_LABEL_WIDTH = 20
_FIELDS_RESULT_WIDTH = 12
_FIELDS_INDENT = " " * (_FIELDS_LABEL_WIDTH + _FIELDS_RESULT_WIDTH)
_FIELDS_LOW_QUALITY_MARK = " [низкое качество распознавания]"


def _one_line(text: str) -> str:
    """A quote on one line: every line break becomes a space."""
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


_STATUS_WORDS = {
    "accepted": "принято",
    "needs_review": "требует просмотра",
    "rejected": "отклонено",
    "not_found": "не найдено",
}
_DECISION_WORDS = {
    "confirm": "подтверждено",
    "absent": "в договоре нет",
}
NO_STATUSES_NOTE = "Статусы: проверки не выполнены или устарели — docreader check {id}"


def status_word(status: str) -> str:
    """The Russian word of a field status of feature 06 (shared with the screen, 12d)."""
    return _STATUS_WORDS.get(status, status)


def one_line(text: str) -> str:
    """A quote on one line (shared with the screen, 12d)."""
    return _one_line(text)


def field_status_line(status: FieldStatusView) -> str:
    """`статус: …` line of a field (feature 12d); reasons joined with «; »."""
    line = f"статус: {status_word(status.status)}"
    if status.reasons:
        line += " — " + "; ".join(status.reasons)
    return line


def field_decision_line(status: FieldStatusView) -> str | None:
    """`решение аналитика: …` line, or None when the field has no decision (feature 12d)."""
    if status.decision is None:
        return None
    if status.decision == "correct":
        word = f"исправлено на «{status.decision_value or ''}»"
    else:
        word = _DECISION_WORDS.get(status.decision, status.decision)
    line = f"решение аналитика: {word}"
    if not status.decision_holds:
        line += " — принято на прежнем значении системы и не действует"
    return line


def _field_block(view: FieldsView, field: FieldView) -> list[str]:
    """Lines of one field in `fields` output (contracts/cli.md «docreader fields»)."""
    word = _FIELDS_RESULT_WORDS.get(field.result, field.result)
    head = f"{field.label:<{_FIELDS_LABEL_WIDTH}}{word:<{_FIELDS_RESULT_WIDTH}}"
    if field.result == Result.NOT_FOUND:
        return [f"{field.label:<{_FIELDS_LABEL_WIDTH}}{word}"]
    if field.result == Result.FOUND:
        line = (
            f"{head}{field.value_normalized or ''}"
            f"  (как в тексте: «{field.value_text or ''}»)"
        )
        if field.low_quality:
            line += _FIELDS_LOW_QUALITY_MARK
        if field.clause_id:
            where = field.clause_id
            if field.page is not None:
                where += f", стр. {field.page}"
        else:
            where = f"пункт не найден в разборе — выполните docreader extract {view.document_id}"
        return [
            line,
            _FIELDS_INDENT + where,
            _FIELDS_INDENT + f"«{_one_line(field.quote or '')}»",
        ]
    if field.result == Result.REJECTED:
        lines = [f"{head}{field.reason or ''}"]
        proposed = f"модель: «{field.proposed_value or ''}»"
        if field.proposed_clause:
            proposed += f", пункт {field.proposed_clause}"
        lines.append(_FIELDS_INDENT + proposed)
        if field.proposed_quote:
            lines.append(
                _FIELDS_INDENT + f"цитата модели: «{_one_line(field.proposed_quote)}»"
            )
        return lines
    return [f"{head}{field.reason or ''}"]


def fields_header(view: FieldsView) -> str:
    """The first line of `docreader fields`: the extraction run, model, prompt and state."""
    state_word = _FIELDS_STATE_WORDS.get(view.state, view.state)
    started = view.run_started_at.strftime("%Y-%m-%d")
    return (
        f"{view.document_id} — извлечение от {started} "
        f"(запуск {view.run_id}, модель {view.model or '—'}, "
        f"подсказка {view.prompt_version or '—'}), {state_word}"
    )


_OMITTED: dict[str, FieldStatusView] = {}  # sentinel: the caller shows no status part at all


def render_fields_text(
    view: FieldsView, statuses: dict[str, FieldStatusView] | None = _OMITTED
) -> str:
    """Text of `docreader fields` (contracts/cli.md «docreader fields»)."""
    lines = [fields_header(view)]
    if view.reason is not None:
        lines.append(f"  {view.reason}")
    if not view.fields:
        return "\n".join(lines)
    if statuses is None:  # checks not run or stale; the sentinel shows nothing
        lines.append(NO_STATUSES_NOTE.format(id=view.document_id))
    lines.append("")
    for field in view.fields:
        lines.extend(_field_block(view, field))
        status = statuses.get(field.field) if statuses is not None else None
        if status is not None:
            lines.append(_FIELDS_INDENT + field_status_line(status))
            decision = field_decision_line(status)
            if decision is not None:
                lines.append(_FIELDS_INDENT + decision)
    return "\n".join(lines)


NOTHING_TO_INDEX = (
    "Нечего индексировать: индексы всех договоров построены (заново: docreader index --all)"
)
COUNTING_WARNING = (
    "Предупреждение: вопрос похож на подсчёт договоров — ответ по тексту не считает договоры "
    "по всему набору; по таблице: docreader ask --auto или docreader ask-table"
)


def _index_document_line(doc: IndexedDocument) -> str:
    word = _EXTRACT_STATE_WORDS.get(doc.state, doc.state)
    prefix = f"{doc.document_id}  {word:<{_EXTRACT_STATE_WIDTH}}  "
    if doc.state == "failed":
        return prefix + doc.reason if doc.reason else prefix.rstrip()
    line = (
        f"{prefix}отрывков {doc.passages}, по словам {doc.word_entries}, "
        f"по смыслу {doc.vectors}"
    )
    return _with_reason(line, doc.reason)


def render_index_text(result: IndexRun) -> str:
    """Text of `docreader index` (contracts/cli.md «docreader index»); no labels, no text."""
    if _empty_run(result):
        return NOTHING_TO_INDEX
    totals = result.totals
    total = (
        f"Итого: готово {totals['indexed']}, требует просмотра {totals['needs_review']}, "
        f"ошибок {totals['failed']}, пропущено {totals['skipped']}; "
        f"отрывков {totals['passages']}"
    )
    details = f"запуск {result.run_id}, модель {result.model}, размерность {result.dims}"
    return _run_text(result, _index_document_line, total, details)


_PART_NAMES = {"preamble": "преамбула", "main": "основной текст", "tail": "реквизиты"}


def render_passage_text(view: PassageView) -> str:
    """Text of `docreader passage` (contracts/cli.md «docreader passage»)."""
    if view.first_page == view.last_page:
        pages = f"стр. {view.first_page}"
    else:
        pages = f"стр. {view.first_page}–{view.last_page}"
    part = _PART_NAMES.get(view.part, view.part)
    lines = [
        f"{view.clause_id} — {pages}, {part} "
        f"(индексация: запуск {view.run_id}, {view.run_date})",
        f"Метка: {view.label}",
        "В индексе по словам: да" if view.word_index else "В индексе по словам: нет",
    ]
    for vec in view.vectors:
        line = f"В индексе по смыслу: {vec.model}, размерность {vec.dims}"
        if vec.truncated:
            line += f" (вход обрезан до {vec.input_chars} знаков)"
        lines.append(line)
    lines += ["Текст:", view.text]
    return "\n".join(lines)


_SEARCH_TEXT_INDENT = "   "
_SEARCH_NOTHING_FOUND = "Ничего не найдено"


def _search_header(result: SearchResult) -> str:
    where = f" в {result.document_id}" if result.document_id else " по всем договорам"
    reranker = f"реранкер {result.reranker_model}" if result.reranked else "без реранкера"
    seconds = f"{result.seconds:.1f}".replace(".", ",")
    return (
        f"Запрос{where}, {reranker} — результатов {len(result.hits)} "
        f"(кандидатов по словам {result.word_candidates}, по смыслу {result.vector_candidates}), "
        f"{seconds} с"
    )


def _search_hit_lines(hit: Hit) -> list[str]:
    head = f"{hit.place}. {hit.clause_id}"
    if hit.first_page is not None:
        if hit.first_page == hit.last_page or hit.last_page is None:
            head += f"  стр. {hit.first_page}"
        else:
            head += f"  стр. {hit.first_page}–{hit.last_page}"
    lines = [head]
    if hit.rerank_score is not None:
        lines.append(f"  оценка {hit.rerank_score:.3f}")
    word = "—" if hit.word_place is None else str(hit.word_place)
    vector = "—" if hit.vector_place is None else str(hit.vector_place)
    lines.append(f"  (слова {word}, смысл {vector}, слияние {hit.fused_place})")
    lines.append(f"{_SEARCH_TEXT_INDENT}{hit.label}")
    lines += [f"{_SEARCH_TEXT_INDENT}{line}" for line in hit.text.splitlines()]
    return lines


def render_search_text(result: SearchResult) -> str:
    """Text of `docreader search` (contracts/cli.md «docreader search»)."""
    lines = [_search_header(result)]
    lines += [f"! {warning}" for warning in result.warnings]
    if not result.hits:
        lines.append(_SEARCH_NOTHING_FOUND)
        return "\n".join(lines) + "\n"
    lines.append("")
    blocks = [_search_hit_lines(hit) for hit in result.hits]
    for position, block in enumerate(blocks):
        if position:
            lines.append("")
        lines += block
    return "\n".join(lines) + "\n"


_ANSWER_INDENT = "   "
_ANSWER_NO_PASSAGES = "Просмотрено: отрывков не найдено"


def render_answer_json(answer: Answer) -> str:
    """Text of `docreader ask --json` (contracts/cli.md «--json»)."""
    return json.dumps(answer.to_json(), ensure_ascii=False, indent=2)


def answer_head(answer: Answer) -> str:
    scope = f"Вопрос в {answer.document_id}" if answer.document_id else "Вопрос по всем договорам"
    total = len(answer.claims)
    confirmed = sum(1 for claim in answer.claims if claim.confirmed)
    if answer.outcome == AnswerOutcome.ANSWERED:
        verdict = f"ответ: подтверждено {confirmed} из {total} утверждений"
    elif answer.outcome == AnswerOutcome.UNCONFIRMED:
        verdict = f"подтверждённого ответа нет: ни одна из {total} цитат не найдена"
    elif answer.outcome == AnswerOutcome.NOT_FOUND:
        verdict = "в документах ответ не найден"
    else:
        verdict = "ошибка ответа модели"
        if answer.failure:
            verdict += f": {answer.failure}"
    seconds = f"{answer.seconds:.1f}".replace(".", ",")
    return f"{scope} — {verdict}, {seconds} с"


def page_list_text(pages: Sequence[int]) -> str:
    """«1» for one page, «1–2» for consecutive pages, «1, 3» otherwise."""
    consecutive = all(later - earlier == 1 for earlier, later in itertools.pairwise(pages))
    if len(pages) > 1 and consecutive:
        return f"{pages[0]}–{pages[-1]}"
    return ", ".join(str(page) for page in pages)


def place_text(place: int | None) -> str:
    return "—" if place is None else str(place)


def claim_place(claim: CheckedClaim) -> str:
    """«D-0001/2.2, стр. 2»: where the quote of a confirmed claim was found."""
    return f"{claim.clause_id or ''}, стр. {page_list_text(claim.pages)}"


def claim_reference(claim: CheckedClaim) -> str:
    """The reference line of a confirmed claim, with the note when the clause was corrected."""
    reference = claim_place(claim)
    if claim.status == ClaimStatus.CONFIRMED_ELSEWHERE:
        reference += f" (ссылка исправлена: модель указала {claim.named_clause})"
    return reference


def _confirmed_lines(claims: Sequence[CheckedClaim]) -> list[str]:
    lines: list[str] = []
    for number, claim in enumerate(claims, start=1):
        lines.append(f"{number}. {claim.text}")
        lines.append(f'{_ANSWER_INDENT}«{claim.quote_text or ""}»')
        lines.append(_ANSWER_INDENT + claim_reference(claim))
    return lines


def _unconfirmed_lines(claims: Sequence[CheckedClaim]) -> list[str]:
    lines = ["Не подтверждено (цитата не найдена):"]
    for claim in claims:
        suffix = " (нет цитаты)" if claim.status == ClaimStatus.NO_QUOTE else ""
        lines.append(f"- {claim.text}{suffix}")
    return lines


def passage_tail(passage: ShownPassage) -> str:
    """The closing note of a shown passage: its places in both searches, or the rule."""
    if passage.added_by_rule:
        return "(добавлена правилом)"
    return f"(слова {place_text(passage.word_place)}, смысл {place_text(passage.vector_place)})"


def retry_line(answer: Answer) -> str | None:
    """The «Повтор запроса» line, or None when the model was not asked again."""
    if not answer.retried:
        return None
    return (
        f"Повтор запроса: цитат не найдено {answer.not_found_first}, "
        f"после повтора {answer.not_found_final}"
    )


def provenance_line(answer: Answer) -> str:
    """The «Получено» line: code, models, prompt and search settings of the answer."""
    provenance = answer.provenance
    reranker = provenance.reranker_model or "выключен"
    return (
        f"Получено: код {provenance.code_version}; "
        f"модель {provenance.llm_model}, подсказка {provenance.prompt_version}; "
        f"поиск {provenance.embedding_model}, реранкер {reranker}; "
        f"отрывков {provenance.passages}, кандидатов {provenance.candidates}, "
        f"rrf_k {provenance.rrf_k}, реранкер читает {provenance.rerank_candidates}"
    )


def _shown_lines(shown: Sequence[ShownPassage]) -> list[str]:
    if not shown:
        return [_ANSWER_NO_PASSAGES]
    lines = [f"Просмотрено ({len(shown)}):"]
    for number, passage in enumerate(shown, start=1):
        marker = "—" if passage.added_by_rule else f"{number}."
        pages = pages_text(passage.first_page, passage.last_page)
        lines.append(
            f"  {marker:<2} {passage.clause_id}  {pages}  {passage.label}  "
            f"{passage_tail(passage)}"
        )
    return lines


def render_answer_text(answer: Answer) -> str:
    """Text of `docreader ask` (contracts/cli.md «Текстовый вывод»)."""
    lines = [answer_head(answer)]
    lines += [f"! {warning}" for warning in answer.warnings]
    blocks: list[list[str]] = []
    confirmed = [claim for claim in answer.claims if claim.confirmed]
    unconfirmed = [claim for claim in answer.claims if not claim.confirmed]
    if confirmed:
        blocks.append(_confirmed_lines(confirmed))
    if unconfirmed:
        blocks.append(_unconfirmed_lines(unconfirmed))
    retry = retry_line(answer)
    if retry is not None:
        blocks.append([retry])
    blocks.append(_shown_lines(answer.shown))
    blocks.append([provenance_line(answer)])
    for block in blocks:
        lines.append("")
        lines += block
    return "\n".join(lines) + "\n"


# --- eval load (contracts/cli.md «docreader eval load») ---

_ACCEPTED_WORDS: tuple[tuple[GoldPath, str], ...] = (
    (GoldPath.AGREE, "совпало"),
    (GoldPath.CONFIRMED, "подтверждено"),
    (GoldPath.CHOSEN, "выбрано из двух"),
    (GoldPath.TYPED, "вписано"),
    (GoldPath.TEMPLATE, "из шаблона"),
)


def _plural(n: int, one: str, few: str, many: str) -> str:
    """«N слово» with the Russian form of the word for N."""
    if n % 10 == 1 and n % 100 != 11:
        word = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        word = few
    else:
        word = many
    return f"{n} {word}"


def _accepted_parts(kind: LoadKind, paths: dict[str, int], absent: int) -> list[str]:
    parts: list[str] = []
    for path, word in _ACCEPTED_WORDS:
        n = paths.get(path.value, 0)
        if path is GoldPath.TEMPLATE and kind is LoadKind.TEMPLATE:
            n -= absent  # a template «отсутствует» cell is stored with path template
        if n:
            parts.append(f"{word} {n}")
    if absent:
        parts.append(f"отсутствует {absent}")
    return parts


def _field_part(kind: LoadKind, name: str, counts: FieldCounts) -> str:
    """«name accepted/covered» with the by-path split when it is not just «из шаблона»."""
    head = f"{name} {counts.accepted}/{counts.covered}"
    parts = _accepted_parts(kind, counts.paths, counts.absent)
    if counts.absent or len(counts.paths) > 1 or kind is LoadKind.REVIEW:
        return f"{head} ({', '.join(parts)})" if parts else head
    return head


def render_eval_load_text(parsed: ParsedGold, report: LoadReport) -> str:
    """Output of `eval load`: counts, problems and the version; never a cell value."""
    docs = {doc for doc, _ in parsed.coverage}
    fields = {field for _, field in parsed.coverage}
    lines: list[str] = []
    if parsed.kind is LoadKind.REVIEW:
        cards = _plural(len(parsed.coverage), "карточка", "карточки", "карточек")
        lines.append(f"Загрузка: ответы страницы проверки ({cards})")
    else:
        rows = _plural(len(docs), "строка", "строки", "строк")
        columns = _plural(len(fields), "поле", "поля", "полей")
        lines.append(f"Загрузка: шаблон ({rows}, {columns})")

    accepted = len(parsed.values)
    parts = _accepted_parts(parsed.kind, report.paths, report.absent)
    head = f"  принято {accepted}" + (f": {', '.join(parts)}" if parts else "")
    lines.append(f"{head}; пропущено {report.unlabeled}")

    reasons = Counter(e.reason for e in parsed.errors)
    for error in parsed.errors:
        lines.append(f"  ошибок вида {reasons[error.reason]}: {error.where} — {error.reason}")
    if parsed.skipped_rows:
        skipped = "; ".join(f"{s.where} — {s.reason}" for s in parsed.skipped_rows)
        lines.append(f"  пропущены строки: {skipped}")

    diff = report.diff
    lines.append(
        f"  в пределах файла: добавлено {len(diff.added)}, изменено {len(diff.changed)}, "
        f"убрано {len(diff.removed)}"
    )
    if diff.other_kind:
        lines.append(f"  из файла другого вида: {len(diff.other_kind)}")
    if report.fields:
        by_field = ", ".join(_field_part(parsed.kind, n, c) for n, c in report.fields.items())
        lines.append(f"  по полям: {by_field}")
    lines.append(f"  версия эталона: {report.gold_sha256[:12]}")
    if report.needs_confirmation:
        removed = _plural(len(diff.removed), "значение", "значения", "значений")
        lines.append(f"  убирается {removed}: повторите с --yes, чтобы заменить")
    return "\n".join(lines)


def render_eval_load_json(parsed: ParsedGold, report: LoadReport) -> str:
    """JSON of `eval load`: counts and problem places only, no values and no text."""
    diff = report.diff
    payload = {
        "kind": parsed.kind.value,
        "added": len(diff.added),
        "changed": len(diff.changed),
        "removed": len(diff.removed),
        "same": len(diff.same),
        "other_kind": len(diff.other_kind),
        "paths": dict(report.paths),
        "absent": report.absent,
        "unlabeled": report.unlabeled,
        "fields": {name: c.as_json() for name, c in report.fields.items()},
        "errors": [{"where": e.where, "reason": e.reason} for e in parsed.errors],
        "skipped_rows": [{"where": s.where, "reason": s.reason} for s in parsed.skipped_rows],
        "needs_confirmation": report.needs_confirmation,
        "load_id": report.load_id,
        "gold_sha256": report.gold_sha256,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# --- eval review (contracts/cli.md «docreader eval review») ---

_MARK_WORDS = (
    ("changed", "изменилось"),
    ("disagree", "разошлось"),
    ("rules_only", "только правила"),
    ("none", "никто"),
    ("model_only", "только модель"),
    ("agree", "совпало"),
)


def render_eval_review_text(built: ReviewBuilt) -> str:
    """Output of `eval review`: path and counts; never a value or a quote."""
    parts = ", ".join(f"{word} {built.marks.get(mark, 0)}" for mark, word in _MARK_WORDS)
    lines = [
        f"Страница проверки: {built.path}",
        f"  карточек {built.cards}: {parts}",
        f"  уже с ответом из эталона: {built.carried}",
    ]
    if built.blind_waiting:
        lines.append(
            "  ждут слепой разметки (карточки не показаны): " + ", ".join(built.blind_waiting)
        )
    if built.without_places:
        lines.append(
            f"  без разбора на пункты (parse не выполнен): "
            f"{_plural(built.without_places, 'документ', 'документа', 'документов')}"
            " — места для их карточек не построены"
        )
    lines.append("  места для карточек без значения — только поиск по словам")
    return "\n".join(lines)


def render_eval_review_json(built: ReviewBuilt) -> str:
    """JSON of `eval review`: path and counts only."""
    payload = {
        "path": built.path,
        "build": built.build,
        "cards": built.cards,
        "marks": built.marks,
        "carried": built.carried,
        "blind_waiting": built.blind_waiting,
        "without_places": built.without_places,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# --- eval fields (contracts/cli.md «docreader eval fields») ---

_OUTCOME_WORDS = (
    ("correct", "верно"),
    ("wrong", "неверно"),
    ("missed", "пропущено"),
    ("invented", "придумано"),
    ("unlabeled", "не размечено"),
    ("no_result", "нет результата"),
    ("manual", "вручную"),
)
_TABLE_HEADS = ("верно", "неверно", "пропущено", "придумано", "нет рез.", "не разм.")
_TABLE_KEYS = ("correct", "wrong", "missed", "invented", "no_result", "unlabeled")


def _counts_by_name(counts: OutcomeCounts) -> dict[str, int]:
    return {o.value: n for o, n in counts.counts.items()}


def _provenance_short(record: FieldsRecord) -> str:
    prov = record.provenance
    if record.stage == "rules":
        return f"правила {prov.get('rules_version', '')}"
    if "runs" in prov:
        runs = prov["runs"]
        parts = sorted({f"подсказка {r['prompt_version']}, {r['model']}" for r in runs})
        return "извлечение; " + ("; ".join(parts) if parts else "результатов нет")
    return f"файл; {prov.get('source', '')}".rstrip("; ")


def _blind_short(blind: dict | None) -> str:
    if blind is None:
        return "слепой контроль: не проводился"
    return f"слепой контроль: запись {blind.get('record', '?')}"


def _field_table(items: Sequence[FieldTotals]) -> list[str]:
    rows: list[list[str]] = []
    for item in items:
        counts = _counts_by_name(item.counts)
        scored = item.counts.scored
        row = [item.field, f"{counts['correct']}/{scored}"]
        row += [str(counts[k]) for k in _TABLE_KEYS[1:]]
        rows.append(row)
    heads = ["поле", *_TABLE_HEADS]
    width = [max(len(r[i]) for r in [heads, *rows]) for i in range(len(heads))]
    lines = ["  " + "  ".join(h.ljust(w) if i == 0 else h.rjust(w)
                              for i, (h, w) in enumerate(zip(heads, width, strict=True)))]
    for r in rows:
        lines.append("  " + "  ".join(c.ljust(w) if i == 0 else c.rjust(w)
                                      for i, (c, w) in enumerate(zip(r, width, strict=True))))
    return lines


def render_eval_fields_text(record: FieldsRecord) -> str:
    """Output of `eval fields`: numbers and field names only; never a value or a quote."""
    counts = _counts_by_name(record.totals.overall)
    label = f" «{record.label}»" if record.label else ""
    share = (
        "" if record.reviewed_share is None else f", из проверки {record.reviewed_share:.0%}"
    )
    parts = ", ".join(
        f"{word} {counts[key]}" for key, word in _OUTCOME_WORDS if counts[key] or key == "correct"
    )
    lines = [
        f"Сравнение полей: запись {record.record}{label} ({_provenance_short(record)})",
        f"  версия эталона {record.gold_version[:12]}{share}; {_blind_short(record.blind)}",
        f"  пар {record.pairs}: {parts}",
    ]
    if record.totals.fields:
        lines += _field_table(record.totals.fields)
    if record.totals.not_extracted:
        lines.append("  поля, которые этап не извлекает (нет результата):")
        lines += _field_table(record.totals.not_extracted)
    lines.append(f"  разбор: {record.review_file}")
    return "\n".join(lines)


def render_eval_fields_json(record: FieldsRecord) -> str:
    """JSON of `eval fields`: counts, field names and paths only."""

    def item(t: FieldTotals) -> dict:
        return {"field": t.field, "counts": _counts_by_name(t.counts)}

    payload = {
        "record": record.record,
        "stage": record.stage,
        "label": record.label,
        "pairs": record.pairs,
        "counts": _counts_by_name(record.totals.overall),
        "fields": [item(t) for t in record.totals.fields],
        "not_extracted": [item(t) for t in record.totals.not_extracted],
        "review_file": record.review_file,
        "gold_version": record.gold_version,
        "reviewed_share": record.reviewed_share,
        "blind": record.blind,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# --- eval template and blind control (contracts/cli.md) ---


def render_eval_template_text(path: str, documents: int, fields: int, field_set: str) -> str:
    sets = {"prototype": "прототипа", "queue1": "очередь 1", "all": "весь каталог"}
    first = "" if field_set == "prototype" else "; прототипа 6 — первыми"
    return "\n".join([
        f"Шаблон: {path}",
        f"  документов {documents}, полей {fields} ({sets[field_set]}{first})",
        "  ячейки пусты; «отсутствует» — поля нет в договоре; варианты — через « || »",
    ])


def render_eval_template_json(path: str, documents: int, fields: int) -> str:
    return json.dumps(
        {"path": path, "documents": documents, "fields": fields}, ensure_ascii=False, indent=2
    )


def render_eval_blind_pick_text(report: BlindPickReport) -> str:
    layer = ", ".join(report.text_layer) if report.text_layer else "нет"
    return "\n".join([
        f"Слепой контроль: {', '.join(report.documents)} (текстовый слой: {layer})",
        f"Шаблон: {report.template} — разметьте до проверки их карточек",
    ])


def render_eval_blind_pick_json(report: BlindPickReport) -> str:
    return json.dumps(
        {"documents": report.documents, "text_layer": report.text_layer,
         "template": report.template},
        ensure_ascii=False, indent=2,
    )


# --- eval results, show, compare, export (contracts/cli.md) ---

_ALL_OUTCOME_WORDS = {
    **dict(_OUTCOME_WORDS),
    "same": "совпало", "differs": "разошлось", "blind_only": "только слепое",
    "reviewed_only": "только проверка",
}
_SEARCH_STAGES = frozenset({"search_plain", "search_rerank"})
_STAGE_WORDS = {
    "fields": "поля", "rules": "правила", "search_plain": "поиск без реранкера",
    "search_rerank": "поиск с реранкером", "gold_blind": "слепой контроль",
    "checks": "польза правил", "highlight": "выделение",
    "review_time": "время просмотра",
}


def _part_text(part: float, whole: float) -> str:
    return f"{part:g}/{whole:g}" + (f" ({part / whole:.0%})" if whole else "")


def _headline(stage: str, metrics: dict) -> str:
    """The main numbers of a record in one phrase."""
    if stage in ("fields", "rules", "highlight"):
        overall = metrics.get("overall", {})
        correct = overall.get("counts", {}).get("correct")
        if correct is None:
            return ""
        return f"верно {_part_text(correct, overall.get('scored', 0))}"
    if stage == "gold_blind":
        if "confirmed_pairs" not in metrics:
            return ""
        return (
            f"разошлось {metrics.get('confirmed_differs', 0)} из {metrics['confirmed_pairs']}"
            f" при подтверждённом значении системы"
        )
    if stage == "review_time":
        if "ratio" not in metrics:
            return ""
        return (
            f"экран {metrics['screen_per_value']:.1f} с, страница "
            f"{metrics['page_per_value']:.1f} с на значение, "
            f"отношение {metrics['ratio']:.2f}"
        )
    if stage == "checks":
        o = metrics.get("overall", {})
        return (
            f"в очереди неверных {_part_text(o.get('wrong_in_queue', 0), o.get('wrong', 0))}, "
            f"верных {_part_text(o.get('right_in_queue', 0), o.get('right', 0))}"
        )
    if "participating" in metrics:
        n = metrics["participating"]
        return (
            f"первое место {_part_text(metrics.get('first', 0), n)}, "
            f"первые пять {_part_text(metrics.get('top5', 0), n)}, "
            f"не найден {metrics.get('not_found', 0)}"
        )
    return ""


def _row_json(row: ResultRow, *, with_metrics: bool = False) -> dict:
    data = {
        "id": row.id,
        "created_at": row.created_at.isoformat(timespec="seconds"),
        "label": row.label,
        "stage": row.stage,
        "gold_version": row.gold_version,
        "current_gold": row.current_gold,
        "reviewed_share": row.reviewed_share,
        "blind": row.blind,
        "review_file": row.review_file,
        "provenance": row.provenance,
    }
    if with_metrics:
        data["metrics"] = row.metrics
    return data


def _provenance_text(provenance: dict) -> str:
    """The origin of a record on one line: code, model runs, settings (no contract text)."""
    parts = [f"код {provenance.get('code_version', '—')}"]
    for key, value in provenance.items():
        if key == "code_version":
            continue
        if key == "runs":
            parts += [
                f"запуск {r.get('id')} ({r.get('model') or '—'}, {r.get('prompt_version') or '—'})"
                for r in value
            ]
        elif isinstance(value, (dict, list)):
            parts.append(f"{key} {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        else:
            parts.append(f"{key} {value}")
    return "; ".join(parts)


def _version_text(row: ResultRow) -> str:
    if row.gold_version is None:
        return "—"
    return row.gold_version[:12] + ("" if row.current_gold else " (прежняя)")


def render_eval_results_text(rows: Sequence[ResultRow]) -> str:
    if not rows:
        return "Записей нет: docreader eval fields, eval search или eval blind report"
    table = [["№", "дата", "метка", "этап", "версия эталона", "главные метрики"]]
    for r in rows:
        extra = []
        if r.reviewed_share is not None:
            extra.append(f"проверено {r.reviewed_share:.0%}")
        if r.stage != "gold_blind" and r.blind and "confirmed_pairs" in r.blind:
            extra.append(
                f"слепой контроль {r.blind.get('confirmed_differs', 0)} из "
                f"{r.blind['confirmed_pairs']}"
            )
        headline = "; ".join(p for p in (_headline(r.stage, r.metrics), *extra) if p)
        table.append([
            str(r.id), f"{r.created_at:%Y-%m-%d %H:%M}", r.label or "—",
            _STAGE_WORDS.get(r.stage, r.stage), _version_text(r), headline,
        ])
    return _aligned(table, left_columns=(2, 3, 4, 5))


def render_eval_results_json(rows: Sequence[ResultRow]) -> str:
    return json.dumps(
        {"records": [_row_json(r, with_metrics=True) for r in rows]}, ensure_ascii=False, indent=2
    )


def _case_line(row: ResultRow, case: ShownCase) -> str:
    flags = f" [{', '.join(case.flags)}]" if case.flags else ""
    if row.stage in _SEARCH_STAGES:
        if "excluded" in case.flags:
            what = "вне метрик"
        else:
            what = f"место {case.place}" if case.place is not None else "не найден"
        return f"  {case.question_key} {case.document_id} {what}{flags}"
    word = _ALL_OUTCOME_WORDS.get(case.outcome or "", case.outcome or "—")
    return f"  {case.document_id} {case.field} {word}{flags}"


def render_eval_show_text(shown: ShownRecord) -> str:
    row = shown.row
    label = f" «{row.label}»" if row.label else ""
    lines = [
        f"Запись {row.id}{label}: {_STAGE_WORDS.get(row.stage, row.stage)}, "
        f"версия эталона {_version_text(row)}",
    ]
    head = _headline(row.stage, row.metrics)
    if head:
        lines.append(f"  {head}")
    lines.append(f"  происхождение: {_provenance_text(row.provenance)}")
    overall = row.metrics.get("overall", {}) if row.stage in ("fields", "rules") else {}
    counts = overall.get("counts")
    if counts:
        lines.append("  " + ", ".join(
            f"{word} {counts[key]}" for key, word in _OUTCOME_WORDS if counts.get(key)
        ))
    lines.append(f"Случаев по фильтру: {len(shown.cases)}")
    lines += [_case_line(row, c) for c in shown.cases]
    return "\n".join(lines)


def render_eval_show_json(shown: ShownRecord) -> str:
    payload = {
        "record": _row_json(shown.row, with_metrics=True),
        "cases": [
            {
                "case_key": c.case_key, "document_id": c.document_id, "field": c.field,
                "question_key": c.question_key, "outcome": c.outcome, "place": c.place,
                "flags": list(c.flags),
            }
            for c in shown.cases
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _changes_json(items: Sequence[CaseChange]) -> list[dict]:
    return [{"case_key": c.case_key, "before": c.before, "after": c.after} for c in items]


def render_eval_compare_text(report: CompareReport) -> str:
    c = report.comparison
    lines = [
        f"Сравнение записей {report.a.id} и {report.b.id}: "
        f"{_STAGE_WORDS.get(report.a.stage, report.a.stage)}"
    ]
    if c.gold_differs:
        lines.append(
            f"  разные версии эталона: {_version_text(report.a)} и {_version_text(report.b)} — "
            "часть различий из-за эталона, она в отдельной группе"
        )
    changed = [(k, a, b) for k, (a, b) in c.metrics.items() if a != b]
    if changed:
        lines.append("  метрики, которые изменились:")
        lines += [f"    {k}: {a:g} → {b:g}" for k, a, b in changed]
    else:
        lines.append("  метрики не изменились")
    groups = (
        ("стало лучше", c.better), ("стало хуже", c.worse), ("вне сравнения", c.outside),
        ("из-за эталона", c.by_gold),
    )
    for title, items in groups:
        if not items and title == "из-за эталона":
            continue
        lines.append(f"  {title}: {len(items)}")
        lines += [f"    {i.case_key}: {i.before} → {i.after}" for i in items]
    return "\n".join(lines)


def render_eval_compare_json(report: CompareReport) -> str:
    c = report.comparison
    payload = {
        "a": report.a.id,
        "b": report.b.id,
        "stage": report.a.stage,
        "gold_differs": c.gold_differs,
        "metrics": {k: [a, b] for k, (a, b) in c.metrics.items()},
        "better": _changes_json(c.better),
        "worse": _changes_json(c.worse),
        "outside": _changes_json(c.outside),
        "by_gold": _changes_json(c.by_gold),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_eval_export_text(report: ExportReport) -> str:
    return f"Выгрузка: {report.path}\n  записей {report.records}"


def render_eval_export_json(report: ExportReport) -> str:
    return json.dumps({"path": report.path, "records": report.records}, ensure_ascii=False)


# --- eval questions (contracts/cli.md «Вопросы») ---


def render_eval_questions_load_text(report: QuestionsReport) -> str:
    lines: list[str] = []
    for f in report.files:
        lines.append(
            f"Вопросы: {f.file} — загружено {f.loaded}, заменено {f.replaced}, "
            f"ошибок {len(f.errors)}"
        )
        lines += [f"  вопрос {e.number}: {e.reason}" for e in f.errors]
    c = report.composition
    lines.append(
        f"Набор: {_plural(c.total, 'вопрос', 'вопроса', 'вопросов')} — текст {c.text}, "
        f"таблица {c.table}, оба {c.both}; без ответа {c.no_answer}; "
        f"с ложной посылкой {c.false_premise}"
    )
    lines += [f"  {w}" for w in report.warnings]
    for conflict in report.conflicts:
        lines.append(
            f"  вопрос {conflict.key} есть в двух файлах ({conflict.files[0]} и "
            f"{conflict.files[1]}): признаки взяты из последнего"
        )
    return "\n".join(lines)


def render_eval_questions_generate_text(report: GenerateReport) -> str:
    return "\n".join([
        f"Предложенные вопросы: {report.path}",
        f"  с ответом {report.with_answer}, без ответа {report.no_answer}"
        + (f" (не хватило {report.no_answer_shortfall})" if report.no_answer_shortfall else "")
        + ", "
        f"с ложной посылкой {report.false_premise} (не хватило пар {report.shortfall})",
        "  просмотрите файл, уберите лишние и загрузите: docreader eval questions load …",
    ])


def render_eval_questions_clauses_text(report: ClausesReport) -> str:
    return "\n".join([
        f"Пункты из ответов: {report.path}",
        f"  вопросов без пункта {report.without_clause}: предложено {report.proposed}, "
        f"без подтверждённых утверждений {report.no_confirmed}",
    ])


# --- eval blind report (feature 02, T025) -------------------------------------------------------


def _blind_percent(part: int, whole: int) -> str:
    return f"{part / whole * 100:.1f}".replace(".", ",") + "%" if whole else "—"


def render_eval_blind_report_text(report: BlindReport) -> str:
    t = report.totals
    lines = [
        f"Слепой контроль: запись {report.record}",
        f"  пар {t.pairs}: совпало {t.same}, разошлось {t.differs}, нет слепого "
        f"{t.reviewed_only}, не проверено {t.blind_only}",
        f"  при подтверждённом значении системы: разошлось {t.confirmed_differs} из "
        f"{t.confirmed_pairs} ({_blind_percent(t.confirmed_differs, t.confirmed_pairs)}; "
        "ориентир ≤ 3%)",
    ]
    if t.not_reviewed:
        lines.append(f"  проверено до слепой разметки (не в итоге): {t.not_reviewed}")
    lines.append(f"  разбор: {report.review_file}")
    return "\n".join(lines)


def render_eval_blind_report_json(report: BlindReport) -> str:
    return json.dumps(report.to_json(), ensure_ascii=False, indent=2)


# --- eval search (feature 02, T037) -------------------------------------------------------------


def _search_share(count: int, whole: int) -> str:
    return f"{count} / {whole} ({round(count / whole * 100)}%)" if whole else f"{count} / 0"


def _search_median(value: float | None) -> str:
    if value is None:
        return "—"
    return str(int(value)) if value == int(value) else str(value).replace(".", ",")


def render_eval_search_text(report: SearchReport) -> str:
    plain, rerank = report.variants["search_plain"], report.variants["search_rerank"]
    ids = report.records
    lines = [
        f"Замер поиска: записи {ids['search_plain']} (без реранкера) и "
        f"{ids['search_rerank']} (с реранкером)",
        f"  вопросов {report.questions}: участвуют {plain['participating']}, без ответа "
        f"{report.no_answer}, вида «таблица» {report.table}, "
        f"пункт не указан {report.unspecified}",
    ]
    table = [["", "первое место", "первые пять", "медиана", "не найден"]]
    for name, m in (("без реранкера", plain), ("с реранкером", rerank)):
        whole = m["participating"]
        table.append([
            name, _search_share(m["first"], whole), _search_share(m["top5"], whole),
            _search_median(m["median_place"]), str(m["not_found"]),
        ])
    widths = [max(len(r[i]) for r in table) for i in range(5)]
    for row in table:
        cells = "  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True))
        lines.append("  " + cells.rstrip())
    lines.append(f"  разбор: {report.review_file}")
    return "\n".join(lines)


def render_eval_search_json(report: SearchReport) -> str:
    return json.dumps(
        {
            "records": report.records, "variants": report.variants,
            "questions": report.questions, "review_file": report.review_file,
            "no_answer": report.no_answer, "table": report.table,
            "unspecified": report.unspecified,
        },
        ensure_ascii=False, indent=2,
    )


def render_check_text(report: CheckReport) -> str:
    """Text of `docreader check`: counts, ids and rule codes only, never a value or a quote."""
    lines: list[str] = []
    for doc in report.documents:
        c = doc.counts
        lines.append(
            f"{doc.document_id}  проверено  принято {c['accepted']}, "
            f"требует просмотра {c['needs_review']}, отклонено {c['rejected']}, "
            f"не найдено {c['not_found']}"
        )
        if doc.violated:
            lines.append(f"        нарушено: {', '.join(doc.violated)}")
    lines += [
        f"{s.document_id}  пропущено  нет извлечения — docreader extract {s.document_id}"
        for s in report.skipped
    ]
    t = report.totals
    f = t["fields"]
    run = f"запуск {report.run_id}, " if report.run_id is not None else ""
    lines.append(
        f"Итого: проверено {t['checked']}, пропущено {t['skipped']}; "
        f"полей: принято {f['accepted']}, требует просмотра {f['needs_review']}, "
        f"отклонено {f['rejected']}, не найдено {f['not_found']} ({run}правила {CHECKS_VERSION})"
    )
    return "\n".join(lines)


def render_check_summary_json(summary: CheckSummary) -> str:
    return json.dumps(summary.to_json(), ensure_ascii=False, indent=2)


def render_check_summary_text(summary: CheckSummary) -> str:
    """Text of `check summary`: counts only."""
    heads = ("принято", "требует просмотра", "отклонено", "не найдено")
    statuses = [s.value for s in FieldStatus]
    width = max(len(f) for f in summary.fields)
    widths = [max(len(h), 6) for h in heads]

    def row(name: str, counts: dict[str, int]) -> str:
        cells = "  ".join(f"{counts[s]:>{w}}" for s, w in zip(statuses, widths, strict=True))
        return f"  {name:<{width}}  {cells}"

    head = "  ".join(f"{h:>{w}}" for h, w in zip(heads, widths, strict=True))
    lines = [
        f"Статусы полей (правила {CHECKS_VERSION}): договоров {summary.documents}, "
        f"проверки устарели у {summary.stale}",
        f"  {'поле':<{width}}  {head}",
        *(row(f, c) for f, c in summary.fields.items()),
        row("всего", summary.total),
    ]
    d = summary.decisions
    lines.append(
        f"Решения аналитика: {sum(d.values())} (подтверждено {d['confirm']}, "
        f"исправлено {d['correct']}, в договоре нет {d['absent']}); "
        f"значение системы изменилось у {summary.system_changed}"
    )
    return "\n".join(lines)


def render_check_report_json(report: CheckReportRecord) -> str:
    return json.dumps({
        "record": report.record,
        "label": report.label,
        "checks_version": CHECKS_VERSION,
        "gold_version": report.gold_version[:12],
        "metrics": report.metrics,
        "outside": {"no_gold": report.no_gold, "stale": report.stale},
        "review_file": report.review_file,
    }, ensure_ascii=False, indent=2)


def render_check_report_text(report: CheckReportRecord) -> str:
    """Text of `check report`: counts and rule codes only, never a value."""
    o = report.metrics["overall"]

    def share(part: int, whole: int) -> str:
        return f"{part} из {whole}" + (f" ({part / whole:.0%})" if whole else "")

    label = f" «{report.label}»" if report.label else ""
    lines = [
        f"Польза правил: запись {report.record}{label} (правила {CHECKS_VERSION}), "
        f"версия эталона {report.gold_version[:12]}",
        f"  пар {o['pairs']}: верных {o['right']}, неверных {o['wrong']}; в очереди: "
        f"неверных {share(o['wrong_in_queue'], o['wrong'])}, "
        f"верных {share(o['right_in_queue'], o['right'])}",
    ]
    rules = report.metrics["rules"]
    if rules:
        width = max(len(r) for r in rules)
        lines.append(f"  {'правило':<{width}}  сработало  на неверных")
        lines += [
            f"  {r:<{width}}  {v['fired']:>9}  {v['fired_on_wrong']:>11}"
            for r, v in sorted(rules.items())
        ]
    lines.append(
        f"  договоров вне отчёта: без эталона {report.no_gold}, проверки устарели {report.stale}"
    )
    lines.append(f"  разбор: {report.review_file}")
    return "\n".join(lines)


def render_check_undo_text(result: UndoResult) -> str:
    """Line of `check undo`: ids and status only, never a value."""
    head = f"{result.document_id} {result.field}"
    if not result.had_decision:
        return f"{head}: решения не было, ничего не изменено"
    return f"{head}: решение отменено; статус: {status_word(result.status)}"


def render_check_undo_json(result: UndoResult) -> str:
    return json.dumps(
        {
            "document_id": result.document_id,
            "field": result.field,
            "had_decision": result.had_decision,
            "status": result.status,
        },
        ensure_ascii=False,
        indent=2,
    )


def render_check_queue_json(built: QueueBuilt) -> str:
    return json.dumps(built.to_json(), ensure_ascii=False, indent=2)


def render_check_queue_text(built: QueueBuilt) -> str:
    """Text of `check queue`: path and counts, never a value."""
    by = built.by_status
    return "\n".join([
        f"Очередь: {built.path}",
        f"  карточек {built.cards}: требует просмотра {by['needs_review']}, "
        f"отклонено {by['rejected']}; значение системы изменилось {built.system_changed}",
        "  по полям: " + (", ".join(f"{f} {n}" for f, n in built.by_field.items()) or "—"),
        f"  договоров с устаревшими проверками: {built.stale}"
        + (" (сначала docreader check)" if built.stale else ""),
    ])


_DECISION_WORDS = {"confirm": "подтверждено", "correct": "исправлено", "absent": "в договоре нет"}
_LOAD_ERRORS = {
    "agree_without_value": "«верно» без найденного значения",
    "clause_unknown": "пункта нет в договоре",
    "kind_invalid": "значение не приводится к виду поля",
    "unknown_card": "карточки нет в сборке",
    "unknown_answer": "неизвестный ответ",
}


def render_check_load_text(report: CheckLoadReport) -> str:
    """`check load`: counts, card keys and reason words only (FR-013)."""
    accepted = sum(report.accepted.values())
    parts = ", ".join(f"{_DECISION_WORDS[k]} {n}" for k, n in report.accepted.items())
    lines = [
        f"Решения: ответы страницы очереди ({report.cards} карточек)",
        f"  принято {accepted}: {parts}; пропущено {report.skipped}",
    ]
    if report.errors:
        lines.append(f"  не принято {len(report.errors)}:")
        lines += [f"    карточка {k} — {_LOAD_ERRORS.get(r, r)}" for k, r in report.errors]
    if report.not_applied:
        lines.append(f"  не применено {report.not_applied}: договора или поля больше нет")
    lines.append(f"  статусы пересчитаны у {report.recomputed} полей")
    return "\n".join(lines)


_TABLE_STATE_WORD = {
    CellState.UNREVIEWED: "требует просмотра",
    CellState.NEEDS_REVIEW: "требует просмотра",
    CellState.REJECTED: "отклонено",
    CellState.NOT_FOUND: "не найдено",
    CellState.NO_EXTRACTION: "поля не извлечены",
    CellState.CHECKS_STALE: "проверки не выполнены или устарели",
}


def table_state_word(state: CellState) -> str:
    """The mark of a table cell without a counted value, as `ask-table` prints it."""
    return _TABLE_STATE_WORD[state]


_TABLE_HEAD = {
    "refused": "отказ",
    "clarify": "нужно уточнение",
    "unsupported": "не поддерживается",
}


def render_table_json(answer: TableAnswer) -> str:
    """Text of `docreader ask-table --json` (contracts/cli.md «--json»)."""
    return json.dumps(answer.to_json(), ensure_ascii=False, indent=2)


# reasons of «Не учтено» (contracts/cli.md), in the order of the cell states
_TABLE_REASON_WORD = {
    CellState.UNREVIEWED: "требует просмотра",
    CellState.NEEDS_REVIEW: "требует просмотра, значения нет",
    CellState.REJECTED: "отклонено",
    CellState.NOT_FOUND: "не найдено",
    CellState.NO_EXTRACTION: "поля не извлечены",
    CellState.CHECKS_STALE: "проверки не выполнены или устарели",
}
_CORRECTED_FLAG = "human_corrected"


def table_cell_text(cell: tq.Cell, shown: str | None) -> str:
    if cell.state is CellState.EFFECTIVE and shown is not None:
        if _CORRECTED_FLAG in cell.flags:
            return f"{shown} (исправлено аналитиком)"
        return shown
    word = _TABLE_STATE_WORD[cell.state]
    if cell.state is CellState.UNREVIEWED and shown is not None:
        return f"{shown}, {word}"
    return f"—, {word}"


def table_row_clause(item: tq.ResultRow, query: tq.TableQuery) -> str | None:
    """The clause of the condition field (for `party` the first of customer/contractor)."""
    fields = ("customer_name_short", "contractor_name_short") if query.field == "party" else (
        query.field,)
    return next((item.row.cells[f].clause_id for f in fields if item.row.cells[f].clause_id), None)


def table_provenance_line(answer: TableAnswer) -> str:
    p = answer.provenance
    return (
        f"Получено: код {p.code_version}; модель {p.llm_model}, подсказка {p.prompt_version}; "
        f"правила {p.checks_version}; сегодня {answer.today.isoformat()}"
    )


def _table_row_line(item: tq.ResultRow, query: tq.TableQuery) -> str:
    cells = item.row.cells

    def amount(field: str) -> str:
        cell = cells[field]
        return table_cell_text(cell, None if cell.value is None else tq.format_amount(cell.value))

    def plain(field: str) -> str:
        cell = cells[field]
        return table_cell_text(cell, cell.value)

    clause = table_row_clause(item, query)
    parts = [
        item.row.document_id,
        f"№ {plain('contract_number')}",
        f"заказчик {plain('customer_name_short')}",
        f"подрядчик {plain('contractor_name_short')}",
        f"без НДС {amount('amount_without_vat')}",
        f"с НДС {amount('amount_with_vat')}",
        f"окончание {plain('contract_end_date')}",
    ]
    if clause is not None:
        parts.append(f"({clause})")
    if item.unreviewed:
        parts.append("(непроверенное)")
    return "  " + "   ".join(parts)


def excluded_line(result: tq.Result) -> str | None:
    """«Не учтено (J): <reason> <n> — <ids>; …» in the order of the states, or None."""
    parts = []
    for state, word in _TABLE_REASON_WORD.items():
        docs = result.excluded.get(state.value, ())
        if docs:
            parts.append(f"{word} {len(docs)} — {', '.join(docs)}")
    if not parts:
        return None
    total = sum(len(docs) for docs in result.excluded.values())
    return f"Не учтено ({total}): " + "; ".join(parts)


def table_head(answer: TableAnswer) -> str:
    seconds = f"{answer.seconds:.1f}".replace(".", ",")
    tail = f"повторов {int(answer.retried)}; {seconds} с"
    result = answer.result
    if answer.outcome.value == "answered" and result is not None:
        count = _plural(result.count, "договор", "договора", "договоров")
        if result.include_unreviewed:
            count += ", включает непроверенные значения"
        return (
            f"По таблице — ответ: {count}; учтено {result.considered} из {result.total}, "
            f"не учтено {result.total - result.considered}; {tail}"
        )
    return f"По таблице — {_TABLE_HEAD.get(answer.outcome.value, 'ошибка')}; {tail}"


def render_table_text(answer: TableAnswer, list_rows: int) -> str:
    """Text of `docreader ask-table` (contracts/cli.md «Текстовый вывод»)."""
    lines = [table_head(answer)]
    result = answer.result
    if answer.outcome.value == "answered" and result is not None:
        query = result.query
        lines += ["", f"Условие: {tq.describe(query)}"]
        if result.matched_names:
            lines.append(f"Совпали наименования: {', '.join(result.matched_names)}")
        if answer.other:
            lines.append(f"Выполнен первый запрос; не выполнено: {answer.other}")
        lines.append("")
        if result.count == 0:
            lines.append("Таких договоров нет.")
        else:
            heading = "Договоры" if query.action == "list" else "Из каких договоров"
            lines.append(f"{heading} ({result.count}):")
            lines += [_table_row_line(item, query) for item in result.rows[:list_rows]]
            if result.count > list_rows:
                lines.append(f"  … ещё {result.count - list_rows} — полный список: --json")
        excluded = excluded_line(result)
        if excluded is not None:
            lines += ["", excluded]
    else:
        if answer.reason:
            lines += ["", f"Причина: {answer.reason}"]
        if answer.outcome.value == "refused":
            lines.append("Поиск по тексту не подставляется (docreader ask)")
    lines += ["", table_provenance_line(answer)]
    return "\n".join(lines) + "\n"


# --- the route of `ask --auto` (feature 11, research R-5) ------------------------------------

_ROUTE_WORD = {"table": "таблица", "text": "текст"}
_ROUTE_NOTE_TEXT = {
    "default_route": "Маршрут выбран по умолчанию; по таблице — docreader ask-table",
    "not_a_count": ("Похоже на вопрос по таблице: ответ по тексту — не подсчёт по всем "
                    "договорам (docreader ask-table)"),
    "several_documents": "В вопросе несколько договоров — поиск не ограничен; укажите "
                         "--document",
    "passages_ignored": "--passages не применён: маршрут «таблица»",
    "include_unreviewed_ignored": "--include-unreviewed не применён: маршрут «текст»",
    "table_no_answer": "По тексту — docreader ask без --auto",
}
_TABLE_NO_ANSWER = ("refused", "clarify", "unsupported")


def route_notes(
    decision: RouteDecision,
    *,
    passages: int | None,
    include_unreviewed: bool,
    table_outcome: str | None,
) -> list[str]:
    """Note codes of a routed question, in the fixed order (tests/unit/test_routing_render.py)."""
    notes: list[str] = []
    if decision.second_part:
        notes.append("second_part")
    if decision.method == "default":
        notes.append("default_route")
    if decision.method == "document" and decision.counting_cue is not None:
        notes.append("not_a_count")
    if decision.several_documents:
        notes.append("several_documents")
    if decision.route == "table" and passages is not None:
        notes.append("passages_ignored")
    if decision.route == "text" and include_unreviewed:
        notes.append("include_unreviewed_ignored")
    if decision.route == "table" and table_outcome in _TABLE_NO_ANSWER:
        notes.append("table_no_answer")
    return notes


def _route_basis(decision: RouteDecision) -> str:
    if decision.method == "document":
        source = "из вопроса" if decision.document_source == "question" else "из параметра"
        return f"по договору {decision.document_id} {source}"
    if decision.method == "default":
        return "по умолчанию"
    if decision.method == "manual":
        return "выбран вручную"
    label = decision.label()
    return f"по признакам ({label})" if label else "по признакам"


def route_line(decision: RouteDecision) -> str:
    """The first line of the route output: the route, its basis and the cue version."""
    return (f"Маршрут: {_ROUTE_WORD[decision.route]} — {_route_basis(decision)}; "
            f"признаки {decision.version}")


def render_route_lines(decision: RouteDecision, notes: list[str]) -> list[str]:
    """The route line, then one «! …» line per note; no word of the question."""
    lines = [route_line(decision)]
    for code in notes:
        if code == "second_part":
            other = "docreader ask" if decision.route == "table" else "docreader ask-table"
            lines.append(f"! Вторая часть вопроса не выполнена — задайте её отдельно: {other}")
        else:
            lines.append(f"! {_ROUTE_NOTE_TEXT[code]}")
    return lines


def render_routed_json(decision: RouteDecision, notes: list[str], answer: dict) -> str:
    """Text of `docreader ask --auto --json`: the route, the notes and the route's own JSON."""
    return json.dumps({"route": decision.to_json(), "notes": notes, "answer": answer},
                      ensure_ascii=False, indent=2)


# --- `docreader process` (feature 14) -----------------------------------------------------
# Ids, stages, states, reasons, counts and time only; never file names (research R-11).

_PROCESS_CELL_WORDS = {
    State.DONE: "готово",
    State.NEEDS_REVIEW: "просм.",
    State.FAILED: "ошибка",
}
_PROCESS_TABLE_HEADER = ["ID", *_LIST_HEADER[6:]]


def render_process_progress(event: pipeline.ProcessEvent) -> str | None:
    """One progress line of a `process` event; `None` when the event prints nothing."""
    from docreader import pipeline  # lazy: pipeline imports stage modules that import render
    if isinstance(event, pipeline.IntakeDone):
        return (
            f"Приём: добавлено {event.added}, уже было {event.existing}, "
            f"отклонено {sum(event.rejected.values())}"
        )
    if isinstance(event, pipeline.ServicesChecked):
        if event.problems:
            return None
        if not event.needed:
            return "Службы: не нужны"
        checked = [name for name in event.needed if name not in event.forbidden]
        parts = []
        if checked:
            parts.append(f"{', '.join(checked)} — доступны")
        if event.forbidden:
            parts.append(
                f"{', '.join(event.forbidden)} — не запускаются на этой машине "
                "(DOCREADER_FORBID_MODELS)"
            )
        return f"Службы: {'; '.join(parts)}"
    if isinstance(event, pipeline.StageStarted):
        count = _plural(event.documents, "документ", "документа", "документов")
        return f"[{event.number}/{event.total}] {_STAGE_NAMES[event.stage]}: {count}"
    if isinstance(event, pipeline.DocumentStarted):
        number = STAGES.index(event.stage) + 1
        return (
            f"[{number}/{len(STAGES)}] {_STAGE_NAMES[event.stage]}: "
            f"{event.document_id} ({event.number} из {event.total})"
        )
    return None  # StageFinished


def _process_cell_word(cell: pipeline.StageCell) -> str:
    word = _PROCESS_CELL_WORDS.get(cell.state)
    if word is not None:
        return word
    return "—" if cell.blocked_by is not None else "ожидает"


def _process_header(result: pipeline.ProcessResult) -> str:
    parts: list[str] = []
    if result.stage_runs:
        first, last = min(result.stage_runs.values()), max(result.stage_runs.values())
        parts.append(f"запуск {first}" if first == last else f"запуски {first}–{last}")
    parts.append(_plural(len(result.documents), "документ", "документа", "документов"))
    total = round(result.seconds)
    parts.append(f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}")
    return "Обработка: " + ", ".join(parts)


def _process_table(documents: tuple[pipeline.DocumentSummary, ...]) -> list[str]:
    rows = [_PROCESS_TABLE_HEADER]
    for doc in documents:
        rows.append([doc.document_id] + [
            _process_cell_word(doc.stages[stage]) if stage in doc.stages else "—"
            for stage in STAGES
        ])
    widths = [max(len(row[col]) for row in rows) for col in range(len(rows[0]))]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]


def _process_reasons(documents: tuple[pipeline.DocumentSummary, ...]) -> list[str]:
    lines: list[str] = []
    for doc in documents:
        blocked: dict[Stage, list[Stage]] = {}
        for stage in STAGES:
            cell = doc.stages.get(stage)
            if cell is None:
                continue
            if cell.blocked_by is not None:
                blocked.setdefault(cell.blocked_by, []).append(stage)
            elif cell.reason:
                lines.append(f"  {doc.document_id} {_STAGE_NAMES[stage]}: {cell.reason}")
        for cause, stages in blocked.items():
            names = ", ".join(_STAGE_NAMES[stage] for stage in stages)
            lines.append(
                f"  {doc.document_id} {names}: не выполнен этап «{_STAGE_NAMES[cause]}»"
            )
    return lines


def _process_tail(result: pipeline.ProcessResult) -> list[str]:
    lines = [
        f"{doc_id}: не найден — список документов: docreader list"
        for doc_id in result.unknown_ids
    ]
    intake = result.intake
    if intake is not None and intake.rejected:
        reasons = ", ".join(f"{reason} — {n}" for reason, n in intake.rejected.items())
        lines.append(f"Отклонено при приёме: {reasons} (отчёт: {intake.report_path})")
    return lines


def render_process_summary(result: pipeline.ProcessResult) -> str:
    """The summary `process` prints to stdout."""
    from docreader import pipeline  # lazy: pipeline imports stage modules that import render
    lines: list[str] = []
    if result.outcome is pipeline.Outcome.SERVICES_UNAVAILABLE:
        lines.append("Нельзя начать: недоступны службы")
        lines += [f"  {p.service}: {p.message}" for p in result.services.problems]
    elif result.outcome is pipeline.Outcome.NOTHING_TO_DO:
        lines.append("Делать нечего: все этапы выбранных документов выполнены")
        if not result.documents and not result.unknown_ids:
            lines.append("Добавить документы и обработать их: docreader process ПАПКА")
    else:
        lines.append(_process_header(result))
        lines += _process_table(result.documents)
        reasons = _process_reasons(result.documents)
        if reasons:
            lines.append("Причины:")
            lines += reasons
        stop = result.stop
        if stop is not None:
            where = f", {stop.document_id}" if stop.document_id else ""
            lines.append(f"Остановлено на этапе «{_STAGE_NAMES[stop.stage]}»{where}: {stop.reason}")
        if result.stop_requested:
            lines.append(
                f"Остановлено по запросу на этапе «{_STAGE_NAMES[result.stop_stage]}»"
                if result.stop_stage is not None
                else "Остановлено по запросу после приёма"
            )
    lines += _process_tail(result)
    return "\n".join(lines)


def _stage_cell_json(cell: pipeline.StageCell) -> dict:
    return {
        "state": cell.state.value,
        "reason": cell.reason,
        "ran": cell.ran,
        "blocked_by": cell.blocked_by.value if cell.blocked_by is not None else None,
    }


def _intake_json(event: pipeline.IntakeDone) -> dict:
    return {
        "run_id": event.run_id,
        "added": event.added,
        "existing": event.existing,
        "rejected": dict(event.rejected),
        "report_path": event.report_path,
        "interrupted": event.interrupted,
    }


def _services_json(event: pipeline.ServicesChecked) -> dict:
    return {
        "needed": list(event.needed),
        "forbidden": list(event.forbidden),
        "problems": [
            {"stage": p.stage.value, "service": p.service, "message": p.message}
            for p in event.problems
        ],
    }


def process_event_json(event: pipeline.ProcessEvent | pipeline.ProcessResult) -> str:
    """One JSON object on one line: a progress event or, last, the `summary`."""
    from docreader import pipeline  # lazy: pipeline imports stage modules that import render
    body: dict
    if isinstance(event, pipeline.IntakeDone):
        body = {"event": "intake_done", **_intake_json(event)}
    elif isinstance(event, pipeline.ServicesChecked):
        body = {"event": "services_checked", **_services_json(event)}
    elif isinstance(event, pipeline.StageStarted):
        body = {"event": "stage_started", "stage": event.stage.value, "number": event.number,
                "total": event.total, "documents": event.documents}
    elif isinstance(event, pipeline.DocumentStarted):
        body = {"event": "document_started", "stage": event.stage.value,
                "document_id": event.document_id, "number": event.number, "total": event.total}
    elif isinstance(event, pipeline.StageFinished):
        body = {"event": "stage_finished", "stage": event.stage.value, "run_id": event.run_id,
                "counts": dict(event.counts), "stopped": event.stopped,
                "interrupted": event.interrupted}
    else:
        stop = event.stop
        body = {
            "event": "summary",
            "outcome": event.outcome.value,
            "intake": _intake_json(event.intake) if event.intake is not None else None,
            "unknown_ids": list(event.unknown_ids),
            "services": _services_json(event.services),
            "stage_runs": {stage.value: run for stage, run in event.stage_runs.items()},
            "documents": [
                {
                    "document_id": doc.document_id,
                    "stages": {s.value: _stage_cell_json(c) for s, c in doc.stages.items()},
                }
                for doc in event.documents
            ],
            "stop": None if stop is None else {
                "stage": stop.stage.value, "document_id": stop.document_id,
                "reason": stop.reason,
            },
            "seconds": event.seconds,
        }
    return json.dumps(body, ensure_ascii=False)


# --- review time (feature 12e, T017; the measurement of quickstart Б) ---------------

_DURATION_PART = re.compile(r"[0-9]+")


def parse_duration(text: str) -> int:
    """Seconds from «MM:СС» or «Ч:ММ:СС»; the minutes of MM:СС are unbounded, the rest 0–59."""
    error = ValueError(f"Время вида ММ:СС или Ч:ММ:СС, больше нуля: {text}")
    parts = text.strip().split(":")
    if len(parts) not in (2, 3) or not all(_DURATION_PART.fullmatch(p) for p in parts):
        raise error
    numbers = [int(p) for p in parts]
    if len(numbers) == 2:
        minutes, seconds = numbers
        if seconds > 59:
            raise error
        total = minutes * 60 + seconds
    else:
        hours, minutes, seconds = numbers
        if minutes > 59 or seconds > 59:
            raise error
        total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        raise error
    return total


def format_duration(seconds: int) -> str:
    """«М:СС» below an hour, «Ч:ММ:СС» from an hour on."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def render_review_time_text(record: dict) -> str:
    """Output of `review-time` for one record: durations and ratios, no contract text."""
    first = f"Запись {record['id']}: этап review_time"
    if record["label"]:
        first += f", метка «{record['label']}»"
    screen = record["screen_seconds"]
    page = record["page_seconds"]
    return "\n".join(
        [
            first,
            f"Значений: {record['values']}",
            f"Экран: {format_duration(screen)} ({screen} с), "
            f"{record['screen_per_value']:.1f} с на значение",
            f"Страница очереди: {format_duration(page)} ({page} с), "
            f"{record['page_per_value']:.1f} с на значение",
            f"Отношение экран/страница: {record['ratio']:.2f}",
        ]
    )
