"""F-014 (feature 15, T060): the screen answers only to its own address (DNS rebinding).

Gradio 6.32 checks the `Origin` of a request only against a `Host` that is a local name
(`route_utils.CustomCORSMiddleware.is_valid_origin`); it never checks the `Host` itself. A
page of another site whose name is made to resolve to 127.0.0.1 is then same-origin for the
browser and could read and change the screen (it writes the analyst's decisions). The screen
therefore accepts only `Host: 127.0.0.1` or `localhost` (any port), refused otherwise with
400. Written by the main session before the code (test-first): the implementer must not
change it.
"""

# ruff: noqa: F811 - tests take imported fixtures as parameters
from __future__ import annotations

import http.client
from collections.abc import Callable
from typing import Any

import pytest

from tests.integration.screen_fixtures import start_ui, wait_ready  # noqa: F401


def _status(port: int, host: str, path: str = "/config", method: str = "GET") -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)  # noqa: DR102 — запрос к экрану на 127.0.0.1, поднятому тестом
    try:
        body = "{}" if method == "POST" else None
        headers = {"Host": host, "Content-Type": "application/json"} if body else {"Host": host}
        conn.request(method, path, body=body, headers=headers)
        return conn.getresponse().status
    finally:
        conn.close()


@pytest.fixture
def port(
    cli_env: Callable[[str], None], database_url: str, start_ui: Callable[..., Any]
) -> Any:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    yield run.port
    assert run.stop() == 0


def test_own_addresses_are_served(port: int) -> None:
    for host in (f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1"):
        assert _status(port, host) == 200, host


@pytest.mark.parametrize(
    "host", ["attacker.example:{port}", "attacker.example", "127.0.0.1.attacker.example:{port}"]
)
def test_foreign_host_is_refused(port: int, host: str) -> None:
    assert _status(port, host.format(port=port)) == 400
    assert _status(port, host.format(port=port), "/") == 400


def test_foreign_host_cannot_post_to_the_queue(port: int) -> None:
    assert _status(port, "attacker.example", "/gradio_api/queue/join", "POST") == 400


def test_empty_host_is_refused(port: int) -> None:
    assert _status(port, "") == 400
