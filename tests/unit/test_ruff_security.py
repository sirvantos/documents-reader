"""ruff's security rules `S` with the project's configuration (feature 15, FR-001, FR-013).

The violations are written into a temporary project that carries a copy of the project's
`pyproject.toml`; ruff runs there, so `per-file-ignores` patterns apply as in the repository.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def ruff_codes(tmp_path: Path, rel: str, source: str) -> list[str]:
    """Codes ruff reports for one file placed at `rel` in a copy of the project config."""
    shutil.copy(REPO / "pyproject.toml", tmp_path / "pyproject.toml")
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--output-format", "concise",
         "--exit-zero", rel],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    codes = []
    for line in result.stdout.splitlines():
        parts = line.split(": ", 1)
        if len(parts) == 2 and parts[1][:1].isalpha():
            codes.append(parts[1].split()[0])
    return codes


SQL_FROM_DATA = """\
    def find(conn, name):
        return conn.execute(f"SELECT id FROM document WHERE original_name = '{name}'")
"""

SHELL_WITH_INPUT = """\
    import subprocess


    def run(cmd_from_input):
        subprocess.run(cmd_from_input, shell=True)
"""

PASSWORD = 'password = "hunter2"\n'  # noqa: S105 — the sample the rule must catch

ASSERTS = """\
    def test_x():
        assert 1 + 1 == 2
"""


def test_sql_built_from_data_is_found_in_program(tmp_path: Path) -> None:
    assert "S608" in ruff_codes(tmp_path, "src/pkg/a.py", SQL_FROM_DATA)


def test_shell_command_with_input_is_found_in_program(tmp_path: Path) -> None:
    codes = ruff_codes(tmp_path, "scripts/a.py", SHELL_WITH_INPUT)
    assert "S602" in codes or "S603" in codes, codes


@pytest.mark.parametrize("rel", ["src/pkg/a.py", "scripts/a.py", "tests/unit/test_a.py"])
def test_hardcoded_password_is_found_everywhere(tmp_path: Path, rel: str) -> None:
    assert "S105" in ruff_codes(tmp_path, rel, PASSWORD)


def test_tests_are_softer(tmp_path: Path) -> None:
    source = textwrap.dedent(ASSERTS) + "\n\n" + textwrap.dedent(SQL_FROM_DATA)
    codes = ruff_codes(tmp_path, "tests/unit/test_a.py", source)
    assert not [c for c in codes if c.startswith("S")], codes


def test_exception_with_reason_silences_the_rule(tmp_path: Path) -> None:
    source = SQL_FROM_DATA.replace(
        "'{name}'\")", "'{name}'\")  # noqa: S608 — case of the check itself"
    )
    assert "S608" not in ruff_codes(tmp_path, "src/pkg/a.py", source)
