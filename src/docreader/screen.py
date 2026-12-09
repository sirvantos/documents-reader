"""The analyst's web screen on Gradio (feature 12a, research R-1–R-5).

This is the only module that imports Gradio, and it does so inside its functions: the
environment of research R-2 must be set before the first `import gradio` (Gradio and its
`huggingface_hub` read it at import time), and other commands must not pay for the import.

Privacy guards (principle I; FR-001, FR-003, FR-011):

- the server listens on `HOST` only; there is no setting or parameter for the address;
- `launch_local` is the only place that calls `launch`, with every parameter whose default
  could open something (share link, monitoring endpoint, MCP server, Node SSR server, PWA,
  run history) pinned off;
- analytics, version checks and Hugging Face telemetry are switched off by environment
  variables set unconditionally (an outside value must not turn them back on);
- Gradio's copies of served files go to a per-port folder inside the data folder, cleared
  at start and stop.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import socket
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

import psycopg

from docreader import (
    answer,
    asking,
    catalog,
    check_queue,
    db,
    decisions,
    docview,
    fieldview,
    pageview,
    pipeline,
    processview,
    questionview,
    registry,
    render,
    routeview,
    routing,
    screenjob,
    screenview,
    table_answer,
)
from docreader.checks import DecisionKind
from docreader.config import Settings, inside_data_dir
from docreader.errors import DocreaderError, UserError
from docreader.ids import parse_document_id

HOST = "127.0.0.1"

# research R-2: set before `import gradio`, overriding whatever the environment had
_SAFE_ENV = {
    "GRADIO_ANALYTICS_ENABLED": "False",
    "HF_HUB_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "GRADIO_SHARE": "False",
    "GRADIO_SERVER_NAME": HOST,
    "GRADIO_MCP_SERVER": "False",
    "GRADIO_SSR_MODE": "False",
}

# loggers whose request lines would carry page addresses with ids (FR-011)
_QUIET_LOGGERS = ("uvicorn", "uvicorn.access", "uvicorn.error", "httpx", "gradio")


class _Launchable(Protocol):
    def launch(self, *args: Any, **kwargs: Any) -> Any: ...


def uploads_root(settings: Settings) -> Path:
    """The folder of every port's temp folder: browser uploads live only under it (F-005)."""
    return settings.data_dir / "screen" / "tmp"


def screen_temp_dir(settings: Settings, port: int) -> Path:
    """Gradio's folder for copies of served files: inside the data folder, one per port."""
    return uploads_root(settings) / str(port)


def clear_temp_dir(settings: Settings, port: int) -> None:
    """Empty this port's temp folder (create it if missing); other ports' are untouched."""
    path = screen_temp_dir(settings, port)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def prepare_environment(settings: Settings, port: int) -> None:
    """Set the environment of research R-2; call before the first `import gradio`."""
    for name, value in _SAFE_ENV.items():
        os.environ[name] = value
    os.environ["GRADIO_TEMP_DIR"] = str(screen_temp_dir(settings, port))
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def port_free(port: int) -> bool:
    """True when `HOST:port` can be bound now (checked before Gradio, research R-3)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # as the server does: a port in TIME_WAIT after a stop is free, a listening one is not
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((HOST, port))
        except OSError:
            return False
    return True


# A screen handler waits at most this long for a row a command holds (F-048), then says so
SCREEN_LOCK_TIMEOUT_MS = 5000
SCREEN_BUSY = "Данные сейчас меняет другая команда — повторите через несколько секунд"


@contextlib.contextmanager
def screen_connection(settings: Settings) -> Iterator[psycopg.Connection]:
    """A database connection of one screen handler: lock waits are bounded, a wait that runs
    out becomes `UserError(SCREEN_BUSY)` (the handlers show DocreaderError texts)."""
    conn = db.connect(settings, lock_timeout_ms=SCREEN_LOCK_TIMEOUT_MS)
    try:
        yield conn
    except psycopg.errors.LockNotAvailable:
        raise UserError(SCREEN_BUSY) from None
    finally:
        conn.close()


SERVED_HOSTS = (HOST, "localhost")  # the `Host` names the screen answers to (any port)


def launch_local(app: _Launchable, port: int, *, theme: Any = None) -> Any:
    """Start `app` on `HOST:port` without blocking; the only call of `launch` in the project.

    `theme` is passed through (Gradio 6 takes it in `launch`); there is no address parameter.
    The page head is always `REVIEW_KEYS_JS` (the keys of the queue tab, no external link).
    Only `Host: 127.0.0.1` or `localhost` is served (F-014): Gradio checks the `Origin` only
    against a local `Host`, so a page whose name is made to resolve to 127.0.0.1 (DNS
    rebinding) would otherwise be same-origin and could read the screen and write decisions.
    """
    from starlette.middleware import Middleware
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    return app.launch(
        app_kwargs={
            "middleware": [Middleware(TrustedHostMiddleware, allowed_hosts=list(SERVED_HOSTS))]
        },
        theme=theme,
        head=REVIEW_KEYS_JS,
        server_name=HOST,
        server_port=port,
        share=False,
        auth=None,
        quiet=True,
        inbrowser=False,  # the `ui` command opens the browser itself (--open)
        prevent_thread_lock=True,
        footer_links=[],
        mcp_server=False,
        ssr_mode=False,
        pwa=False,
        enable_monitoring=False,
        run_history=False,
        strict_cors=True,
        show_error=False,
    )


def load_page_state(settings: Settings) -> tuple[dict[str, str], bool]:
    """Area texts and whether the question input is active, from one services check."""
    areas, services_ok = page_state(settings)
    return areas, services_ok and not processing(settings)


def page_state(settings: Settings) -> tuple[dict[str, str], bool]:
    """Area texts and whether the services let the questions ask (processing aside)."""
    areas = ("questions", "documents", "fields", "queue", "page")
    try:
        with screen_connection(settings) as conn:
            count = len(registry.list_documents(conn))
        statuses = screenview.service_statuses(settings)
    except DocreaderError as exc:  # the database went away after the start
        return {area: str(exc) for area in areas}, False
    view = screenview.build_screen_view(count, statuses)
    return {a.area: a.message for a in view.areas}, screenview.questions_ready(statuses)


def load_page(settings: Settings) -> dict[str, str]:
    """Text of every area, computed on each page load (FR-005, FR-006, FR-013)."""
    return load_page_state(settings)[0]


def questions_available(settings: Settings) -> bool:
    """Whether the question field and button may be active now (research R-6).

    Closed while the screen processes documents (feature 12g, FR-014, research R-7).
    """
    if processing(settings):
        return False
    try:
        return screenview.questions_ready(screenview.service_statuses(settings))
    except DocreaderError:
        return False


# --- the page view area (feature 12b; contracts/page-view.md «Область на экране») ---
#
# Plain functions, without Gradio: `run` only maps their `PageArea` onto the components.
# They print and log nothing (12a FR-011): the notes go to the page, not to the terminal.


@dataclass(frozen=True)
class PageAreaState:
    """What the area shows now: the request it was opened with and the shown page."""

    request: pageview.PageRequest
    shown: int | None
    page_count: int | None
    parts: int
    places: int


@dataclass(frozen=True)
class PageArea:
    """What the area shows after an action."""

    image: str | None
    notes: str
    state: PageAreaState | None
    page: int | None
    next_part: bool
    next_place: bool


PAGES_FOLDER = "pages"


def page_images_dir(settings: Settings, port: int) -> Path:
    """Page images of the view: inside the screen's temp folder, cleared at start and stop."""
    return screen_temp_dir(settings, port) / PAGES_FOLDER


def _kept(state: PageAreaState | None, message: str) -> PageArea:
    """An error: say why and leave what is shown as it was (12a FR-012)."""
    return PageArea(
        None, message, state, state.shown if state else None,
        bool(state and state.parts > 1), bool(state and state.places > 1),
    )


def _open_area(
    settings: Settings, port: int, request: pageview.PageRequest, state: PageAreaState | None
) -> PageArea:
    try:
        with screen_connection(settings) as conn:
            view = pageview.open_view(
                conn, settings, request, image_dir=page_images_dir(settings, port)
            )
    except DocreaderError as exc:
        return _kept(state, str(exc))
    lines = [n.text for n in view.notes]
    if view.page is not None and view.page_count:
        lines.append(f"страница {view.page} из {view.page_count}")
    return PageArea(
        str(view.image) if view.image is not None else None,
        "\n\n".join(lines),
        PageAreaState(request, view.page, view.page_count, view.parts, view.places),
        view.page,
        view.parts > 1,
        view.places > 1,
    )


def page_show(
    settings: Settings,
    port: int,
    document: str,
    quote: str,
    page: float | None,
    state: PageAreaState | None,
) -> PageArea:
    """«Показать»: with a quote — the page where it starts, without — the page asked or 1."""
    try:
        quote_input = pageview.parse_quote_input(quote or "")
        number = int(page) if page else None
        same = state is not None and state.request.document_id == (document or "").strip()
        request = pageview.PageRequest(
            document_id=document or "",
            page=None if quote_input is not None else number,
            open_page=state.shown if same and state is not None else None,
            quote=quote_input,
        )
    except DocreaderError as exc:
        return _kept(state, str(exc))
    except ValueError:
        return _kept(state, "Номер страницы — целое число от 1")
    return _open_area(settings, port, request, state)


def page_next_part(settings: Settings, port: int, state: PageAreaState | None) -> PageArea:
    """«Следующая часть»: the next page of a quote on several pages, round to the first."""
    if state is None or state.parts < 2:
        return _kept(state, "У открытой цитаты одна часть")
    part = state.request.part % state.parts + 1
    return _open_area(settings, port, replace(state.request, part=part, page=None), state)


