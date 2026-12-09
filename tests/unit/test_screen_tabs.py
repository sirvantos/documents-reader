"""Each tab of the screen is built by its own function and its handlers can be called by name
(feature 15, F-032). No server is started: the tabs are built inside `gr.Blocks()` after
`prepare_environment`; the database is never opened by the handlers called here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from docreader import screen
from docreader.config import Settings


@pytest.fixture
def ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("DOCREADER_FORBID_MODELS", "1")
    # prepare_environment writes os.environ directly: register every variable it (or Gradio,
    # for HF_HUB_DISABLE_TELEMETRY) sets, so that teardown restores them for later tests
    for name in (*screen._SAFE_ENV, "GRADIO_TEMP_DIR"):
        monkeypatch.setenv(name, "")
    settings = Settings(data_dir=tmp_path / "data", database_url="postgresql:///unused")
    screen.prepare_environment(settings, 8999)
    import gradio as gr

    titles = {a.area: a.title for a in screen.screenview.build_screen_view(0, []).areas}
    app = gr.Blocks(analytics_enabled=False)
    with app:
        yield screen._Screen(settings, 8999, app, screen._page_parts(), titles)


def test_questions_tab_builds_and_its_busy_handler_switches_the_input_off(ui: Any) -> None:
    tab = screen._questions_tab(ui)
    assert ui.questions is tab
    assert len(tab.inputs_ui) == 2
    off, off_again, message = tab.on_busy()
    assert off["interactive"] is False and off_again["interactive"] is False
    assert message == "Ответ формируется…"
    tab.wire()


def test_documents_tab_filter_handler(ui: Any) -> None:
    screen._questions_tab(ui)
    tab = screen._documents_tab(ui)
    shown, cells, note = tab.on_filter((), "нет такого")
    assert shown == () and cells == [] and note == ""  # nothing to filter: no note


def test_queue_tab_builds_and_its_outputs_end_with_the_page_view(ui: Any) -> None:
    tab = screen._queue_tab(ui)
    assert tab.outputs[-len(ui.page.link_outputs):] == ui.page.link_outputs
    tab.wire()


def test_intake_tab_stop_handler_reads_the_job_view(ui: Any) -> None:
    screen._questions_tab(ui)
    screen._documents_tab(ui)
    tab = screen._intake_tab(ui)
    outputs = tab.on_stop()
    assert len(outputs) == len(tab.shown)
