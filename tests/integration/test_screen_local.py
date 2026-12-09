"""The screen is reachable only from this machine and loads nothing from outside (T008).

Feature 12a, research R-7; FR-001–FR-003; SC-002, SC-003. The running screen is started
in a thread of the test (tests/integration/screen_fixtures.py). Everything the page
loads is followed: HTML `src`/`href`, inline styles, CSS `@import` and `url(...)`.
Plain strings inside script bundles are not counted: a URL in a JS string is not a load
(research R-7); what the browser really loads is checked on the analyst's Mac (Б3).
"""

# ruff: noqa: F811 - tests take the imported `start_ui` fixture as a parameter
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import urllib.error
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest

from tests.integration.screen_fixtures import (  # noqa: F401 - start_ui is a fixture
    Running,
    get,
    start_ui,
    wait_ready,
)

LOCAL_HOSTS = {"127.0.0.1", "localhost"}
MAX_RESOURCES = 400

_CSS_URL = re.compile(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)""", re.IGNORECASE)
_CSS_IMPORT = re.compile(r"""@import\s+(?:url\()?\s*['"]?([^'")\s;]+)""", re.IGNORECASE)


class _Refs(HTMLParser):
    """Collect the references an HTML page makes the browser load."""

    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []
        self.styles: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        for name in ("src", "href"):
            if a.get(name) and not (tag == "a" and name == "href"):
                self.refs.append(str(a[name]))
        if a.get("style"):
            self.styles.append(str(a["style"]))
        self._in_style = tag == "style"

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self.styles.append(data)


def css_refs(css: str) -> list[str]:
    # `@import url(x)` matches both patterns: keep each reference once, in order
    return list(dict.fromkeys(_CSS_IMPORT.findall(css) + _CSS_URL.findall(css)))


def html_refs(html: str) -> list[str]:
    parser = _Refs()
    parser.feed(html)
    refs = list(parser.refs)
    for style in parser.styles:
        refs += css_refs(style)
    return refs


def is_external(ref: str) -> bool:
    if ref.startswith(("data:", "blob:", "#", "about:", "javascript:")):
        return False
    parts = urlsplit(ref)
    if not parts.netloc:  # relative to the page
        return False
    return (parts.hostname or "") not in LOCAL_HOSTS


def crawl(base: str) -> tuple[list[str], list[str]]:
    """Fetch `/` and every same-origin resource it loads; return (fetched, external refs)."""
    queue, seen, external = [base + "/"], set[str](), []
    while queue and len(seen) < MAX_RESOURCES:
        url = queue.pop()
        if url in seen:
            continue
        seen.add(url)
        try:
            _, body = get(url)
        except urllib.error.HTTPError:
            continue  # a 404 loads nothing
        path = urlsplit(url).path
        if url == base + "/" or path.endswith(".html"):
            refs = html_refs(body)
        elif path.endswith(".css"):
            refs = css_refs(body)
        else:
            continue
        for ref in refs:
            if is_external(ref):
                external.append(f"{url} -> {ref}")
            elif not ref.startswith(("data:", "blob:", "#", "about:", "javascript:")):
                queue.append(urljoin(url, ref).split("#")[0])
    return sorted(seen), external


# --- the checker catches what it must catch (negative control) ------------------------


def test_checker_flags_external_font_and_cdn_import() -> None:
    html = (
        '<html><head><link rel="stylesheet" href="https://fonts.googleapis.com/css2?f=x">'  # noqa: DR101 — образец внешней ссылки, которую проверка экрана должна найти
        '<script src="//cdn.example.org/a.js"></script>'
        '<style>@import url(https://cdn.example.org/k.css);</style></head>'
        '<body><img src="/file=a.png"><a href="https://example.org">link</a></body></html>'
    )
    flagged = [r for r in html_refs(html) if is_external(r)]
    assert flagged == [
        "https://fonts.googleapis.com/css2?f=x",  # noqa: DR101 — образец внешней ссылки, которую проверка экрана должна найти
        "//cdn.example.org/a.js",
        "https://cdn.example.org/k.css",  # noqa: DR101 — образец внешней ссылки, которую проверка экрана должна найти
    ]
    css = "@import 'https://cdn.example.org/x.css'; .a{background:url(\"/static/a.svg\")}"  # noqa: DR101 — образец внешней ссылки, которую проверка экрана должна найти
    assert [r for r in css_refs(css) if is_external(r)] == ["https://cdn.example.org/x.css"]  # noqa: DR101 — образец внешней ссылки, которую проверка экрана должна найти


# --- the running screen ---------------------------------------------------------------


def _listening(port: int) -> list[str]:
    """Local addresses (hex, as in /proc/net/tcp*) of sockets listening on `port`."""
    found = []
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        if not os.path.exists(name):
            continue
        for line in Path(name).read_text().splitlines()[1:]:
            fields = line.split()
            addr, state = fields[1], fields[3]
            if state == "0A" and int(addr.rsplit(":", 1)[1], 16) == port:  # 0A = LISTEN
                found.append(addr.rsplit(":", 1)[0])
    return found


def _lan_addresses() -> list[str]:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except socket.gaierror:
        return []
    return sorted({i[4][0] for i in infos if not i[4][0].startswith("127.")})


@pytest.fixture
def running(
    cli_env: Callable[[str], None], database_url: str, start_ui
) -> Running:
    cli_env(database_url)
    run = start_ui()
    wait_ready(run)
    return run


@pytest.mark.skipif(not os.path.exists("/proc/net/tcp"), reason="Linux /proc only")
def test_listens_on_loopback_only(running: Running) -> None:
    addrs = _listening(running.port)
    assert addrs == ["0100007F"], addrs  # 127.0.0.1, nothing on 0.0.0.0 or ::


def test_refused_on_the_machines_network_address(running: Running) -> None:
    lan = _lan_addresses()
    if not lan:
        pytest.skip("no non-loopback address on this machine")
    # a child process: the test process forbids non-loopback sockets (conftest)
    code = (
        "import socket,sys\n"
        "s=socket.socket(); s.settimeout(2)\n"
        f"print(s.connect_ex(({lan[0]!r}, {running.port})))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() not in ("", "0"), out


def test_page_and_its_files_reference_nothing_outside(running: Running) -> None:
    fetched, external = crawl(running.url)
    assert any(u.endswith(".js") for u in fetched) or len(fetched) > 1, fetched
    assert external == []


def test_no_monitoring_or_api_surface(running: Running) -> None:
    for path in ("/monitoring",):
        with pytest.raises(urllib.error.HTTPError) as exc:
            get(running.url + path)
        assert exc.value.code in (403, 404), path


def test_safe_environment_in_the_server_process(running: Running) -> None:
    assert os.environ["GRADIO_ANALYTICS_ENABLED"] == "False"
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert os.environ["GRADIO_SHARE"] == "False"
    tmp = Path(os.environ["GRADIO_TEMP_DIR"])
    assert tmp.name == str(running.port)
    assert running.stop() == 0