def page_next_place(settings: Settings, port: int, state: PageAreaState | None) -> PageArea:
    """«Следующее место»: the next place of a quote found in several, round to the first."""
    if state is None or state.places < 2:
        return _kept(state, "Цитата найдена в одном месте")
    place = state.request.place % state.places + 1
    return _open_area(
        settings, port, replace(state.request, place=place, part=1, page=None), state
    )


def page_step(
    settings: Settings, port: int, state: PageAreaState | None, delta: int
) -> PageArea:
    """«◀» (-1) and «▶» (+1): the neighbour page; the quote stays, its lines stay lit."""
    if state is None:
        return _kept(None, "Сначала откройте документ")
    target = (state.shown or 1) + delta
    if target < 1:
        request = replace(state.request, page=state.shown, open_page=state.shown)
        result = _open_area(settings, port, request, state)
        text = pageview.out_of_range_text(state.page_count or 0, target)
        notes = f"{result.notes}\n\n{text}" if result.notes else text
        return replace(result, notes=notes)
    request = replace(state.request, page=target, open_page=state.shown)
    return _open_area(settings, port, request, state)


def page_go(
    settings: Settings, port: int, state: PageAreaState | None, number: float | None
) -> PageArea:
    """Enter in «Страница»: that page; empty — back to the request's own page."""
    if state is None:
        return _kept(None, "Сначала откройте документ")
    if number and int(number) < 1:
        return _kept(state, "Номер страницы — целое число от 1")
    page = int(number) if number else None
    request = replace(state.request, page=page, open_page=state.shown)
    return _open_area(settings, port, request, state)


# --- the question window (feature 12c; contracts/question-window.md) ---

# One model, one request (research R-5): held for the whole `answer.ask`, across all tabs
# and sessions; Gradio's queue (`concurrency_id="model"`) makes the others wait visibly.
_MODEL_LOCK = threading.Lock()


@dataclass(frozen=True, eq=False)
class QuestionEntry:
    """One asked question with its route, answer and what the answer was built on.

    Exactly one of `answer` (text route) and `table` (table route) is set. `shas` are the
    text sums of the shown documents (text route); `fingerprint` is the digest of the
    table's rows (table route, research R-6).

    `eq=False`: an entry is compared and hashed by identity. Gradio hashes `gr.State`
    after every event (`utils.deep_hash`); the generated hash of a frozen dataclass would
    hash its list and dict fields and fail (quickstart Б1, 2026-12-01).
    """

    question: str
    document_id: str | None
    route: routing.RouteDecision
    notes: list[str]
    answer: answer.Answer | None
    table: table_answer.TableAnswer | None
    shas: dict[str, str]
    fingerprint: str | None
    warnings: list[str]


@dataclass(frozen=True)
class QuestionArea:
    """The history after an action (newest first) and the status line under the button."""

    history: list[QuestionEntry]
    status: str
    ok: bool


def _text_sums(conn: Any, document_ids: list[str]) -> dict[str, str]:
    if not document_ids:
        return {}
    rows = conn.execute(
        "SELECT document_id, text_sha256 FROM document_text WHERE document_id = ANY(%s)",
        (document_ids,),
    ).fetchall()
    return {row[0]: row[1] for row in rows}


_ROUTE_CHOICES = {"авто": "auto", "таблица": "table", "текст": "text"}
_EMPTY_QUESTION = "Пустой вопрос — введите вопрос о договорах"
STALE = (
    "Ответ получен по прежним данным (значения, решения или проверки изменились) — "
    "выполните вопрос заново"
)


def question_ask(
    settings: Settings, question: str, document: str | None, route: str,
    history: list[QuestionEntry] | None,
) -> QuestionArea:
    """«Спросить»: the routed answer of `ask_routed`, put first; an error keeps the history.

    `route` is "auto" (the cue rules) or "table"/"text" chosen by hand.
    """
    kept = list(history or [])
    if processing(settings):  # the language model is busy with the stages (FR-014)
        return QuestionArea(kept, screenview.PROCESSING_QUESTIONS, ok=False)
    if not question.strip():
        return QuestionArea(kept, _EMPTY_QUESTION, ok=False)
    document_id = (document or "").strip() or None
    refusal = asking.manual_refusal(route, document_id)
    if refusal is not None:
        return QuestionArea(kept, refusal, ok=False)
    manual = None if route == "auto" else route
    try:
        with screen_connection(settings) as conn:
            with _MODEL_LOCK:
                routed = asking.ask_routed(
                    conn, settings, question, document_id, route=manual
                )
            shas: dict[str, str] = {}
            fingerprint: str | None = None
            if routed.text is not None:
                shas = _text_sums(conn, sorted({p.document_id for p in routed.text.shown}))
                status = render.answer_head(routed.text)
            elif routed.table is not None:
                fingerprint = asking.table_fingerprint(conn, settings)
                status = render.table_head(routed.table)
            else:  # ask_routed always sets one of the two
                raise AssertionError("routed answer without text or table")
    except DocreaderError as exc:
        return QuestionArea(kept, str(exc), ok=False)
    warnings = (
        [routeview.SCREEN_COUNTING]
        if manual == "text" and routing.counting_cue(question) is not None
        else []
    )
    entry = QuestionEntry(
        question, document_id, routed.decision, routed.notes, routed.text, routed.table,
        shas, fingerprint, warnings,
    )
    return QuestionArea([entry, *kept], status, ok=True)


def question_rerun(
    settings: Settings, entry: QuestionEntry, history: list[QuestionEntry] | None
) -> QuestionArea:
    """The button of the other route: the same question and «Договор» by the other route.

    Goes through `question_ask`, so the refusal of a table answer with a filled «Договор»
    (FR-013) applies; the old entries stay the same objects.
    """
    other = "text" if entry.route.route == "table" else "table"
    return question_ask(settings, entry.question, entry.document_id or "", other, history)


def question_views(
    settings: Settings, history: list[QuestionEntry] | None
) -> list[tuple[routeview.RouteLineView, questionview.AnswerView | routeview.TableView]]:
    """The route line and body of each entry; text sums and the table digest are compared
    with the current ones (R-7, R-6)."""
    if not history:
        return []
    documents = sorted({d for e in history for d in e.shas})
    has_table = any(e.table is not None for e in history)
    fingerprint: str | None = None
    registry_ids: set[str] = set()
    with screen_connection(settings) as conn:
        current = _text_sums(conn, documents)
        if has_table:
            fingerprint = asking.table_fingerprint(conn, settings)
            registry_ids = set(registry.document_ids(conn))
    views: list[tuple[routeview.RouteLineView, questionview.AnswerView | routeview.TableView]]
    views = []
    for e in history:
        route_view = routeview.build_route_view(e.route, e.notes, e.warnings)
        body: questionview.AnswerView | routeview.TableView
        if e.table is not None:
            result = e.table.result
            ids = {item.row.document_id for item in result.rows} if result is not None else set()
            body = routeview.build_table_view(
                e.table, settings.table.list_rows,
                removed=frozenset(ids - registry_ids),
                stale=STALE if fingerprint != e.fingerprint else None,
            )
        elif e.answer is not None:
            body = questionview.mark_entry(
                questionview.build_answer_view(e.answer, e.shas), e.shas, current
            )
        else:  # an entry holds one of the two
            raise AssertionError("entry without text or table answer")
        views.append((route_view, body))
    return views


def link_fields(link: questionview.Link) -> tuple[str, str]:
    """What «Документ» and «Цитата» show after a button: the document and `#start-end`."""
    return link.document_id, f"#{link.start}-{link.end}"


def page_open_link(
    settings: Settings, port: int, link: questionview.Link, state: PageAreaState | None
) -> PageArea:
    """A button of the answer: the page of the link with its range lit."""
    try:
        same = state is not None and state.request.document_id == link.document_id
        request = pageview.PageRequest(
            document_id=link.document_id,
            quote=pageview.QuoteInput(
                start=link.start, end=link.end, text_sha256=link.text_sha256
            ),
            open_page=state.shown if same and state is not None else None,
        )
    except (DocreaderError, ValueError) as exc:
        return _kept(state, str(exc))
    return _open_area(settings, port, request, state)


# --- the «Документы» tab (feature 12d; contracts/documents-tab.md) ---


@dataclass(frozen=True)
class DocumentArea:
    """What opening a document shows: its field table and its first page."""

    fields: docview.FieldsTable
    page: PageArea
    details: docview.DetailsView


def document_open(
    settings: Settings, port: int, document_id: str, state: PageAreaState | None
) -> DocumentArea:
    """Open a document: the field table as `fields` gives it, and the first page (no quote).

    An unknown document raises its `DocreaderError`; a document without fields gives a
    table whose `message` is the reason. Prints, logs and writes nothing.
    """
    seq = parse_document_id(document_id)
    with screen_connection(settings) as conn:
        table = _fields_table(conn, settings, seq, document_id)
        shown = registry.show_document(conn, settings, seq)
        row = registry.find_document(conn, seq)
    if row is None:  # show_document raised for an unknown one: only a vanished row gets here
        raise RuntimeError(f"document {document_id} disappeared while it was opened")
    try:
        copy = pageview.copy_state(settings, row)
    except UserError:  # the stored path leads out of the folder of copies (F-007)
        copy = "missing"  # not opened there: for the screen the copy is not where it belongs
    details = docview.build_details(shown, copy)
    return DocumentArea(
        table, page_show(settings, port, document_id, "", None, state), details
    )


