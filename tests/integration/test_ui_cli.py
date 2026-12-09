"""`docreader ui` — start, stop, errors and the page-load handler (feature 12a, T006).

Contract: specs/013-web-screen-shell/contracts/cli.md; FR-004, FR-012–FR-015; scenario 1.
The server runs in a thread of the test process. Ctrl+C is simulated by replacing
`screen._wait_for_stop` (the call that blocks while the screen serves) with a function
that waits for the test and then raises KeyboardInterrupt.
"""

# ruff: noqa: F811 - tests take the imported `start_ui` fixture as a parameter
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from docreader import screen
from docreader.config import load_settings
from docreader.errors import EnvironmentProblem
from tests.integration.screen_fixtures import (  # noqa: F401 - start_ui is a fixture
    ADD_HINT,
    TABS,
    TITLES,
    free_port,
    get,
    start_ui,
    table_counts,
    wait_ready,
)
from tests.synthetic import make_pdfs as mk


def test_start_serves_layout_and_stops_cleanly(
    cli_env: Callable[[str], None], database_url: str, data_dir: Path, start_ui
) -> None:
    cli_env(database_url)
    before_counts = table_counts(database_url)
    threads_before = set(threading.enumerate())
    run = start_ui()
    wait_ready(run)

    first = run.out.getvalue().splitlines()[0]
    assert first == (
        f"Экран: http://127.0.0.1:{run.port} — только на этой машине; остановить — Ctrl+C"
    )
    status, html = get(run.url + "/")
    assert status == 200
    for text in TITLES + TABS:
        assert text in html, text
    with ThreadPoolExecutor(2) as pool:  # two browser tabs
        statuses = [f.result()[0] for f in [pool.submit(get, run.url + "/") for _ in range(2)]]
    assert statuses == [200, 200]

    assert run.stop() == 0
    assert run.out.getvalue().rstrip().splitlines()[-1] == "Экран остановлен"
    assert len(run.out.getvalue().splitlines()) == 2  # the address line and the stop line
    assert screen.port_free(run.port)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        left = [t for t in threading.enumerate() if t not in threads_before and t.is_alive()]
        if not left:
            break
        time.sleep(0.2)
    assert not left, f"server threads left: {[t.name for t in left]}"
    tmp = screen.screen_temp_dir(load_settings(), run.port)
    assert tmp.is_dir() and not any(tmp.iterdir())
    assert table_counts(database_url) == before_counts  # FR-015
    for stream in (run.out.getvalue(), run.err.getvalue()):  # FR-011: no request log
        assert "GET /" not in stream and "HTTP/1.1" not in stream
        assert "Traceback" not in stream


def test_open_flag_opens_the_browser_once(
    cli_env: Callable[[str], None],
    database_url: str,
    start_ui,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli_env(database_url)
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    run = start_ui("--open")
    wait_ready(run)
    assert run.stop() == 0
    assert opened == [run.url]


def test_without_open_flag_no_browser(
    cli_env: Callable[[str], None],
    database_url: str,
    start_ui,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli_env(database_url)
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    run = start_ui()
    wait_ready(run)
    assert run.stop() == 0
    assert opened == []


@pytest.fixture
def no_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(app: object, port: int) -> None:
        raise AssertionError("Gradio must not be started")

    monkeypatch.setattr(screen, "launch_local", forbidden)


def test_busy_port_is_refused(cli, no_launch) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:  # noqa: DR102 — bind на 127.0.0.1: занятый порт для проверки отказа
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        result = cli("ui", "--port", port)
    assert result.exit_code == 2
    assert result.stderr.strip() == (
        f"Порт {port} занят — укажите другой: docreader ui --port N "
        "или [screen] port в settings.toml"
    )


@pytest.mark.parametrize("port", ["80", "1023", "65536"])
def test_port_out_of_range(cli, no_launch, port: str) -> None:
    result = cli("ui", "--port", port)
    assert result.exit_code == 1
    assert result.stderr.strip() == "Порт должен быть от 1024 до 65535"


def test_schema_not_current(cli_on, empty_database_url: str, no_launch) -> None:
    result = cli_on(empty_database_url)("ui", "--port", free_port())
    assert result.exit_code == 2
    assert result.stderr.strip()


def test_database_unreachable(cli_on, no_launch) -> None:
    result = cli_on("postgresql:///docreader_no_such_db_12a")("ui", "--port", free_port())
    assert result.exit_code == 2
    assert result.stderr.strip()


def test_no_data_dir(cli, no_launch, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCREADER_DATA_DIR")
    result = cli("ui", "--port", free_port())
    assert result.exit_code == 2
    assert result.stderr.strip()


# --- the page-load handler, called directly (no browser on this server) --------------


def test_load_page_empty_registry_and_after_add(cli, tmp_path: Path) -> None:
    settings = load_settings()
    page = screen.load_page(settings)
    assert set(page) == {"questions", "documents", "fields", "queue", "page"}
    for area in ("documents", "fields", "queue", "page"):
        assert ADD_HINT in page[area], area

    folder = tmp_path / "in"
    folder.mkdir()
    mk.make_digital(folder / "a.pdf", pages=1, text_seed="one")
    assert cli("add", folder).exit_code == 0
    page = screen.load_page(settings)
    for area in ("documents", "fields", "queue", "page"):
        assert ADD_HINT not in page[area], area
    assert "a.pdf" not in "".join(page.values())  # no document names in 12a


def test_load_page_database_gone_after_start(
    cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings()

    def gone(*args: object, **kwargs: object) -> None:
        raise EnvironmentProblem("Не удалось подключиться к базе данных — проверьте сервер")

    monkeypatch.setattr("docreader.db.connect", gone)
    page = screen.load_page(settings)
    assert set(page) == {"questions", "documents", "fields", "queue", "page"}
    for text in page.values():
        assert "Не удалось подключиться к базе данных" in text
        assert "Traceback" not in text


def test_load_page_services_forbidden_on_this_machine(cli) -> None:
    # T009: DOCREADER_FORBID_MODELS=1 (autouse fixture) — no model is called
    page = screen.load_page(load_settings())
    q = page["questions"]
    for name in ("языковая модель", "модель поиска", "реранкер"):
        assert name in q, name
    assert "не запускается" in q
    for area in ("documents", "fields", "queue", "page"):
        assert ADD_HINT in page[area], area
