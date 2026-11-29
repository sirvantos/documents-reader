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
import time
import webbrowser
from pathlib import Path
from typing import Any, Protocol

from docreader import db, registry, screenview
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


def load_page(settings: Settings) -> dict[str, str]:
    """Text of every area, computed on each page load (FR-005, FR-006, FR-013)."""
    areas = ("questions", "documents", "fields", "page")
    try:
        conn = db.connect(settings)
        try:
            count = len(registry.list_documents(conn))
        finally:
            conn.close()
        statuses = screenview.service_statuses(settings)
    except DocreaderError as exc:  # the database went away after the start
        return {area: str(exc) for area in areas}
    view = screenview.build_screen_view(count, statuses)
    return {a.area: a.message for a in view.areas}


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
        with gr.Row():
            with gr.Column(scale=1):
                with gr.Tabs():
                    with gr.Tab("Вопросы"):
                        area("questions")
                    with gr.Tab("Документы"):
                        area("documents")
                        area("fields")
            with gr.Column(scale=1):
                area("page")
        names = list(texts)

        def refresh() -> list[str]:
            page = load_page(settings)
            return [page[n] for n in names]

        app.load(refresh, inputs=None, outputs=[texts[n] for n in names])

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