def _fields_table(
    conn: Any, settings: Settings, seq: int, document_id: str
) -> docview.FieldsTable:
    """The 12d field table of one document (raises for an unknown document)."""
    view: fieldview.FieldsView | DocreaderError
    try:
        view = fieldview.load_fields(conn, seq)
    except DocreaderError as exc:
        if registry.find_document(conn, seq) is None:
            raise
        view = exc
    statuses = fieldview.load_statuses(conn, settings, document_id)
    return docview.build_fields_table(document_id, view, statuses)


def field_link(settings: Settings, document_id: str, field: str) -> questionview.Link | None:
    """The «Открыть» link of one field's row in the field table, or None without a quote."""
    seq = parse_document_id(document_id)
    with screen_connection(settings) as conn:
        table = _fields_table(conn, settings, seq, document_id)
    for group in table.groups:
        for row in group.rows:
            if row.field == field:
                return row.link
    return None


@dataclass(frozen=True)
class CellOpen:
    """What a click on a cell of a table answer opens (feature 12f, research R-5)."""

    kind: str  # document | page | removed | none
    document_id: str | None
    area: DocumentArea | None
    page: PageArea | None
    note: str


def answer_cell_open(
    settings: Settings, port: int, row_value: Sequence[object] | None, column: str,
    state: PageAreaState | None,
) -> CellOpen:
    """The rule of a click in a table answer: the value's page, the contract, or nothing."""
    target = routeview.cell_target(row_value, column)
    if target is None:
        return CellOpen("none", None, None, None, "")
    doc, field = target
    with screen_connection(settings) as conn:
        known = registry.find_document(conn, parse_document_id(doc)) is not None
    if not known:
        return CellOpen("removed", doc, None, None, f"Договор {doc} удалён из реестра")
    link = field_link(settings, doc, field) if field is not None else None
    if link is not None:
        return CellOpen("page", doc, None, page_open_link(settings, port, link, state), "")
    return CellOpen("document", doc, document_open(settings, port, doc, state), None, "")


# --- decisions in the field table (feature 12e; contracts/review.md §2) ---

_BUTTONS = (
    ("confirm", "Подтвердить"),
    ("correct", "Исправить"),
    ("absent", "В договоре нет"),
    ("undo", "Отменить решение"),
)
_DB_DOWN = (
    "Не удалось сохранить решение: база данных недоступна — "
    "проверьте, что PostgreSQL запущен, и повторите"
)


@dataclass(frozen=True)
class FieldDecision:
    """The outcome of a decision: a note, a refusal to show by the input, the table now."""

    message: str
    error: str
    table: docview.FieldsTable


def decision_buttons(row: docview.FieldRow) -> tuple[tuple[str, str], ...]:
    """The (action, label) buttons of a row: only its open actions, in the fixed order."""
    return tuple((a, label) for a, label in _BUTTONS if a in row.actions)


def _decision_words(action: str, stored_text: str | None) -> str:
    if action == "confirm":
        return "подтверждено"
    if action == "absent":
        return "в договоре нет"
    return f"исправлено на «{stored_text}»"


def field_decide(
    settings: Settings, port: int, shown: decisions.Shown, action: str, text: str, clause: str
) -> FieldDecision:
    """Store (or undo) the analyst's decision on one field and give the table read again.

    A refused correction gives `error` and writes nothing; a conflict, an unknown document
    or stale checks give a `message`; a database failure gives a fixed Russian `error`.
    Prints and logs nothing.
    """
    doc, field = shown.document_id, shown.field
    label = catalog.field(field).label
    message = error = ""
    try:
        with screen_connection(settings) as conn:
            if action == "undo":
                decisions.undo(conn, settings, doc, field, shown)
                message = f"Решение отменено: {label}"
            else:
                if action == "correct":
                    decision = decisions.typed_decision(conn, doc, field, text, clause or None)
                else:
                    decision = decisions.Decision(DecisionKind(action), None, None, None)
                decisions.decide(conn, settings, shown, decision)
                message = f"Сохранено: {label} — {_decision_words(action, decision.value_text)}"
    except decisions.Conflict as exc:
        message = str(exc)
    except decisions.DecisionRejected as exc:
        error = str(exc)
    except DocreaderError as exc:
        message = str(exc)
    except psycopg.Error:
        error = _DB_DOWN
    try:
        table = document_open(settings, port, doc, None).fields
    except DocreaderError as exc:
        table = docview.FieldsTable(doc, "", (), str(exc), "")
        message = message or str(exc)
    except psycopg.Error:
        table = docview.FieldsTable(doc, "", (), _DB_DOWN, "")
        error = error or _DB_DOWN
    return FieldDecision(message, error, table)


# --- the «Очередь» tab (feature 12e; contracts/review.md §3) ---

_KEY_BUTTONS = {
    "Digit1": "review-confirm", "Numpad1": "review-confirm",
    "Digit3": "review-correct", "Numpad3": "review-correct",
    "Digit4": "review-absent", "Numpad4": "review-absent",
    "Digit0": "review-skip", "Numpad0": "review-skip",
}
REVIEW_KEYS_JS = (
    "<script>\n"
    "document.addEventListener('keydown', function (ev) {\n"
    "  const buttons = {"
    + ", ".join(f"'{code}': '{elem}'" for code, elem in _KEY_BUTTONS.items())
    + "};\n"
    "  const elem = buttons[ev.code];\n"
    "  if (!elem) { return; }\n"
    "  if (ev.ctrlKey || ev.altKey || ev.metaKey) { return; }\n"
    "  const tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : '';\n"
    "  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') { return; }\n"
    "  const holder = document.getElementById(elem);\n"
    "  if (!holder) { return; }\n"
    "  const button = holder.tagName === 'BUTTON' ? holder : holder.querySelector('button');\n"
    "  if (!button || button.offsetParent === null) { return; }\n"
    "  ev.preventDefault();\n"
    "  button.click();\n"
    "});\n"
    "</script>"
)
_EMPTY_QUEUE = "Значений для просмотра нет"
_KIND_WORDS = {"confirm": "подтверждено", "absent": "в договоре нет", "correct": "исправлено"}


def next_card(keys: Sequence[str], current: str | None, skipped: frozenset[str]) -> str | None:
    """The card to open after `current`: the next one not skipped, wrapping to the start.

    When `current` is not in the queue (decided, removed) the first card not skipped opens.
    `None` when every card left is skipped or none is left. The current card itself comes
    back last, when it is the only one not skipped.
    """
    order = list(keys)
    if current is not None and current in order:
        at = order.index(current) + 1
        order = order[at:] + order[:at]
    return next((key for key in order if key not in skipped), None)


@dataclass(frozen=True)
class QueueState:
    """What the tab keeps between actions: the open card, the skipped ones, its field as shown."""

    current: str | None
    skipped: frozenset[str]
    shown: decisions.Shown | None


@dataclass(frozen=True)
class QueueView:
    """The tab after an action: the card in words, its buttons and its page."""

    state: QueueState
    remaining: int
    skipped: int
    message: str
    error: str
    head: str
    status: str
    value: str
    reasons: str
    warning: str
    quote: str
    actions: tuple[str, ...]
    page: PageArea | None
    restart: bool


_NO_CARD = QueueState(None, frozenset(), None)


def _value_line(system: dict[str, Any]) -> str:
    if system["result"] == "found":
        return (
            f"Значение системы: {system['normalized']}"
            f" (как в тексте: «{render.one_line(system['value'] or '')}»)"
        )
    if system["result"] == "rejected":
        if not system["value"]:  # the model proposed nothing (the words of the queue page)
            return "Значения нет ни у модели, ни у правил."
        return f"Предложение модели (не подтверждено): {system['value']}"
    return "Значение системы: не найдено"


def _changed_warning(decision: dict[str, Any] | None) -> str:
    if decision is None:
        return ""
    words = _KIND_WORDS.get(decision["kind"], decision["kind"])
    if decision["kind"] == "correct":
        words = f"{words} — {decision['value']}"
    return f"⚠ Значение системы изменилось после решения (прежнее решение: {words})"


def _card_page(settings: Settings, port: int, card: dict[str, Any]) -> PageArea | None:
    """The page of a found value opened on its quote; None for any other card."""
    start, end = card["quote_start"], card["quote_end"]
    if card["system"]["result"] != "found" or start is None or end is None or end <= start:
        return None
    link = questionview.Link(
        card["document_id"], start, end, card["text_sha256"] or None, "цитата"
    )
    return page_open_link(settings, port, link, None)


def _empty_view(skipped: frozenset[str], remaining: int, message: str) -> QueueView:
    """No card to open: the queue is empty, or only skipped cards are left."""
    only_skipped = remaining > 0
    tail = f"Остались только пропущенные: {remaining}" if only_skipped else _EMPTY_QUEUE
    return QueueView(
        QueueState(None, skipped, None), remaining, len(skipped), f"{message} {tail}".strip(),
        "", "", "", "", "", "", "", (), None, only_skipped,
    )


