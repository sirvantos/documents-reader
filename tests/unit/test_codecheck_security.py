"""Security checks of `scripts/codecheck.py`: DR101–DR106 (feature 15, research R-2, SC-005).

Each violation lives in a temporary project. Literals that would themselves trip the
checks in this file (addresses, keys, tokens) are assembled from parts.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.unit.test_codecheck import BASE_CONFIG, cc, findings, make_project

SCHEME = "https" + "://"
FOREIGN_URL = SCHEME + "api.example.org/v1"
KEY_HEADER = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
TOKENS = [
    "s" + "k-" + "A1b2C3d4E5f6G7h8I9j0K1l2",
    "gh" + "p_" + "a" * 36,
    "AK" + "IA" + "ABCDEFGHIJKLMNOP",
]


@pytest.fixture
def check(capsys: pytest.CaptureFixture[str]):  # type: ignore[no-untyped-def]
    def _check(pyproject: Path, *args: str) -> tuple[int, list[str]]:
        code = cc.main(["--config", str(pyproject), *args])
        return code, capsys.readouterr().out.splitlines()

    return _check


def with_modules(table: str, entries: dict[str, str]) -> str:
    lines = "".join(f'"{k}" = "{v}"\n' for k, v in entries.items())
    return BASE_CONFIG.replace(f"[tool.codecheck.{table}]\n", f"[tool.codecheck.{table}]\n{lines}")


# --- DR101: an address that is not on this machine -----------------------------------


@pytest.mark.parametrize("rel", ["src/pkg/a.py", "scripts/a.py", "tests/test_a.py"])
def test_foreign_address_is_found(tmp_path: Path, check, rel: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {rel: f'URL = "{FOREIGN_URL}"\n'})
    code, lines = check(pp)
    assert code == 1
    [line] = findings(lines, "DR101")
    assert line.startswith(f"{rel}:1:")


@pytest.mark.parametrize(
    "url",
    [
        SCHEME + "127.0.0.1:8080/v1",
        SCHEME + "localhost",
        "http" + "://[::1]:9/x",
        "http" + "://",  # a scheme prefix, no host
        "http" + "://{host}:{port}",  # a template: the host is checked at run time
    ],
)
def test_local_address_is_not_found(tmp_path: Path, check, url: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": f'URL = "{url}"\n'})
    code, lines = check(pp)
    assert code == 0, lines


def test_foreign_address_with_reason_is_accepted(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    src = f'URL = "{FOREIGN_URL}"  # noqa: DR101 — пример в справке, не вызывается\n'
    pp = make_project(tmp_path, {"src/pkg/a.py": src})
    assert check(pp)[0] == 0


def test_foreign_address_with_reasonless_exception_is_dr301(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"tests/test_a.py": f'URL = "{FOREIGN_URL}"  # noqa: DR101\n'})
    code, lines = check(pp)
    assert code == 1
    assert findings(lines, "DR301") and not findings(lines, "DR101")


# --- DR102: a network client outside network_modules ----------------------------------

CLIENTS = [
    "import httpx2\nc = httpx2.Client()\n",
    "import openai\nc = openai.OpenAI(base_url=u)\n",
    "import socket\ns = socket.create_connection((h, 80))\n",
    "from urllib.request import urlopen\nr = urlopen(u)\n",
    "import smtplib\ns = smtplib.SMTP(h)\n",
]


@pytest.mark.parametrize("source", CLIENTS)
def test_network_client_outside_list_is_found(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR102")) == 1, lines


@pytest.mark.parametrize("source", CLIENTS)
def test_network_client_in_listed_module_is_accepted(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    config = with_modules("network_modules", {"src/pkg/llm.py": "петлевой адрес модели"})
    pp = make_project(tmp_path, {"src/pkg/llm.py": source}, config)
    _code, lines = check(pp)
    assert not findings(lines, "DR102"), lines  # DR107 may still ask for trust_env=False


# --- DR103: a program that sends data off the machine ---------------------------------


@pytest.mark.parametrize(
    "source",
    [
        'import subprocess\nsubprocess.run(["scp", f, dest])\n',
        'import subprocess\nsubprocess.run("curl -T " + f, shell=True)\n',
        'import os\nos.system("rsync -a src dst")\n',
        'from subprocess import Popen\nPopen(["ssh", host, "cat"])\n',
    ],
)
def test_sending_program_is_found(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"scripts/a.py": source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR103")) == 1, lines


def test_local_program_is_not_found(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    source = 'import subprocess\nsubprocess.run(["git", "describe", "--always"])\n'
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    assert check(pp)[0] == 0


# --- DR106: a private key or a token ----------------------------------------------------


@pytest.mark.parametrize("rel", ["src/pkg/a.py", "tests/test_a.py"])
def test_private_key_is_found(tmp_path: Path, check, rel: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {rel: f'KEY = """{KEY_HEADER}\nabc\n"""\n'})
    code, lines = check(pp)
    assert code == 1
    assert findings(lines, "DR106"), lines


@pytest.mark.parametrize("token", TOKENS)
def test_token_shaped_string_is_found(tmp_path: Path, check, token: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"scripts/a.py": f'T = "{token}"\n'})
    code, lines = check(pp)
    assert code == 1
    assert findings(lines, "DR106"), lines


def test_token_with_reason_is_accepted(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    src = f'T = "{TOKENS[0]}"  # noqa: DR106 — выдуманный образец для теста\n'
    pp = make_project(tmp_path, {"tests/test_a.py": src})
    assert check(pp)[0] == 0


# --- DR104: writing files outside writer_modules (src and scripts) -----------------------

WRITES = [
    'from pathlib import Path\nPath(p).write_text("x")\n',
    'f = open(p, "w")\n',
    'f = open(p, mode="ab")\n',
    "import shutil\nshutil.copy2(a, b)\n",
    "p.unlink()\n",
    "p.mkdir(parents=True)\n",
    "import os\nos.makedirs(p)\n",
]


@pytest.mark.parametrize("rel", ["src/pkg/a.py", "scripts/a.py"])
@pytest.mark.parametrize("source", WRITES)
def test_write_outside_writer_modules_is_found(  # type: ignore[no-untyped-def]
    tmp_path: Path, check, rel: str, source: str
) -> None:
    pp = make_project(tmp_path, {rel: source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR104")) == 1, lines


@pytest.mark.parametrize("source", WRITES)
def test_write_in_writer_module_is_accepted(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    config = with_modules("writer_modules", {"src/pkg/a.py": "пишет отчёт в папку данных"})
    pp = make_project(tmp_path, {"src/pkg/a.py": source}, config)
    code, lines = check(pp)
    assert code == 0, lines


@pytest.mark.parametrize(
    "source",
    [
        "f = open(p)\n",
        'f = open(p, "rb")\n',
        'x = "a-b".replace("-", "+")\n',
        "t = Path(p).read_text()\n",
    ],
)
def test_reads_are_not_writes(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    code, lines = check(pp)
    assert code == 0, lines


def test_writes_in_tests_are_not_checked(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"tests/test_a.py": 'open(p, "w")\n'})
    assert check(pp)[0] == 0


# --- DR105: an own «inside the data folder» check instead of config.inside_data_dir ------

OWN_CHECKS = [
    "rel = path.resolve().relative_to(data_dir.resolve())\n",
    "ok = folder.is_relative_to(settings.data_dir)\n",
    "data = settings.data_dir.resolve()\nok = folder.is_relative_to(data)\n",
]


@pytest.mark.parametrize("source", OWN_CHECKS)
def test_own_data_folder_check_is_found(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/docreader/review.py": source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR105")) == 1, lines


@pytest.mark.parametrize("source", OWN_CHECKS)
def test_data_folder_check_in_config_is_accepted(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/docreader/config.py": source})
    assert check(pp)[0] == 0


def test_relative_to_other_folder_is_not_found(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": "rel = path.relative_to(repo_root)\n"})
    assert check(pp)[0] == 0


def test_listed_exceptions_include_module_reasons(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    config = with_modules("network_modules", {"src/pkg/llm.py": "петлевой адрес модели"})
    pp = make_project(tmp_path, {"src/pkg/llm.py": "x = 1\n"}, config)
    code, lines = check(pp, "--exceptions")
    assert code == 0
    assert any("src/pkg/llm.py" in line and "петлевой адрес модели" in line for line in lines)



# --- review of T020: wrappers and variables do not hide a sending program (M3) -----------


@pytest.mark.parametrize(
    "source",
    [
        'import subprocess\nsubprocess.run(["sh", "-c", "curl -T f host"])\n',
        'import subprocess\nsubprocess.run(["env", "A=1", "rsync", "a", "b"])\n',
        'import subprocess\ncmd = ["scp", f, dest]\nsubprocess.run(cmd)\n',
        'import subprocess\nsubprocess.run(["/usr/bin/rclone", "copy", a, b])\n',
        'import subprocess\nsubprocess.run(["git", "push", "origin"])\n',
        'import subprocess\nsubprocess.run("cat f | nc host 9", shell=True)\n',
    ],
)
def test_wrapped_or_stored_sending_program_is_found(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"scripts/a.py": source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR103")) == 1, lines


@pytest.mark.parametrize(
    "source",
    [
        'import subprocess\nsubprocess.run(["git", "describe", "--always"])\n',
        'import subprocess\ncmd = ["uv", "run", "docreader", "list"]\nsubprocess.run(cmd)\n',
    ],
)
def test_local_programs_stay_silent(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    assert check(pp)[0] == 0


# --- review of T020: a user part does not hide a foreign host (L9) -------------------------


@pytest.mark.parametrize(
    "url", ["http" + "://localhost:80@evil.example/x", "http" + "://127.0.0.1@evil.example"]
)
def test_user_part_does_not_hide_the_host(tmp_path: Path, check, url: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": f'URL = "{url}"\n'})
    _, lines = check(pp)
    assert findings(lines, "DR101"), lines


# --- review of T020: writes the first version did not see (F1) -----------------------------


@pytest.mark.parametrize(
    "source",
    [
        "f = open(p, mode)\n",
        "f = open(p, mode=m)\n",
        "import tempfile\nd = tempfile.mkdtemp()\n",
        "import tempfile\nf = tempfile.NamedTemporaryFile()\n",
        "import logging\nh = logging.FileHandler(p)\n",
        'from pathlib import Path\nPath.write_text(p, "x")\n',
    ],
)
def test_more_writes_are_found(tmp_path: Path, check, source: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR104")) == 1, lines


def test_args_keyword_is_read(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    source = 'import subprocess\nsubprocess.run(args=["scp", f, dest])\n'
    pp = make_project(tmp_path, {"scripts/a.py": source})
    _, lines = check(pp)
    assert len(findings(lines, "DR103")) == 1, lines


def test_write_cannot_be_silenced_by_noqa(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    source = 'open(p, "w")  # noqa: DR104 — a reason\n'
    pp = make_project(tmp_path, {"src/pkg/a.py": source})
    _, lines = check(pp)
    assert findings(lines, "DR104"), lines  # only writer_modules lifts DR104
