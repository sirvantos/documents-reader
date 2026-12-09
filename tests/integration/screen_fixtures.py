"""Shared helpers of the web screen tests (feature 12a): run `docreader ui` in a thread.

Ctrl+C is simulated by replacing `screen._wait_for_stop` (the call that blocks while the
screen serves) with a function that waits for the test and then raises KeyboardInterrupt.
"""

from __future__ import annotations

import contextlib
import io
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import psycopg
import pytest

from docreader import cli, screen

TITLES = ["Вопросы и ответы", "Список документов", "Таблица полей", "Просмотр страницы"]
TABS = ["Вопросы", "Документы"]
ADD_HINT = "docreader add ПАПКА"
START_TIMEOUT_S = 90.0


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:  # noqa: DR102 — bind на 127.0.0.1: поиск свободного порта
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def get(url: str, timeout: float = 10.0) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: DR102 — запрос к экрану на 127.0.0.1, поднятому тестом
        return resp.status, resp.read().decode("utf-8", "replace")


def table_counts(database_url: str) -> dict[str, int]:
    with psycopg.connect(database_url) as conn:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1"
            )
        ]
        return {n: conn.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}


@dataclass
class Running:
    port: int
    thread: threading.Thread
    release: threading.Event
    out: io.StringIO
    err: io.StringIO
    result: dict[str, int] = field(default_factory=dict)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> int:
        self.release.set()
        self.thread.join(timeout=60)
        assert not self.thread.is_alive(), "the ui command did not return after Ctrl+C"
        return self.result["code"]


@pytest.fixture
def start_ui(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., Running]]:
    started: list[Running] = []

    def start(*extra: str, port: int | None = None) -> Running:
        port = port or free_port()
        release = threading.Event()

        def fake_wait() -> None:
            release.wait(timeout=300)
            raise KeyboardInterrupt

        monkeypatch.setattr(screen, "_wait_for_stop", fake_wait)
        out, err = io.StringIO(), io.StringIO()
        run = Running(port, threading.Thread(), release, out, err)

        def target() -> None:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                run.result["code"] = cli.main(["ui", "--port", str(port), *extra])

        run.thread = threading.Thread(target=target, daemon=True)
        run.thread.start()
        started.append(run)
        return run

    yield start
    for run in started:
        run.release.set()
        run.thread.join(timeout=60)


def wait_ready(run: Running) -> None:
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if not run.thread.is_alive():
            pytest.fail(f"ui exited early: {run.result} {run.err.getvalue()!r}")
        try:
            # the address line is printed right after the server starts answering
            if get(run.url + "/", timeout=2)[0] == 200 and run.out.getvalue():
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.25)
    pytest.fail("the screen did not answer in time")