def _queue_show(
    conn: psycopg.Connection, settings: Settings, port: int, cards: list[dict[str, Any]],
    current: str | None, skipped: frozenset[str], message: str,
) -> QueueView:
    """Open `current` (None: nothing left to show) of the cards just read."""
    skipped = skipped & {c["key"] for c in cards}
    card = next((c for c in cards if c["key"] == current), None)
    if card is None:
        return _empty_view(skipped, len(cards), message)
    doc, field = card["document_id"], card["field"]
    try:
        shown: decisions.Shown | None = decisions.current(conn, settings, doc, field)
    except DocreaderError as exc:  # the checks went stale or the document is gone meanwhile
        shown = None
        message = f"{message} {exc}".strip()
    system = card["system"]
    allowed = decisions.allowed_actions(
        card["status"], system["result"],
        decision=None if card["decision"] is None else card["decision"]["kind"], stale=False,
    )
    open_actions = [a for a in ("confirm", "correct", "absent") if decisions.Action(a) in allowed]
    actions = (*open_actions, "skip")
    changed = "system_changed" in card["flags"]
    return QueueView(
        state=QueueState(card["key"], skipped, shown),
        remaining=len(cards), skipped=len(skipped), message=message, error="",
        head=f"{doc} · {catalog.field(field).label}",
        status=render.status_word(card["status"]),
        value=_value_line(system),
        reasons="; ".join(card["reasons"]),
        warning=_changed_warning(card["decision"]) if changed else "",
        quote=render.one_line(system["quote"]) if system["quote"] else "",
        actions=actions,
        page=_card_page(settings, port, card),
        restart=False,
    )


def _queue_failed(state: QueueState | None, text: str) -> QueueView:
    """The queue could not be read or written: say why, keep the state."""
    kept = state or _NO_CARD
    return QueueView(
        kept, 0, len(kept.skipped), "", text, "", "", "", "", "", "", (), None, False
    )


def queue_view(settings: Settings, port: int, state: QueueState | None) -> QueueView:
    """The queue read now; the open card stays while it is still in the queue.

    Prints, logs and writes nothing.
    """
    kept = state or _NO_CARD
    try:
        with screen_connection(settings) as conn:
            cards = check_queue.queue_cards(conn, settings)
            keys = [c["key"] for c in cards]
            current = kept.current
            if current not in keys:
                current = next_card(keys, current, kept.skipped)
            return _queue_show(conn, settings, port, cards, current, kept.skipped, "")
    except DocreaderError as exc:
        return _queue_failed(state, str(exc))
    except psycopg.Error:
        return _queue_failed(state, _DB_DOWN)


def queue_restart(settings: Settings, port: int, state: QueueState | None) -> QueueView:
    """Forget the skipped cards and open the first one."""
    return queue_view(settings, port, _NO_CARD)


def _store(
    conn: psycopg.Connection, settings: Settings, shown: decisions.Shown | None, action: str,
    text: str, clause: str,
) -> tuple[str, str, bool]:
    """Store one decision of the open card: (message, error, conflict).

    An error means nothing is stored and the card stays; a conflict says the field changed.
    """
    if shown is None:
        return decisions.CONFLICT_MESSAGE, "", True
    doc, field = shown.document_id, shown.field
    try:
        if action == "correct":
            decision = decisions.typed_decision(conn, doc, field, text, clause or None)
        else:
            decision = decisions.Decision(DecisionKind(action), None, None, None)
        decisions.decide(conn, settings, shown, decision)
    except decisions.Conflict as exc:
        return str(exc), "", True
    except decisions.DecisionRejected as exc:
        return "", str(exc), False
    except DocreaderError as exc:  # the document was removed meanwhile
        return str(exc), "", False
    label = catalog.field(field).label
    return f"Сохранено: {label} — {_decision_words(action, decision.value_text)}", "", False


def queue_decide(
    settings: Settings, port: int, state: QueueState, action: str, text: str, clause: str
) -> QueueView:
    """Skip the open card or store the decision on it, then open the next card.

    A refused correction gives `error` and keeps the card and the state; a conflict says so
    and opens the first card of the queue as it is now; a removed document says so and opens
    the next card. Prints and logs nothing.
    """
    current = state.current
    if current is None:
        return queue_view(settings, port, state)
    skipped = state.skipped
    message = ""
    first = False
    try:
        with screen_connection(settings) as conn:
            if action == "skip":
                skipped = skipped | {current}
            else:
                message, error, first = _store(conn, settings, state.shown, action, text, clause)
                if error:
                    return replace(queue_view(settings, port, state), error=error)
            cards = check_queue.queue_cards(conn, settings)
            keys = [c["key"] for c in cards]
            after = next_card(keys, None if first else current, skipped)
            return _queue_show(conn, settings, port, cards, after, skipped, message)
    except DocreaderError as exc:
        return _queue_failed(state, str(exc))
    except psycopg.Error:
        return _queue_failed(state, _DB_DOWN)


def page_open_number(
    settings: Settings, port: int, document_id: str, page: int, state: PageAreaState | None
) -> PageArea:
    """A row of the pages table: that page of the document, no quote."""
    return page_show(settings, port, document_id, "", page, state)


def documents_load(settings: Settings) -> tuple[docview.DocListRow, ...]:
    """The rows of the list: registry documents with their party cells and stage words."""
    with screen_connection(settings) as conn:
        return docview.build_rows(
            registry.list_documents(conn), table_answer.load_rows(conn, settings)
        )


_JOBS: dict[tuple[Path, str], screenjob.ProcessJob] = {}
_JOBS_LOCK = threading.Lock()
NOTHING_CHOSEN = "Выберите папку или PDF-файлы"
NO_IDS = "Укажите ID документов, например D-0002"
NOT_UPLOADED = "Файлы не из загрузки экрана не принимаются — выберите их заново"


def process_job(settings: Settings) -> screenjob.ProcessJob:
    """The one processing job of this data set (feature 12g)."""
    key = (settings.data_dir, settings.database_url)
    with _JOBS_LOCK:
        job = _JOBS.get(key)
        if job is None:
            job = _JOBS[key] = screenjob.ProcessJob(settings)
        return job


@dataclass(frozen=True)
class IntakeStep:
    """The result of a start button: the refusal text ("" when started) and the view."""

    message: str
    view: processview.JobView


@dataclass(frozen=True)
class IntakeTick:
    """The result of a timer tick: the view, the version seen, whether the list is stale."""

    view: processview.JobView
    version: int
    refresh: bool


def chosen_uploads(settings: Settings, *groups: Sequence[str] | None) -> list[Path]:
    """The files chosen in the browser, each once, resolved inside the upload folders.

    The paths come from the browser. Gradio puts each upload in a folder of its own,
    `<port>/<hash>/<name>` under `uploads_root` (a folder upload keeps its subfolders below
    `<hash>`); anything else — outside, a link out, a folder, a file directly in `<port>/`,
    the page images in `<port>/pages/` — is `UserError` for the whole choice, so nothing
    else is taken in or deleted (F-005). Every port's folder counts: one local user.
    """
    root = uploads_root(settings).resolve()
    seen: dict[Path, None] = {}
    for group in groups:
        for item in group or ():
            try:
                path = inside_data_dir(Path(item), root)
            except UserError:
                raise UserError(NOT_UPLOADED) from None
            parts = path.relative_to(root).parts
            if len(parts) < 3 or parts[1] == PAGES_FOLDER or not path.is_file():
                raise UserError(NOT_UPLOADED)
            seen.setdefault(path, None)
    return list(seen)


def _step(job: screenjob.ProcessJob, message: str | None) -> IntakeStep:
    return IntakeStep(message or "", processview.build_job_view(job.snapshot()))


def intake_start(
    settings: Settings, folder_files: Sequence[str] | None, files: Sequence[str] | None
) -> IntakeStep:
    """Take in the chosen folder files and PDFs and process them (FR-001, FR-003)."""
    job = process_job(settings)
    try:
        paths = chosen_uploads(settings, folder_files, files)
    except UserError as exc:
        return _step(job, str(exc))
    if not paths:
        return _step(job, NOTHING_CHOSEN)
    return _step(job, job.start(screenjob.upload_request(paths), uploads=paths))


def intake_unfinished(settings: Settings) -> IntakeStep:
    """Process every document with unfinished stages (no intake)."""
    job = process_job(settings)
    return _step(job, job.start(pipeline.ProcessRequest()))


def parse_ids(text: str) -> tuple[str, ...]:
    """Document ids split by spaces and/or commas; empties dropped, order kept."""
    return tuple(part for part in text.replace(",", " ").split() if part)


def intake_ids(settings: Settings, text: str) -> IntakeStep:
    """«Дообработать»: the unfinished stages of the listed ids (FR-004)."""
    job = process_job(settings)
    ids = parse_ids(text)
    if not ids:
        return _step(job, NO_IDS)
    return _step(job, job.start(pipeline.ProcessRequest(ids=ids)))


def ids_for_document(document_id: str | None) -> str:
    """The value of the ids field for the document chosen in «Документы»."""
    return document_id or ""


def intake_stop(settings: Settings) -> IntakeStep:
    """«Остановить»: stop after the current document (FR-006); nothing runs — no change."""
    job = process_job(settings)
    job.request_stop()
    return _step(job, None)


def processing(settings: Settings) -> bool:
    """Whether this data set is being processed from the screen now."""
    with _JOBS_LOCK:
        job = _JOBS.get((settings.data_dir, settings.database_url))
    return job is not None and job.running


def tick_questions(tick: IntakeTick, services_ok: bool) -> bool | None:
    """Whether the question inputs are active after a tick; None — leave them as they are.

    Closed while processing (FR-014); when the processing changes and no longer runs, back
    to the services check of the page load. The tick never checks the services itself: a
    model server alive but not answering would hold every tick for its timeout.
    """
    if tick.view.running:
        return False
    if tick.refresh:
        return services_ok
    return None


def intake_tick(settings: Settings, version: int) -> IntakeTick:
    snapshot = process_job(settings).snapshot()
    return IntakeTick(
        processview.build_job_view(snapshot),
        snapshot.stage_version,
        snapshot.stage_version != version,
    )


def _wait_for_stop() -> None:
    """Block while the screen serves; Ctrl+C raises KeyboardInterrupt."""
    while True:
        time.sleep(3600)


