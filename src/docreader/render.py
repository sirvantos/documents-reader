"""Rendering of the `docreader add` intake report (pure functions, no I/O).

The report dict has the shape described in specs/001-document-intake/contracts/cli.md.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import PurePath
from typing import TYPE_CHECKING

from docreader import extraction_groups, numwords, pipeline
from docreader import table_query as tq
from docreader.answer_check import AnswerOutcome, ClaimStatus
from docreader.checks import CHECKS_VERSION, CellState, FieldStatus, reason_text
from docreader.fields import Result
from docreader.fields import spec as field_spec
from docreader.pdfpages import KIND_LABELS
from docreader.quality import FLAG_NAMES, FLAG_ORDER
from docreader.stages import STAGES, Stage, State

if TYPE_CHECKING:
    from docreader.answer import Answer
    from docreader.answer_check import CheckedClaim, ShownPassage
    from docreader.check_queue import CheckLoadReport, QueueBuilt
    from docreader.checks import CheckReport, CheckSummary
    from docreader.checks_eval import CheckReportRecord
    from docreader.clauseview import ClauseView, Outline, OutlineRecord
    from docreader.decisions import UndoResult
    from docreader.extraction import ExtractedDocument, ExtractRun
    from docreader.fieldview import FieldStatusView, FieldsView, FieldView
    from docreader.indexing import IndexedDocument, IndexRun
    from docreader.parsing import ParsedDocument, ParseRun
    from docreader.passageview import PassageView
    from docreader.routing import RouteDecision
    from docreader.search import Hit, SearchResult
    from docreader.stages import StageDoc, StageRun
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
    return numwords.decimal_comma(seconds, 1) + " с"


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
    return numwords.decimal_comma(share * 100, 1) + "%"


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

STATE_LABELS: dict[str, str] = {
    State.PENDING: "ожидает",
    State.DONE: "готово",
    State.NEEDS_REVIEW: "требует просмотра",
    State.FAILED: "ошибка",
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
    return numwords.decimal_comma(value, 2)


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


def _documents_word(count: int) -> str:
    return numwords.plural(count, "документ", "документа", "документов")


def render_read_text(result: dict) -> str:
    documents = result["documents"]
    count = len(documents)
    lines = [f"Чтение, запуск {result['run_id']}: {count} {_documents_word(count)}"]
    for doc in documents:
        line = (
            f"{doc['id']}  {doc['pages']:>2} стр.  "
            f"{STATE_LABELS.get(doc['state'], doc['state'])}"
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
                STATE_LABELS.get(doc["state"], doc["state"]),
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
    return numwords.plural(count, "скан", "скана", "сканов")


def _decimal(value: float) -> str:
    """One decimal place with a decimal comma: 3.8 → «3,8»."""
    return numwords.decimal_comma(value, 1)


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
    return numwords.plural(count, "страница", "страницы", "страниц")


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


def counted(n: int, one: str, few: str, many: str) -> str:
    """«N слово» with the Russian form of the word for N."""
    return f"{n} {numwords.plural(n, one, few, many)}"


def aligned(rows: list[list[str]], left_columns: tuple[int, ...]) -> str:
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
    return aligned(_recognition_rows(report), _RECOGNITION_LEFT_COLUMNS)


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


_PARSE_STATE_WIDTH = 17
_PARSE_FAILED_WORD = "ошибка"


def _page_text(page: int | None) -> str:
    return "—" if page is None else str(page)


def _parse_document_line(doc: ParsedDocument) -> str:
    if doc.state == State.FAILED:
        line = f"{doc.document_id}  {_PARSE_FAILED_WORD:<{_PARSE_STATE_WIDTH}}  "
        return line + doc.reason if doc.reason else line.rstrip()
    word = STATE_LABELS.get(doc.state, doc.state)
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
_EXTRACT_STATE_WIDTH = 17
_EXTRACT_FAILED_WORD = "ошибка"


def _field_labels(names: list[str]) -> str:
    return ", ".join(field_spec(name).label for name in names)


def _extract_document_line(doc: ExtractedDocument) -> str:
    if doc.state == State.FAILED:
        line = f"{doc.document_id}  {_EXTRACT_FAILED_WORD:<{_EXTRACT_STATE_WIDTH}}  "
        return line + doc.reason if doc.reason else line.rstrip()
    word = STATE_LABELS.get(doc.state, doc.state)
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
    group_prompts = "".join(
        f", подсказка {group.prompt_label} {result.group_prompt_versions[group.key]}"
        for group in extraction_groups.GROUPS
        if group.key in result.group_prompt_versions
    )
    details = (
        f"запуск {result.run_id}, модель {result.model}, "
        f"подсказка {result.prompt_version}{group_prompts}"
    )
    return _run_text(result, _extract_document_line, total, details)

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
    state_word = STATE_LABELS.get(outline.state, outline.state)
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
        line += " — " + "; ".join(reason_text(r) for r in status.reasons)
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
    state_word = STATE_LABELS.get(view.state, view.state)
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
    word = STATE_LABELS.get(doc.state, doc.state)
    prefix = f"{doc.document_id}  {word:<{_EXTRACT_STATE_WIDTH}}  "
    if doc.state == State.FAILED:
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
    seconds = numwords.decimal_comma(result.seconds, 1)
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
    seconds = numwords.decimal_comma(answer.seconds, 1)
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


_LOAD_DECISION_WORDS = {
    "confirm": "подтверждено",
    "correct": "исправлено",
    "absent": "в договоре нет",
}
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
    parts = ", ".join(f"{_LOAD_DECISION_WORDS[k]} {n}" for k, n in report.accepted.items())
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
    seconds = numwords.decimal_comma(answer.seconds, 1)
    tail = f"повторов {int(answer.retried)}; {seconds} с"
    result = answer.result
    if answer.outcome.value == "answered" and result is not None:
        count = counted(result.count, "договор", "договора", "договоров")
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
        count = counted(event.documents, "документ", "документа", "документов")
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
    parts.append(counted(len(result.documents), "документ", "документа", "документов"))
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
