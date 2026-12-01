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

import logging
import os
import shutil
import socket
import threading
import time
import webbrowser
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from docreader import answer, db, pageview, questionview, registry, render, routing, screenview
from docreader.config import Settings
from docreader.errors import DocreaderError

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


def screen_temp_dir(settings: Settings, port: int) -> Path:
    """Gradio's folder for copies of served files: inside the data folder, one per port."""
    return settings.data_dir / "screen" / "tmp" / str(port)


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


def launch_local(app: _Launchable, port: int, *, theme: Any = None) -> Any:
    """Start `app` on `HOST:port` without blocking; the only call of `launch` in the project.

    `theme` is passed through (Gradio 6 takes it in `launch`); there is no address parameter.
    """
    return app.launch(
        theme=theme,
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
    areas = ("questions", "documents", "fields", "page")
    try:
        conn = db.connect(settings)
        try:
            count = len(registry.list_documents(conn))
        finally:
            conn.close()
        statuses = screenview.service_statuses(settings)
    except DocreaderError as exc:  # the database went away after the start
        return {area: str(exc) for area in areas}, False
    view = screenview.build_screen_view(count, statuses)
    return {a.area: a.message for a in view.areas}, screenview.questions_ready(statuses)


def load_page(settings: Settings) -> dict[str, str]:
    """Text of every area, computed on each page load (FR-005, FR-006, FR-013)."""
    return load_page_state(settings)[0]


def questions_available(settings: Settings) -> bool:
    """Whether the question field and button may be active now (research R-6)."""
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


def page_images_dir(settings: Settings, port: int) -> Path:
    """Page images of the view: inside the screen's temp folder, cleared at start and stop."""
    return screen_temp_dir(settings, port) / "pages"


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
        conn = db.connect(settings)
        try:
            view = pageview.open_view(
                conn, settings, request, image_dir=page_images_dir(settings, port)
            )
        finally:
            conn.close()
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
    """One asked question with its answer and the text sums the answer was built on.

    `eq=False`: an entry is compared and hashed by identity. Gradio hashes `gr.State`
    after every event (`utils.deep_hash`); the generated hash of a frozen dataclass would
    hash its list and dict fields and fail (quickstart Б1, 2026-12-01).
    """

    question: str
    document_id: str | None
    answer: answer.Answer
    shas: dict[str, str]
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


def question_ask(
    settings: Settings, question: str, document: str | None, history: list[QuestionEntry] | None
) -> QuestionArea:
    """«Спросить»: the answer of `ask`, put first in the history; an error keeps it as it was."""
    document_id = (document or "").strip() or None
    try:
        conn = db.connect(settings)
        try:
            with _MODEL_LOCK:
                result = answer.ask(conn, settings, question, document_id=document_id)
            shas = _text_sums(conn, sorted({p.document_id for p in result.shown}))
        finally:
            conn.close()
    except DocreaderError as exc:
        return QuestionArea(list(history or []), str(exc), ok=False)
    warnings = [render.COUNTING_WARNING] if routing.counting_cue(question) is not None else []
    entry = QuestionEntry(question, document_id, result, shas, warnings)
    return QuestionArea([entry, *(history or [])], render.answer_head(result), ok=True)


def question_views(
    settings: Settings, history: list[QuestionEntry] | None
) -> list[questionview.AnswerView]:
    """The views of the history; the text sums are compared with the current ones (R-7)."""
    if not history:
        return []
    documents = sorted({d for e in history for d in e.shas})
    conn = db.connect(settings)
    try:
        current = _text_sums(conn, documents)
    finally:
        conn.close()
    return [
        questionview.mark_entry(
            questionview.build_answer_view(e.answer, e.shas, e.warnings), e.shas, current
        )
        for e in history
    ]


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


def _wait_for_stop() -> None:
    """Block while the screen serves; Ctrl+C raises KeyboardInterrupt."""
    while True:
        time.sleep(3600)


def run(settings: Settings, port: int, open_browser: bool) -> None:
    """Serve the screen on this machine until Ctrl+C (contracts/cli.md)."""
    prepare_environment(settings, port)
    clear_temp_dir(settings, port)
    import gradio as gr  # after prepare_environment (research R-2)

    titles = {a.area: a.title for a in screenview.build_screen_view(0, []).areas}
    texts: dict[str, Any] = {}

    def area(name: str) -> None:
        gr.Markdown(f"### {titles[name]}")
        texts[name] = gr.Markdown("")

    app = gr.Blocks(title="docreader", analytics_enabled=False)
    # Gradio sets this to "True" when analytics are off; restore the pinned value (R-2)
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = _SAFE_ENV["HF_HUB_DISABLE_TELEMETRY"]
    with app:
        # the page view components are made first (not drawn) so that the buttons of the
        # question window, in the left column, can name them as outputs
        document = gr.Textbox(label="Документ", placeholder="D-0001", scale=1, render=False)
        quote = gr.Textbox(
            label="Цитата", placeholder="текст цитаты или #1234-1302", scale=3, render=False
        )
        # no `minimum`: an empty field comes as 0 and the handler reads it as no page
        page_number = gr.Number(label="Страница", precision=0, scale=1, render=False)
        show_button = gr.Button("Показать", variant="primary", scale=1, render=False)
        prev_button = gr.Button("◀", scale=0, render=False)
        next_button = gr.Button("▶", scale=0, render=False)
        part_button = gr.Button("Следующая часть", visible=False, render=False)
        place_button = gr.Button("Следующее место", visible=False, render=False)
        image = gr.Image(
            type="filepath", label="Страница договора", interactive=False,
            show_label=False, render=False,
        )
        notes = gr.Markdown("", render=False)
        area_state = gr.State(None, render=False)
        area_outputs = [image, notes, area_state, page_number, part_button, place_button]

        def draw(result: PageArea) -> list[Any]:
            return [
                result.image, result.notes, result.state, result.page,
                gr.update(visible=result.next_part), gr.update(visible=result.next_place),
            ]

        def draw_answer(view: questionview.AnswerView) -> None:
            md = questionview.md_text
            link_outputs = [*area_outputs, document, quote]

            def open_button(link: questionview.Link) -> None:
                def on_open(state: Any, link: questionview.Link = link) -> list[Any]:
                    result = page_open_link(settings, port, link, state)
                    doc_text, quote_text = link_fields(link)
                    return [*draw(result), doc_text, quote_text]

                gr.Button(f"Открыть: {link.label}", size="sm").click(
                    on_open, inputs=[area_state], outputs=link_outputs
                )

            gr.Markdown(f"**Вопрос:** {md(view.question)}")
            for mark in view.marks:
                gr.Markdown(f"*{md(mark)}*")
            gr.Markdown(f"**{md(view.head)}**")
            for warning in view.warnings:
                gr.Markdown(f"! {md(warning)}")
            for claim in view.confirmed:
                gr.Markdown(
                    f"{claim.number}\\. {md(claim.text)}\n\n«{md(claim.quote)}»\n\n"
                    f"{md(claim.reference)}"
                )
                if claim.link is not None:
                    open_button(claim.link)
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
                        open_button(passage.link)
            with gr.Accordion("Получено", open=False):
                gr.Markdown(md(view.provenance))

        with gr.Row():
            with gr.Column(scale=1):
                with gr.Tabs():
                    with gr.Tab("Вопросы"):
                        area("questions")
                        question_box = gr.Textbox(label="Вопрос", lines=2)
                        question_doc = gr.Textbox(label="Договор", placeholder="D-0001")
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
                            for view in views:
                                draw_answer(view)

                    with gr.Tab("Документы"):
                        area("documents")
                        area("fields")
            with gr.Column(scale=1):
                area("page")
                with gr.Row():
                    document.render()
                    quote.render()
                with gr.Row():
                    page_number.render()
                    show_button.render()
                    prev_button.render()
                    next_button.render()
                with gr.Row():
                    part_button.render()
                    place_button.render()
                image.render()
                notes.render()
                area_state.render()
        names = list(texts)

        def on_show(doc: str, text: str, number: float | None, state: Any) -> list[Any]:
            return draw(page_show(settings, port, doc, text, number, state))

        def on_next_part(state: Any) -> list[Any]:
            return draw(page_next_part(settings, port, state))

        def on_ask(
            text: str, doc: str, entries: list[QuestionEntry]
        ) -> tuple[list[QuestionEntry], str]:
            result = question_ask(settings, text, doc, entries)
            return result.history, questionview.md_text(result.status)

        ask_inputs = [question_box, question_doc, history]
        ask_inputs_ui = [question_box, ask_button]

        def on_busy() -> tuple[Any, Any, str]:
            off = gr.update(interactive=False)
            return off, off, "Ответ формируется…"

        def on_ready() -> tuple[Any, Any]:
            # after an answer or an error the input is always available again (spec 2.2):
            # a server still down gives its reason on the next question; only a page load
            # without the services leaves the input off (quickstart Б3, 2026-12-01)
            on = gr.update(interactive=True)
            return on, on

        for trigger in (ask_button.click, question_box.submit):
            trigger(
                on_busy, inputs=None, outputs=[*ask_inputs_ui, ask_status], queue=False
            ).then(
                on_ask, inputs=ask_inputs, outputs=[history, ask_status],
                concurrency_limit=1, concurrency_id="model",
            ).then(on_ready, inputs=None, outputs=ask_inputs_ui, queue=False)

        show_inputs = [document, quote, page_number, area_state]
        show_button.click(on_show, inputs=show_inputs, outputs=area_outputs)
        for field in (document, quote):
            field.submit(on_show, inputs=show_inputs, outputs=area_outputs)

        def on_go(state: Any, number: float | None) -> list[Any]:
            return draw(page_go(settings, port, state, number))

        page_number.submit(on_go, inputs=[area_state, page_number], outputs=area_outputs)
        part_button.click(on_next_part, inputs=[area_state], outputs=area_outputs)

        def on_next_place(state: Any) -> list[Any]:
            return draw(page_next_place(settings, port, state))

        place_button.click(on_next_place, inputs=[area_state], outputs=area_outputs)

        def on_prev(state: Any) -> list[Any]:
            return draw(page_step(settings, port, state, -1))

        def on_next(state: Any) -> list[Any]:
            return draw(page_step(settings, port, state, 1))

        prev_button.click(on_prev, inputs=[area_state], outputs=area_outputs)
        next_button.click(on_next, inputs=[area_state], outputs=area_outputs)

        def refresh() -> list[Any]:
            page, available = load_page_state(settings)
            on = gr.update(interactive=available)
            return [*(page[n] for n in names), on, on]

        app.load(
            refresh, inputs=None, outputs=[*(texts[n] for n in names), *ask_inputs_ui]
        )

    launch_local(app, port, theme=_theme(gr))
    url = f"http://{HOST}:{port}"
    print(f"Экран: {url} — только на этой машине; остановить — Ctrl+C", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        _wait_for_stop()
    except KeyboardInterrupt:
        pass
    finally:
        app.close(verbose=False)  # its own «Closing server…» line is not in the contract
        clear_temp_dir(settings, port)
    print("Экран остановлен", flush=True)


def _theme(gr: Any) -> Any:
    """System fonts only: no font is fetched from outside (FR-002)."""
    return gr.themes.Default(font=["system-ui", "sans-serif"], font_mono=["monospace"])