@dataclass(frozen=True)
class _PageParts:
    """The page view components (made first, not drawn): the question window's buttons name
    them as outputs while they stand in the right column."""

    document: Any
    quote: Any
    page_number: Any
    show_button: Any
    prev_button: Any
    next_button: Any
    part_button: Any
    place_button: Any
    image: Any
    notes: Any
    area_state: Any

    @property
    def outputs(self) -> list[Any]:
        return [
            self.image, self.notes, self.area_state, self.page_number, self.part_button,
            self.place_button,
        ]

    @property
    def link_outputs(self) -> list[Any]:
        return [*self.outputs, self.document, self.quote]


@dataclass(frozen=True)
class QuestionsTab:
    """The «Вопросы» tab: its components, handlers and the wiring to run after the layout."""

    question_box: Any
    question_doc: Any
    route_radio: Any
    ask_button: Any
    ask_status: Any
    history: Any
    on_busy: Callable[[], tuple[Any, Any, str]]
    on_ask: Callable[..., tuple[list[QuestionEntry], str, Any, Any, Any]]
    wire: Callable[[], None]

    @property
    def inputs_ui(self) -> list[Any]:
        """The input and the button, switched off while an answer is made."""
        return [self.question_box, self.ask_button]


@dataclass(frozen=True)
class DocumentsTab:
    """The «Документы» tab: components, handlers, wiring."""

    refresh_button: Any
    filter_box: Any
    doc_list: Any
    list_rows: Any
    shown_rows: Any
    review_text: Any
    details_text: Any
    pages_box: Any
    pages_table: Any
    selected: Any
    on_filter: Callable[..., tuple[Any, Any, str]]
    on_list_refresh: Callable[[str | None], tuple[Any, Any, Any, str]]
    on_select: Callable[..., list[Any]]
    on_page_row: Callable[..., list[Any]]
    wire: Callable[[], None]


@dataclass(frozen=True)
class QueueTab:
    """The «Очередь» tab: components, handlers, wiring."""

    state: Any
    outputs: list[Any]
    on_load: Callable[[Any], list[Any]]
    on_action: Callable[[str, Any], list[Any]]
    on_save: Callable[[Any, str, str], list[Any]]
    on_restart: Callable[[Any], list[Any]]
    wire: Callable[[], None]


@dataclass(frozen=True)
class IntakeTab:
    """The «Приём» tab: components, handlers, wiring."""

    ids_box: Any
    services_state: Any
    shown: list[Any]
    on_start: Callable[[Any, Any], list[Any]]
    on_unfinished: Callable[[], list[Any]]
    on_ids: Callable[[str], list[Any]]
    on_stop: Callable[[], list[Any]]
    on_tick: Callable[[int, str | None, bool], list[Any]]
    wire: Callable[[], None]


@dataclass
class _Screen:
    """What the tabs share: settings, the page view parts, the area texts and the tabs
    built so far. The tabs refer to each other's components only through this object."""

    settings: Settings
    port: int
    app: Any
    page: _PageParts
    titles: dict[str, str]
    texts: dict[str, Any] = field(default_factory=dict)
    left_tabs: Any = None
    questions: QuestionsTab = field(init=False)
    documents: DocumentsTab = field(init=False)
    queue: QueueTab = field(init=False)
    intake: IntakeTab = field(init=False)


def _page_parts() -> _PageParts:
    import gradio as gr

    document = gr.Textbox(label="Документ", placeholder="D-0001", scale=1, render=False)
    quote = gr.Textbox(
        label="Цитата", placeholder="текст цитаты или #1234-1302", scale=3, render=False
    )
    # no `minimum`: an empty field comes as 0 and the handler reads it as no page
    page_number = gr.Number(label="Страница", precision=0, scale=1, render=False)
    return _PageParts(
        document=document,
        quote=quote,
        page_number=page_number,
        show_button=gr.Button("Показать", variant="primary", scale=1, render=False),
        prev_button=gr.Button("◀", scale=0, render=False),
        next_button=gr.Button("▶", scale=0, render=False),
        part_button=gr.Button("Следующая часть", visible=False, render=False),
        place_button=gr.Button("Следующее место", visible=False, render=False),
        image=gr.Image(
            type="filepath", label="Страница договора", interactive=False,
            show_label=False, render=False,
        ),
        notes=gr.Markdown("", render=False),
        area_state=gr.State(None, render=False),
    )


def _draw_page(result: PageArea) -> list[Any]:
    """The outputs of the page view components for one `PageArea`."""
    import gradio as gr

    return [
        result.image, result.notes, result.state, result.page,
        gr.update(visible=result.next_part), gr.update(visible=result.next_place),
    ]


def _area(ui: _Screen, name: str) -> None:
    import gradio as gr

    gr.Markdown(f"### {ui.titles[name]}")
    ui.texts[name] = gr.Markdown("")


def _select_outputs(ui: _Screen) -> list[Any]:
    """The outputs of choosing a document (list, details, page view)."""
    d = ui.documents
    return [
        d.selected, d.review_text, d.list_rows, d.shown_rows, d.doc_list, *ui.page.link_outputs,
        d.details_text, d.pages_box, d.pages_table,
    ]


def _list_update(
    settings: Settings, text: str | None
) -> tuple[tuple[docview.DocListRow, ...], tuple[docview.DocListRow, ...], list[list[str]]]:
    rows = documents_load(settings)
    shown = docview.filter_rows(rows, text)
    return rows, shown, docview.table_cells(shown)


def _list_update_safe(settings: Settings, text: str | None) -> tuple[Any, Any, Any]:
    try:
        return _list_update(settings, text)
    except DocreaderError:  # the database went away: the areas already say so
        return (), (), []


def _open_link_button(ui: _Screen, link: questionview.Link) -> None:
    """A button that opens the link's page in the page view."""
    import gradio as gr

    def on_open(state: Any, link: questionview.Link = link) -> list[Any]:
        result = page_open_link(ui.settings, ui.port, link, state)
        doc_text, quote_text = link_fields(link)
        return [*_draw_page(result), doc_text, quote_text]

    gr.Button(f"Открыть: {link.label}", size="sm").click(
        on_open, inputs=[ui.page.area_state], outputs=ui.page.link_outputs
    )


def _open_document(
    ui: _Screen, document_id: str, review: str, state: Any, lists: list[Any] | None = None
) -> list[Any]:
    """The outputs of selecting a document: the 12d selection (raises DocreaderError)."""
    import gradio as gr

    opened = document_open(ui.settings, ui.port, document_id, state)
    details = opened.details
    md = questionview.md_text
    return [
        (document_id, 0, ""), review,
        *(lists if lists is not None else [gr.update() for _ in range(3)]),
        *_draw_page(opened.page), document_id, "",
        "\n\n".join([md("\n".join(details.lines)), f"Копия: {md(details.copy)}"]),
        gr.update(label=f"Страницы ({len(details.pages)})"),
        docview.page_cells(details.pages),
    ]


# --- the «Вопросы» tab -----------------------------------------------------------------------


def _draw_answer(
    ui: _Screen, entry: QuestionEntry, route_view: routeview.RouteLineView,
    view: questionview.AnswerView | routeview.TableView,
) -> None:
    """One answer of the history with the button that runs the other route."""
    import gradio as gr

    q = ui.questions
    _draw_answer_body(ui, entry, route_view, view)
    other_label = (
        "Выполнить по тексту" if entry.route.route == "table" else "Выполнить по таблице"
    )
    rerun_button = gr.Button(other_label, size="sm")

    def on_rerun_busy() -> str:
        return "Ответ формируется…"

    def on_rerun(
        entries: list[QuestionEntry], entry: QuestionEntry = entry
    ) -> tuple[list[QuestionEntry], str, Any, Any]:
        result = question_rerun(ui.settings, entry, entries)
        on = gr.update(interactive=True)
        return result.history, questionview.md_text(result.status), on, on

    rerun_button.click(
        on_rerun_busy, inputs=None, outputs=[q.ask_status], queue=False
    ).then(
        on_rerun, inputs=[q.history], outputs=[q.history, q.ask_status, *q.inputs_ui],
        concurrency_limit=1, concurrency_id="model",
    )


def _draw_answer_body(
    ui: _Screen, entry: QuestionEntry, route_view: routeview.RouteLineView,
    view: questionview.AnswerView | routeview.TableView,
) -> None:
    import gradio as gr

    md = questionview.md_text
    gr.Markdown(f"**Вопрос:** {md(entry.question)}")
    gr.Markdown(md(route_view.line))
    for note in route_view.notes:
        gr.Markdown(f"! {md(note)}")
    for warning in route_view.warnings:
        gr.Markdown(f"! {md(warning)}")
    if isinstance(view, routeview.TableView):
        _draw_table_answer(ui, view)
        return
    for mark in view.marks:
        gr.Markdown(f"*{md(mark)}*")
    gr.Markdown(f"**{md(view.head)}**")
    for claim in view.confirmed:
        gr.Markdown(
            f"{claim.number}\\. {md(claim.text)}\n\n«{md(claim.quote)}»\n\n"
            f"{md(claim.reference)}"
        )
        if claim.link is not None:
            _open_link_button(ui, claim.link)
    if view.unconfirmed:
        lines = ["⚠ **Не подтверждено**"]
        lines += [f"- {md(u.text)} ({md(u.reason)})" for u in view.unconfirmed]
        gr.Markdown("\n".join(lines))
    if view.retry:
        gr.Markdown(md(view.retry))
    with gr.Accordion(f"Просмотрено ({len(view.shown)})", open=view.shown_open):
        for passage in view.shown:
            gr.Markdown(
                f"{md(passage.marker)} {md(passage.clause_id)}, {md(passage.pages)}"
                f" — {md(passage.label)} {md(passage.tail)}"
            )
            if passage.link is not None:
                _open_link_button(ui, passage.link)
    with gr.Accordion("Получено", open=False):
        gr.Markdown(md(view.provenance))


