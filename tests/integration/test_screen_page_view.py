"""The page view area of the screen (feature 12b; T010 US1, T011 US2 part, T013 US3 part).

contracts/page-view.md «Область на экране»; 12a FR-011, FR-012, FR-015. The handlers of
`screen.py` are module functions, called here directly like the page-load handler in
`test_ui_cli.py`; they only call `pageview.open_view` and turn its result into what the
area shows (`screen.PageArea`).
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from docreader import screen
from docreader.config import Settings, load_settings
from docreader.pageview import NOT_FOUND
from tests.integration.screen_fixtures import get, start_ui, wait_ready  # noqa: F401
from tests.integration.test_pageview import contract, range_of, spans_of  # noqa: F401

PORT = 8097


@pytest.fixture
def settings(cli) -> Settings:
    return load_settings()


def pages_dir(settings: Settings) -> Path:
    return screen.screen_temp_dir(settings, PORT) / "pages"


def show(settings: Settings, document: str, quote: str = "", page: float | None = None,
         state: screen.PageAreaState | None = None) -> screen.PageArea:
    return screen.page_show(settings, PORT, document, quote, page, state)


def test_show_a_range_draws_into_the_screen_folder(db, settings, contract) -> None:
    spans = spans_of(db, contract)
    start, end = range_of(spans, 3, 4)
    area = show(settings, contract, f"#{start}-{end}")
    assert area.image is not None
    assert Path(area.image).parent == pages_dir(settings)
    assert Path(area.image).is_file()
    assert "страница 1 из 3" in area.notes
    assert area.page == 1
    assert area.next_part is False and area.next_place is False
    assert area.state is not None and area.state.shown == 1


def test_show_a_phrase_absent_from_the_text_keeps_the_open_page(db, settings, contract) -> None:
    on_two = show(settings, contract, "", 2)
    assert on_two.page == 2
    area = show(settings, contract, "Такой фразы в договоре нет совсем", None, on_two.state)
    assert area.page == 2  # FR-004 (а): the page does not change
    assert NOT_FOUND in area.notes
    assert area.image is not None


def test_next_part_goes_round_the_parts(db, settings, contract) -> None:
    spans = spans_of(db, contract)
    last_of_one = max(i for i, s in enumerate(spans) if s[2] == 1)
    start, end = range_of(spans, last_of_one, last_of_one + 1)
    first = show(settings, contract, f"#{start}-{end}")
    assert first.next_part is True and first.page == 1
    second = screen.page_next_part(settings, PORT, first.state)
    assert second.page == 2 and second.next_part is True
    again = screen.page_next_part(settings, PORT, second.state)
    assert again.page == 1


def test_errors_become_a_note_without_traceback(db, settings, contract) -> None:
    area = show(settings, "D-9999")
    assert area.image is None
    assert "D-9999" in area.notes and "Traceback" not in area.notes
    blank = show(settings, "   ")
    assert blank.image is None and "номер документа" in blank.notes
    bad = show(settings, contract, "#9-3")
    assert bad.image is None and "диапазон" in bad.notes


def test_handlers_print_and_log_nothing_about_documents(
    db, settings, contract, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    spans = spans_of(db, contract)
    text = db.execute(
        "SELECT text FROM document_text WHERE document_id = %s", (contract,)
    ).fetchone()[0]
    start, end = range_of(spans, 3, 4)
    area = show(settings, contract, text[start:end])
    screen.page_next_part(settings, PORT, area.state)
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""
    for record in caplog.records:
        if record.levelno > logging.DEBUG:
            message = record.getMessage()
            assert contract not in message and text[start:end] not in message


def test_page_images_are_cleared_with_the_screen_folder(db, settings, contract) -> None:
    area = show(settings, contract)
    assert area.image is not None and Path(area.image).is_file()
    screen.clear_temp_dir(settings, PORT)  # what `ui` does at start and stop (12a)
    assert not Path(area.image).exists()


def test_screen_page_has_the_area_fields(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> None:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, html = get(run.url + "/")
    finally:
        assert run.stop() == 0
    assert status == 200
    for label in ("Документ", "Цитата", "Страница", "Показать"):
        assert label in html, label


@pytest.mark.parametrize("module", ["docreader.pageview", "docreader.highlight_eval"])
def test_view_modules_do_not_import_gradio(module: str) -> None:
    code = f"import sys, {module}; print('gradio' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "False"


def test_next_place_goes_round_the_places(db, settings, contract) -> None:  # T011
    from docreader.textnorm import locate

    text = db.execute(
        "SELECT text FROM document_text WHERE document_id = %s", (contract,)
    ).fetchone()[0]
    word = next(w for w in dict.fromkeys(text.split()) if len(w) > 5 and len(locate(text, w)) >= 2)
    count = len(locate(text, word))
    first = show(settings, contract, word)
    assert first.next_place is True and first.state.request.place == 1
    area = first
    for expected in [*range(2, count + 1), 1]:
        area = screen.page_next_place(settings, PORT, area.state)
        assert area.state.request.place == expected
        assert area.state.request.part == 1


def test_step_moves_one_page_and_stops_at_the_ends(settings, contract) -> None:  # T013
    first = show(settings, contract)
    assert first.page == 1 and "страница 1 из 3" in first.notes
    back = screen.page_step(settings, PORT, first.state, -1)
    assert back.page == 1
    assert "Страниц в документе: 3; страницы 0 нет." in back.notes
    two = screen.page_step(settings, PORT, first.state, +1)
    assert two.page == 2 and "страница 2 из 3" in two.notes
    three = screen.page_step(settings, PORT, two.state, +1)
    past = screen.page_step(settings, PORT, three.state, +1)
    assert past.page == 3
    assert "Страниц в документе: 3; страницы 4 нет." in past.notes
    assert screen.page_step(settings, PORT, None, +1).image is None


def test_page_field_jumps_and_keeps_the_quote(db, settings, contract) -> None:  # T013
    spans = spans_of(db, contract)
    last_of_one = max(i for i, s in enumerate(spans) if s[2] == 1)
    start, end = range_of(spans, last_of_one, last_of_one + 1)
    opened = show(settings, contract, f"#{start}-{end}")
    assert opened.page == 1
    jumped = screen.page_go(settings, PORT, opened.state, 2)
    assert jumped.page == 2
    assert jumped.state.request.quote == opened.state.request.quote
    stepped = screen.page_step(settings, PORT, jumped.state, +1)
    assert stepped.page == 3 and stepped.state.request.quote == opened.state.request.quote
    assert screen.page_go(settings, PORT, opened.state, None).page == 1


def test_page_field_has_no_bound_that_rejects_an_empty_field(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> None:
    """An empty «Страница» reaches the handler as 0; a Gradio `minimum` would reject it
    before the handler with a traceback (quickstart Б4 on the Mac, 2026-11-30)."""
    import json

    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    try:
        status, body = get(run.url + "/config")
    finally:
        assert run.stop() == 0
    assert status == 200
    numbers = [
        c for c in json.loads(body)["components"]
        if c.get("type") == "number" and c.get("props", {}).get("label") == "Страница"
    ]
    assert len(numbers) == 1
    assert numbers[0]["props"].get("minimum") is None


def test_empty_page_field_means_no_page(settings, contract) -> None:
    area = show(settings, contract, "", 0)
    assert area.page == 1 and area.image is not None
