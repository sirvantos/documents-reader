"""Privacy guards of the web screen (feature 12a, research R-2, R-3; FR-001, -003, -008, -011).

No Gradio server is started here: `launch_local` gets a fake app that records what it was
launched with. The import checks run in a child interpreter so that this process's
`sys.modules` (where other tests may have imported gradio) does not hide a leak.
"""

from __future__ import annotations

import inspect
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from docreader import screen
from docreader.config import Settings


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", database_url="postgresql:///unused")


class FakeApp:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def launch(self, *args: Any, **kwargs: Any) -> tuple[None, str, str]:
        assert not args, "launch must be called with keyword arguments only"
        self.calls.append(kwargs)
        return None, "http://127.0.0.1:1", ""


def test_host_is_loopback_constant() -> None:
    assert screen.HOST == "127.0.0.1"


def test_launch_local_pins_every_risky_parameter() -> None:
    app = FakeApp()
    screen.launch_local(app, 8123)
    assert len(app.calls) == 1
    kw = app.calls[0]
    assert kw["server_name"] == "127.0.0.1"
    assert kw["server_port"] == 8123
    assert kw["share"] is False
    assert kw.get("auth") is None
    assert kw["quiet"] is True
    assert kw["footer_links"] == []
    # defaults of None would turn these on (monitoring endpoint) or read them from env
    for off in ("mcp_server", "ssr_mode", "pwa", "enable_monitoring", "run_history", "inbrowser"):
        assert kw[off] is False, off
    assert kw["strict_cors"] is True
    assert kw["prevent_thread_lock"] is True
    # F-014: only the screen's own Host names are served (DNS rebinding)
    (middleware,) = kw["app_kwargs"]["middleware"]
    assert middleware.cls.__name__ == "TrustedHostMiddleware"
    assert middleware.kwargs == {"allowed_hosts": ["127.0.0.1", "localhost"]}


def test_launch_local_has_no_host_parameter() -> None:
    params = set(inspect.signature(screen.launch_local).parameters)
    assert params == {"app", "port", "theme"}  # the address is never a parameter


def test_prepare_environment_overrides_outside_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GRADIO_ANALYTICS_ENABLED", "True")
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "0")
    monkeypatch.setenv("GRADIO_SHARE", "True")
    monkeypatch.setenv("GRADIO_SERVER_NAME", "0.0.0.0")
    monkeypatch.setenv("GRADIO_MCP_SERVER", "True")
    monkeypatch.setenv("GRADIO_SSR_MODE", "True")
    monkeypatch.setenv("GRADIO_TEMP_DIR", "/tmp/elsewhere")
    settings = _settings(tmp_path)
    screen.prepare_environment(settings, 8123)
    assert os.environ["GRADIO_ANALYTICS_ENABLED"] == "False"
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert os.environ["GRADIO_SHARE"] == "False"
    assert os.environ["GRADIO_SERVER_NAME"] == "127.0.0.1"
    assert os.environ["GRADIO_MCP_SERVER"] == "False"
    assert os.environ["GRADIO_SSR_MODE"] == "False"
    assert os.environ["GRADIO_TEMP_DIR"] == str(screen.screen_temp_dir(settings, 8123))


def test_temp_dir_is_inside_data_dir_and_per_port(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    a = screen.screen_temp_dir(settings, 8123)
    b = screen.screen_temp_dir(settings, 8124)
    assert a != b
    assert a.resolve().is_relative_to(settings.data_dir.resolve())
    assert b.resolve().is_relative_to(settings.data_dir.resolve())


def test_clear_temp_dir_touches_only_its_port(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    mine = screen.screen_temp_dir(settings, 8123)
    other = screen.screen_temp_dir(settings, 8124)
    for d in (mine, other):
        (d / "sub").mkdir(parents=True)
        (d / "sub" / "f.png").write_bytes(b"x")
    screen.clear_temp_dir(settings, 8123)
    assert mine.is_dir() and not any(mine.iterdir())
    assert (other / "sub" / "f.png").exists()


def test_port_free() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:  # noqa: DR102 — bind на 127.0.0.1: проверка пробы порта
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        assert screen.port_free(busy) is False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:  # noqa: DR102 — bind на 127.0.0.1: проверка пробы порта
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    assert screen.port_free(free) is True


@pytest.mark.parametrize("module", ["docreader.screen", "docreader.cli"])
def test_import_does_not_load_gradio(module: str) -> None:
    code = f"import sys, {module}; print('gradio' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == "False"