def _answer_table(ui: _Screen, cells: list[list[str]]) -> None:
    """A list of a table answer: a click opens the contract or the value's page."""
    import gradio as gr

    frame = gr.Dataframe(
        value=cells, headers=list(routeview.COLUMNS), interactive=False, show_label=False,
    )

    def on_cell(state: Any, event: gr.SelectData) -> list[Any]:
        index = event.index
        col = index[1] if isinstance(index, list | tuple) and len(index) > 1 else -1
        column = routeview.COLUMNS[col] if 0 <= col < len(routeview.COLUMNS) else ""
        keep = [gr.update() for _ in _select_outputs(ui)]
        try:
            got = answer_cell_open(ui.settings, ui.port, event.row_value, column, state)
            if got.kind == "document" and got.document_id is not None:
                review = ""
                for item in documents_load(ui.settings):
                    if item.document_id == got.document_id:
                        review = questionview.md_text(docview.review_line(item))
                return [
                    *_open_document(ui, got.document_id, review, state),
                    gr.update(), gr.Tabs(selected="documents"),
                ]
            if got.kind == "page" and got.page is not None:
                keep[5:11] = _draw_page(got.page)
                return [*keep, gr.update(), gr.update()]
            if got.kind == "removed":
                return [*keep, questionview.md_text(got.note), gr.update()]
        except DocreaderError as exc:  # the contract went away meanwhile
            return [*keep, questionview.md_text(str(exc)), gr.update()]
        return [*keep, gr.update(), gr.update()]

    on_cell.__annotations__["event"] = gr.SelectData
    frame.select(
        on_cell, inputs=[ui.page.area_state],
        outputs=[*_select_outputs(ui), ui.questions.ask_status, ui.left_tabs],
    )


def _draw_table_answer(ui: _Screen, view: routeview.TableView) -> None:
    import gradio as gr

    md = questionview.md_text
    if view.stale:
        gr.Markdown(f"*{md(view.stale)}*")
    gr.Markdown(f"**{md(view.head)}**")
    for text in (view.condition, view.matched, view.other, view.heading):
        if text:
            gr.Markdown(md(text))
    if view.rows:
        cells = [list(row.cells()) for row in view.rows]
        _answer_table(ui, cells[: view.shown])
        if len(cells) > view.shown:
            with gr.Accordion(f"Все договоры ({len(cells)})", open=False):
                _answer_table(ui, cells)
    for text in (view.excluded, view.reason, view.refused_note):
        if text:
            gr.Markdown(md(text))
    with gr.Accordion("Получено", open=False):
        gr.Markdown(md(view.provenance))


def _questions_tab(ui: _Screen) -> QuestionsTab:
    """The «Вопросы» tab (layout; the events are wired by `wire` after all tabs exist)."""
    import gradio as gr

    settings = ui.settings
    with gr.Tab("Вопросы", id="questions"):
        _area(ui, "questions")
        question_box = gr.Textbox(label="Вопрос", lines=2)
        question_doc = gr.Textbox(label="Договор", placeholder="D-0001")
        route_radio = gr.Radio(list(_ROUTE_CHOICES), value="авто", label="Маршрут")
        ask_button = gr.Button("Спросить", variant="primary")
        ask_status = gr.Markdown("")
        history = gr.State([])

        @gr.render(inputs=[history])
        def draw_history(entries: list[QuestionEntry]) -> None:
            try:
                views = question_views(settings, entries)
            except DocreaderError as exc:
                gr.Markdown(questionview.md_text(str(exc)))
                return
            for entry, (route_view, view) in zip(entries, views, strict=True):
                # one frame per answer: an answer without a list must not
                # read as the head of the next one's (Mac check of 12f)
                with gr.Column(variant="panel"):
                    _draw_answer(ui, entry, route_view, view)

    def on_ask(
        text: str, doc: str, choice: str, entries: list[QuestionEntry]
    ) -> tuple[list[QuestionEntry], str, Any, Any, Any]:
        # the answer or the reason, and the input on again in the same step (spec 2.2):
        # a separate step after this one did not turn it on in the browser (quickstart
        # Б3, 2026-12-01); a server still down gives its reason on the next question,
        # only a page load without the services leaves the input off
        result = question_ask(settings, text, doc, _ROUTE_CHOICES.get(choice, "auto"), entries)
        on = gr.update(interactive=True)
        # the choice goes back to «авто» only after an answer (refusal and errors keep it)
        radio = gr.update(value="авто") if result.ok else gr.update()
        return result.history, questionview.md_text(result.status), on, on, radio

    def on_busy() -> tuple[Any, Any, str]:
        off = gr.update(interactive=False)
        return off, off, "Ответ формируется…"

    def wire() -> None:
        inputs_ui = [question_box, ask_button]
        for trigger in (ask_button.click, question_box.submit):
            trigger(
                on_busy, inputs=None, outputs=[*inputs_ui, ask_status], queue=False
            ).then(
                on_ask, inputs=[question_box, question_doc, route_radio, history],
                outputs=[history, ask_status, *inputs_ui, route_radio],
                concurrency_limit=1, concurrency_id="model",
            )

    tab = QuestionsTab(
        question_box, question_doc, route_radio, ask_button, ask_status, history,
        on_busy, on_ask, wire,
    )
    ui.questions = tab
    return tab


# --- the «Документы» tab ---------------------------------------------------------------------


def _draw_decisions(ui: _Screen, row: docview.FieldRow) -> None:
    import gradio as gr

    buttons = decision_buttons(row)
    if not buttons or row.shown is None:
        return
    row_shown = row.shown
    selected = ui.documents.selected
    error_text = gr.Markdown("")
    with gr.Column(visible=False) as editor:
        value_box = gr.Textbox(label="Значение, как в договоре")
        clause_box = gr.Textbox(label="Пункт (необязательно)")
        save_button = gr.Button("Сохранить", size="sm")

    def decide_row(action: str, sel: Any, text: str = "", clause: str = "") -> list[Any]:
        result = field_decide(ui.settings, ui.port, row_shown, action, text, clause)
        if result.error:  # the table is unchanged: keep the typed text
            return [gr.update(), questionview.md_text(result.error)]
        return [(sel[0], sel[1] + 1, result.message), ""]

    def on_save(sel: Any, text: str, clause: str) -> list[Any]:
        return decide_row("correct", sel, text, clause)

    with gr.Row():
        for action, button_label in buttons:
            button = gr.Button(button_label, size="sm")
            if action == "correct":
                button.click(lambda: gr.update(visible=True), inputs=None, outputs=[editor])
            else:
                button.click(
                    lambda sel, action=action: decide_row(action, sel),
                    inputs=[selected], outputs=[selected, error_text],
                )
    save_inputs = [selected, value_box, clause_box]
    save_button.click(on_save, inputs=save_inputs, outputs=[selected, error_text])
    value_box.submit(on_save, inputs=save_inputs, outputs=[selected, error_text])


def _draw_field_row(ui: _Screen, row: docview.FieldRow) -> None:
    """One framed block per field: its buttons stand inside the frame, not next to the name
    of the following field (12e, Mac check Б1)."""
    import gradio as gr

    md = questionview.md_text
    with gr.Column(variant="panel"):
        lines = [f"**{md(row.label)}**: {md(row.value)}", f"статус: {md(row.status)}"]
        if row.reasons:
            lines.append(f"причины: {md(row.reasons)}")
        if row.decision:
            lines.append(md(row.decision))
        if row.quote:
            lines.append(f"цитата: «{md(row.quote)}»")
        if row.where:
            lines.append(f"где: {md(row.where)}")
        gr.Markdown("\n\n".join(lines))
        if row.link is not None:
            _open_link_button(ui, row.link)
        _draw_decisions(ui, row)


def _draw_table(ui: _Screen, table: docview.FieldsTable) -> None:
    import gradio as gr

    md = questionview.md_text
    if table.header:
        gr.Markdown(f"**{md(table.header)}**")
    if table.statuses_note:
        gr.Markdown(f"*{md(table.statuses_note)}*")
    if table.message:
        gr.Markdown(md(table.message))
    for group in table.groups:
        gr.Markdown(f"#### {md(group.title)}")
        for row in group.rows:
            _draw_field_row(ui, row)


def _documents_tab(ui: _Screen) -> DocumentsTab:
    """The «Документы» tab (layout; the events are wired by `wire` after all tabs exist)."""
    import gradio as gr

    settings, port = ui.settings, ui.port
    with gr.Tab("Документы", id="documents"):
        _area(ui, "documents")
        _area(ui, "fields")
        refresh_button = gr.Button("Обновить", size="sm")
        filter_box = gr.Textbox(
            label="Отбор", placeholder="часть номера, имени файла, стороны или состояния",
        )
        doc_list = gr.Dataframe(
            headers=list(docview.LIST_HEADERS), interactive=False, label="Договоры"
        )
        list_rows = gr.State(())
        shown_rows = gr.State(())
        review_text = gr.Markdown("")
        with gr.Accordion("Сведения о документе", open=False):
            details_text = gr.Markdown("")
            with gr.Accordion("Страницы", open=False) as pages_box:
                pages_table = gr.Dataframe(
                    headers=list(docview.PAGE_HEADERS), interactive=False,
                    label="Страницы документа",
                )
        # (document id, redraw counter, note above the table) or None
        selected = gr.State(None)

        @gr.render(inputs=[selected])
        def draw_fields(chosen: tuple[str, int, str] | None) -> None:
            if chosen is None:
                return
            if chosen[2]:
                gr.Markdown(questionview.md_text(chosen[2]))
            try:
                opened = document_open(settings, port, chosen[0], None)
            except DocreaderError as exc:
                gr.Markdown(questionview.md_text(str(exc)))
                return
            _draw_table(ui, opened.fields)

    def not_found_text(text: str | None) -> str:
        shown = (text or "").strip()
        return questionview.md_text(f"Ничего не найдено по «{shown}».")

    def on_list_refresh(text: str | None) -> tuple[Any, Any, Any, str]:
        try:
            rows, shown, table = _list_update(settings, text)
        except DocreaderError as exc:
            return gr.update(), gr.update(), gr.update(), questionview.md_text(str(exc))
        note = not_found_text(text) if rows and not shown else ""
        return rows, shown, table, note

    def on_filter(
        rows: tuple[docview.DocListRow, ...], text: str | None
    ) -> tuple[Any, Any, str]:
        shown = docview.filter_rows(rows, text)
        note = not_found_text(text) if rows and not shown else ""
        return shown, docview.table_cells(shown), note

    def on_select(
        rows: tuple[docview.DocListRow, ...], text: str | None, event: gr.SelectData, state: Any
    ) -> list[Any]:
        # `rows` is the shown (filtered) tuple; the clicked row's own ID decides, the
        # browser's table may be sorted or older than `rows` (12e, Mac check Б1)
        select_outputs = _select_outputs(ui)
        row = docview.pick_row(rows, event.index, event.row_value)
        lists: list[Any] = [gr.update(), gr.update(), gr.update()]
        if row is None:  # the kept rows are stale: re-read the list, then look again
            try:
                fresh, fresh_shown, table = _list_update(settings, text)
            except DocreaderError as exc:
                return [
                    None, questionview.md_text(str(exc)),
                    *(gr.update() for _ in select_outputs[2:]),
                ]
            row = docview.pick_row(fresh_shown, event.index, event.row_value)
            if row is None:
                return [
                    None, "Список обновлён — выберите договор ещё раз.", fresh,
                    fresh_shown, table, *(gr.update() for _ in select_outputs[5:]),
                ]
            lists = [fresh, fresh_shown, table]
        try:
            return _open_document(
                ui, row.document_id, questionview.md_text(docview.review_line(row)), state, lists,
            )
        except DocreaderError as exc:  # the document was removed: re-read the list
            try:
                fresh, fresh_shown, table = _list_update(settings, text)
            except DocreaderError:
                fresh, fresh_shown, table = rows, rows, docview.table_cells(rows)
            return [
                None, questionview.md_text(str(exc)), fresh, fresh_shown, table,
                *(gr.update() for _ in select_outputs[5:]),
            ]

    # `from __future__ import annotations` leaves the hint a string Gradio cannot resolve
    on_select.__annotations__["event"] = gr.SelectData

    def on_page_row(chosen: Any, event: gr.SelectData, state: Any) -> list[Any]:
        # the document chosen in the list, not the page view's own «Документ» field:
        # the analyst may have typed another document there
        if not chosen:
            return [*_draw_page(_kept(state, "Выберите договор в списке.")), gr.update(),
                    gr.update()]
        doc = chosen[0]
        row = event.row_value
        result = page_open_number(settings, port, doc, int(row[0]), state)
        return [*_draw_page(result), doc, ""]

    on_page_row.__annotations__["event"] = gr.SelectData

    def on_ids_prefill(chosen: tuple[str, int, str] | None) -> str:
        return ids_for_document(chosen[0] if chosen else None)

    def wire() -> None:
        page = ui.page
        filter_box.change(
            on_filter, inputs=[list_rows, filter_box],
            outputs=[shown_rows, doc_list, review_text],
        )
        filter_box.submit(
            on_filter, inputs=[list_rows, filter_box],
            outputs=[shown_rows, doc_list, review_text],
        )
        pages_table.select(
            on_page_row, inputs=[selected, page.area_state], outputs=page.link_outputs,
        )
        refresh_button.click(
            on_list_refresh, inputs=[filter_box],
            outputs=[list_rows, shown_rows, doc_list, review_text],
        )
        doc_list.select(
            on_select, inputs=[shown_rows, filter_box, page.area_state],
            outputs=_select_outputs(ui),
        ).then(on_ids_prefill, inputs=[selected], outputs=[ui.intake.ids_box])

    tab = DocumentsTab(
        refresh_button, filter_box, doc_list, list_rows, shown_rows, review_text, details_text,
        pages_box, pages_table, selected, on_filter, on_list_refresh, on_select, on_page_row,
        wire,
    )
    ui.documents = tab
    return tab


# --- the «Очередь» tab -----------------------------------------------------------------------


def _queue_counter(view: QueueView) -> str:
    counter = f"Осталось: {view.remaining}"
    if view.skipped:
        counter += f", пропущено в этом сеансе: {view.skipped}"
    return counter


def _queue_card(view: QueueView) -> str:
    md = questionview.md_text
    lines: list[str] = []
    if view.head:
        lines.append(f"**{md(view.head)}**")
        lines.append(f"статус: {md(view.status)}")
        if view.reasons:
            lines.append(f"причины: {md(view.reasons)}")
        lines.append(md(view.value))
        if view.quote:
            lines.append(f"цитата: «{md(view.quote)}»")
        if view.warning:
            lines.append(md(view.warning))
    return "\n\n".join(lines)


def _draw_queue(ui: _Screen, view: QueueView, keep_input: bool) -> list[Any]:
    import gradio as gr

    md = questionview.md_text
    note = f"⚠ {md(view.error)}" if view.error else md(view.message)
    keep = gr.update()
    if view.page is not None and view.state.current is not None:
        link_doc = view.state.current.split("/", 1)[0]
        quote_range = view.page.state.request.quote if view.page.state else None
        quote_text = f"#{quote_range.start}-{quote_range.end}" if quote_range else ""
        page_updates = [*_draw_page(view.page), link_doc, quote_text]
    else:
        page_updates = [keep] * (len(ui.page.outputs) + 2)
    editor_open = keep_input and bool(view.error)
    return [
        view.state, _queue_counter(view), note, _queue_card(view),
        gr.update(visible="confirm" in view.actions),
        gr.update(visible="correct" in view.actions),
        gr.update(visible="absent" in view.actions),
        gr.update(visible="skip" in view.actions),
        gr.update(visible=view.restart),
        gr.update(visible=editor_open),
        keep if editor_open else "", keep if editor_open else "",
        *page_updates,
    ]


def _queue_tab(ui: _Screen) -> QueueTab:
    """The «Очередь» tab (layout; the events are wired by `wire` after all tabs exist)."""
    import gradio as gr

    settings, port = ui.settings, ui.port
    with gr.Tab("Очередь", id="queue"):
        _area(ui, "queue")
        queue_refresh = gr.Button("Обновить", size="sm")
        queue_state = gr.State(None)
        queue_counter = gr.Markdown("")
        queue_note = gr.Markdown("")
        queue_card = gr.Markdown("")
        with gr.Row():
            confirm_button = gr.Button("1 · верно", elem_id="review-confirm", visible=False)
            correct_button = gr.Button(
                "3 · другое значение", elem_id="review-correct", visible=False
            )
            absent_button = gr.Button("4 · в договоре нет", elem_id="review-absent", visible=False)
            skip_button = gr.Button("0 · пропустить", elem_id="review-skip", visible=False)
        with gr.Column(visible=False) as queue_editor:
            queue_value = gr.Textbox(label="Значение, как в договоре")
            queue_clause = gr.Textbox(label="Пункт (необязательно)")
            queue_save = gr.Button("Сохранить", size="sm")
        restart_button = gr.Button("Начать заново", visible=False)

    queue_outputs = [
        queue_state, queue_counter, queue_note, queue_card, confirm_button, correct_button,
        absent_button, skip_button, restart_button, queue_editor, queue_value, queue_clause,
        *ui.page.link_outputs,
    ]

    def on_load(state: Any) -> list[Any]:
        return _draw_queue(ui, queue_view(settings, port, state), False)

    def on_action(action: str, state: Any) -> list[Any]:
        if state is None:
            return on_load(state)
        return _draw_queue(ui, queue_decide(settings, port, state, action, "", ""), False)

    def on_save(state: Any, text: str, clause: str) -> list[Any]:
        if state is None:
            return on_load(state)
        result = queue_decide(settings, port, state, "correct", text, clause)
        return _draw_queue(ui, result, True)

    def on_restart(state: Any) -> list[Any]:
        return _draw_queue(ui, queue_restart(settings, port, state), False)

    def wire() -> None:
        for button, action in (
            (confirm_button, "confirm"), (absent_button, "absent"), (skip_button, "skip"),
        ):
            button.click(
                lambda state, action=action: on_action(action, state),
                inputs=[queue_state], outputs=queue_outputs,
            )
        correct_button.click(lambda: gr.update(visible=True), inputs=None, outputs=[queue_editor])
        queue_inputs = [queue_state, queue_value, queue_clause]
        queue_save.click(on_save, inputs=queue_inputs, outputs=queue_outputs)
        queue_value.submit(on_save, inputs=queue_inputs, outputs=queue_outputs)
        queue_clause.submit(on_save, inputs=queue_inputs, outputs=queue_outputs)
        restart_button.click(on_restart, inputs=[queue_state], outputs=queue_outputs)
        queue_refresh.click(on_load, inputs=[queue_state], outputs=queue_outputs)
        ui.app.load(on_load, inputs=[queue_state], outputs=queue_outputs)

    tab = QueueTab(queue_state, queue_outputs, on_load, on_action, on_save, on_restart, wire)
    ui.queue = tab
    return tab


# --- the «Приём» tab -------------------------------------------------------------------------


def _intake_outputs(view: processview.JobView, message: str = "") -> list[Any]:
    return [
        questionview.md_text(message) if message else "",
        questionview.md_text(view.status),
        "\n".join(view.progress), view.summary, "\n".join(view.rejected),
    ]


def _intake_tab(ui: _Screen) -> IntakeTab:
    """The «Приём» tab (layout; the events are wired by `wire` after all tabs exist)."""
    import gradio as gr

    settings = ui.settings
    with gr.Tab("Приём", id="intake"):
        gr.Markdown("### Приём и обработка")
        intake_folder = gr.File(label="Папка", file_count="directory", type="filepath")
        intake_files = gr.File(
            label="Файлы", file_count="multiple", file_types=[".pdf"], type="filepath",
        )
        with gr.Row():
            intake_button = gr.Button("Принять и обработать", variant="primary")
            unfinished_button = gr.Button("Обработать незаконченные")
            stop_button = gr.Button("Остановить", variant="stop")
        with gr.Row():
            ids_box = gr.Textbox(label="ID документов", placeholder="D-0002, D-0005", scale=3)
            ids_button = gr.Button("Дообработать", scale=1)
        intake_message = gr.Markdown("")
        intake_status = gr.Markdown("")
        intake_progress = gr.Textbox(label="Ход обработки", lines=8, interactive=False)
        intake_summary = gr.Textbox(label="Итог", lines=6, interactive=False)
        intake_rejected = gr.Textbox(label="Не приняты", lines=3, interactive=False)
        intake_version = gr.State(0)
        # the services check of the page load, for the timer (no probes)
        services_state = gr.State(False)
        intake_timer = gr.Timer(2.0)
    intake_shown = [
        intake_message, intake_status, intake_progress, intake_summary, intake_rejected
    ]

    def on_start(folder_files: Any, files: Any) -> list[Any]:
        step = intake_start(settings, folder_files, files)
        cleared = step.message == ""
        return [
            *_intake_outputs(step.view, step.message),
            None if cleared else gr.update(), None if cleared else gr.update(),
        ]

    def on_unfinished() -> list[Any]:
        step = intake_unfinished(settings)
        return [*_intake_outputs(step.view, step.message), gr.update(), gr.update()]

    def on_stop() -> list[Any]:
        return _intake_outputs(intake_stop(settings).view)

    def on_ids(text: str) -> list[Any]:
        step = intake_ids(settings, text)
        return [*_intake_outputs(step.view, step.message), gr.update(), gr.update()]

    def on_tick(version: int, text: str | None, services_ok: bool) -> list[Any]:
        tick = intake_tick(settings, version)
        rows: list[Any] = [gr.update(), gr.update(), gr.update()]
        if tick.refresh:
            rows = list(_list_update_safe(settings, text))
        active = tick_questions(tick, services_ok)
        ask: Any = gr.update() if active is None else gr.update(interactive=active)
        # a refusal stays until the processing changes (a stage ends, it stops or ends):
        # then it no longer says what the page shows
        message: Any = "" if tick.refresh else gr.update()
        return [message, *_intake_outputs(tick.view)[1:], tick.version, *rows, ask, ask]

    def wire() -> None:
        d, q = ui.documents, ui.questions
        intake_clear = [intake_folder, intake_files]
        intake_button.click(
            on_start, inputs=intake_clear, outputs=[*intake_shown, *intake_clear]
        )
        unfinished_button.click(
            on_unfinished, inputs=None, outputs=[*intake_shown, *intake_clear]
        )
        ids_button.click(on_ids, inputs=[ids_box], outputs=[*intake_shown, *intake_clear])
        stop_button.click(on_stop, inputs=None, outputs=intake_shown)
        intake_timer.tick(
            on_tick, inputs=[intake_version, d.filter_box, services_state],
            outputs=[
                *intake_shown, intake_version, d.list_rows, d.shown_rows, d.doc_list,
                *q.inputs_ui,
            ],
            # cheap and read-only: the ticks of several tabs must not queue behind each other
            concurrency_limit=None, show_progress="hidden",
        )
    tab = IntakeTab(
        ids_box, services_state, intake_shown, on_start, on_unfinished, on_ids, on_stop, on_tick,
        wire,
    )
    ui.intake = tab
    return tab


def _wire_load(ui: _Screen) -> None:
    """The page-load event: the areas' texts, the services, the list."""
    import gradio as gr

    names = list(ui.texts)
    d, q = ui.documents, ui.questions

    def refresh(text: str | None) -> list[Any]:
        page, services_ok = page_state(ui.settings)
        on = gr.update(interactive=services_ok and not processing(ui.settings))
        rows, shown, table = _list_update_safe(ui.settings, text)
        return [*(page[n] for n in names), on, on, rows, shown, table, services_ok]

    ui.app.load(
        refresh, inputs=[d.filter_box],
        outputs=[
            *(ui.texts[n] for n in names), *q.inputs_ui, d.list_rows, d.shown_rows, d.doc_list,
            ui.intake.services_state,
        ],
    )


# --- the page view column --------------------------------------------------------------------


def _page_column(ui: _Screen) -> Callable[[], None]:
    """The right column: the page view; returns the wiring of its events."""
    import gradio as gr

    page, settings, port = ui.page, ui.settings, ui.port
    _area(ui, "page")
    with gr.Row():
        page.document.render()
        page.quote.render()
    with gr.Row():
        page.page_number.render()
        page.show_button.render()
        page.prev_button.render()
        page.next_button.render()
    with gr.Row():
        page.part_button.render()
        page.place_button.render()
    page.image.render()
    page.notes.render()
    page.area_state.render()

    def on_show(doc: str, text: str, number: float | None, state: Any) -> list[Any]:
        return _draw_page(page_show(settings, port, doc, text, number, state))

    def on_next_part(state: Any) -> list[Any]:
        return _draw_page(page_next_part(settings, port, state))

    def on_go(state: Any, number: float | None) -> list[Any]:
        return _draw_page(page_go(settings, port, state, number))

    def on_next_place(state: Any) -> list[Any]:
        return _draw_page(page_next_place(settings, port, state))

    def on_prev(state: Any) -> list[Any]:
        return _draw_page(page_step(settings, port, state, -1))

    def on_next(state: Any) -> list[Any]:
        return _draw_page(page_step(settings, port, state, 1))

    def wire() -> None:
        show_inputs = [page.document, page.quote, page.page_number, page.area_state]
        page.show_button.click(on_show, inputs=show_inputs, outputs=page.outputs)
        for field_ in (page.document, page.quote):
            field_.submit(on_show, inputs=show_inputs, outputs=page.outputs)
        page.page_number.submit(
            on_go, inputs=[page.area_state, page.page_number], outputs=page.outputs
        )
        page.part_button.click(on_next_part, inputs=[page.area_state], outputs=page.outputs)
        page.place_button.click(on_next_place, inputs=[page.area_state], outputs=page.outputs)
        page.prev_button.click(on_prev, inputs=[page.area_state], outputs=page.outputs)
        page.next_button.click(on_next, inputs=[page.area_state], outputs=page.outputs)

    return wire


def _build_page(ui: _Screen) -> list[Callable[[], None]]:
    """The layout of the whole page, in the order of the screen; returns the wirings."""
    import gradio as gr

    wirings: list[Callable[[], None]] = []
    with gr.Row():
        with gr.Column(scale=1):
            with gr.Tabs() as ui.left_tabs:
                wirings.append(_questions_tab(ui).wire)
                wirings.append(_documents_tab(ui).wire)
                wirings.append(_queue_tab(ui).wire)
                wirings.append(_intake_tab(ui).wire)
        with gr.Column(scale=1):
            wirings.insert(1, _page_column(ui))  # wired after the questions, as before
    wirings.append(lambda: _wire_load(ui))
    return wirings


def run(settings: Settings, port: int, open_browser: bool) -> None:
    """Serve the screen on this machine until Ctrl+C (contracts/cli.md)."""
    prepare_environment(settings, port)
    clear_temp_dir(settings, port)
    import gradio as gr  # after prepare_environment (research R-2)

    titles = {a.area: a.title for a in screenview.build_screen_view(0, []).areas}
    app = gr.Blocks(title="docreader", analytics_enabled=False)
    # Gradio sets this to "True" when analytics are off; restore the pinned value (R-2)
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = _SAFE_ENV["HF_HUB_DISABLE_TELEMETRY"]
    with app:
        ui = _Screen(settings, port, app, _page_parts(), titles)
        for wire in _build_page(ui):
            wire()

    launch_local(app, port, theme=_theme(gr))
    url = f"http://{HOST}:{port}"
    print(f"Экран: {url} — только на этой машине; остановить — Ctrl+C", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        try:
            _wait_for_stop()
        except KeyboardInterrupt:
            # a running processing stops after its document; a second Ctrl+C ends at once
            with _JOBS_LOCK:
                jobs = list(_JOBS.values())
            screenjob.stop_on_exit(jobs, lambda line: print(line, flush=True))
    finally:
        app.close(verbose=False)  # its own «Closing server…» line is not in the contract
        clear_temp_dir(settings, port)
    print("Экран остановлен", flush=True)


def _theme(gr: Any) -> Any:
    """System fonts only: no font is fetched from outside (FR-002)."""
    return gr.themes.Default(font=["system-ui", "sans-serif"], font_mono=["monospace"])
