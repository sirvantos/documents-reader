"""The project's own code checks `scripts/codecheck.py` (feature 15, contracts/codecheck-cli.md).

Every violation is written into a temporary project under `tmp_path`, never into the
project's code. Paths in the config and in the output are relative to the folder of the
given `pyproject.toml`.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "codecheck.py"
spec = importlib.util.spec_from_file_location("codecheck", SCRIPT)
assert spec is not None and spec.loader is not None
cc = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cc  # @dataclass looks its module up there
spec.loader.exec_module(cc)

BASE_CONFIG = """\
[tool.ruff.lint]
select = ["E", "S"]
ignore = [
    "E501",
]

[tool.codecheck]
paths = ["src", "scripts"]
test_paths = ["tests"]
duplicate_tokens = 100

[tool.codecheck.network_modules]

[tool.codecheck.writer_modules]
"""


def make_project(tmp_path: Path, files: dict[str, str], config: str = BASE_CONFIG) -> Path:
    """Write `pyproject.toml` and the files; return the config path."""
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(config, encoding="utf-8")
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return pyproject


@pytest.fixture
def check(capsys: pytest.CaptureFixture[str]):  # type: ignore[no-untyped-def]
    def _check(pyproject: Path, *args: str) -> tuple[int, list[str]]:
        code = cc.main(["--config", str(pyproject), *args])
        out = capsys.readouterr().out
        return code, out.splitlines()

    return _check


def findings(lines: list[str], code: str) -> list[str]:
    """Finding lines of `code` (`путь:строка:столбец: КОД текст`), not lines that mention it."""
    return [line for line in lines if re.match(rf"^[^:]+:\d+:\d+: {code} ", line)]


# --- clean project, output format, exit codes ---------------------------------------


def test_clean_project_passes(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": "def f() -> int:\n    return 1\n"})
    code, lines = check(pp)
    assert code == 0
    assert lines[-1] == "== codecheck: находок нет"


def test_finding_line_format_and_exit_code(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/pkg/a.py": "x = 1\ny = f(x)  # noqa\n"})
    code, lines = check(pp)
    assert code == 1
    [line] = findings(lines, "DR301")
    assert line.startswith("src/pkg/a.py:2:")
    col = line.split(":")[2]
    assert col.isdigit() and int(col) >= 1
    assert lines[-1].startswith("== codecheck: 1 ")  # «1 находка»


def test_only_configured_paths_are_walked(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"other/a.py": "y = 1  # noqa\n", "src/b.py": "z = 2\n"})
    code, lines = check(pp)
    assert code == 0, lines


# --- DR301: exceptions need codes and a reason ---------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "x = q()  # noqa",
        "x = q()  # noqa: S608",
        "x = q()  # noqa: S608, S607",
        "x = q()  # noqa: S608 —",
        "x = q()  # type: ignore",
        "x = q()  # type: ignore[index]",
    ],
)
def test_reasonless_exception_in_program_is_found(tmp_path: Path, check, line: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": line + "\n"})
    code, lines = check(pp)
    assert code == 1
    assert len(findings(lines, "DR301")) == 1, lines


@pytest.mark.parametrize(
    "line",
    [
        "x = q()  # noqa: S608 — константы кода",
        "x = q()  # noqa: S608 - SQL from code constants",
        "x = q()  # noqa: S608, S607: git describe, fixed program",
        "x = q()  # type: ignore[index]  # fetchone after INSERT … RETURNING",
    ],
)
def test_exception_with_reason_is_accepted(tmp_path: Path, check, line: str) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"scripts/a.py": line + "\n"})
    code, lines = check(pp)
    assert code == 0, lines


def test_noqa_inside_a_string_is_not_an_exception(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": 'TEXT = "# noqa"\n'})
    code, lines = check(pp)
    assert code == 0, lines


def test_tests_are_checked_only_for_their_codes(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(
        tmp_path,
        {
            "tests/test_a.py": (
                "import os  # noqa: E402\n"
                "x = 1  # type: ignore\n"
                'password = "p"  # noqa: S105\n'
                + 'URL = "https:'
                + '//example.org"  # noqa: DR101\n'
            )
        },
    )
    code, lines = check(pp)
    assert code == 1
    found = findings(lines, "DR301")
    assert [line.split(":")[1] for line in found] == ["3", "4"], lines


# --- rule-level exceptions in pyproject.toml ------------------------------------------


def test_ruff_security_ignore_needs_a_comment(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    config = BASE_CONFIG.replace(
        'ignore = [\n    "E501",\n]',
        'ignore = [\n    "E501",\n    # assert only narrows types here\n'
        '    "S101",\n    "S311",\n]',
    )
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"}, config)
    code, lines = check(pp)
    assert code == 1
    [line] = findings(lines, "DR301")
    assert line.startswith("pyproject.toml:")
    assert "S311" in line


def test_ruff_per_file_ignores_need_a_comment(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    config = BASE_CONFIG + (
        '\n[tool.ruff.lint.per-file-ignores]\n"tests/**" = [\n'
        '    "S101",  # tests assert by design\n    "S608",\n]\n'
    )
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"}, config)
    code, lines = check(pp)
    assert code == 1
    [line] = findings(lines, "DR301")
    assert "S608" in line


@pytest.mark.parametrize(
    "bad",
    [
        BASE_CONFIG.replace("[tool.codecheck]\n", "[tool.other]\n"),
        BASE_CONFIG.replace("duplicate_tokens = 100", 'duplicate_tokens = "сто"'),
        BASE_CONFIG.replace(
            "[tool.codecheck.writer_modules]\n",
            '[tool.codecheck.writer_modules]\n"src/a.py" = ""\n',
        ),
        BASE_CONFIG.replace(
            "[tool.codecheck.network_modules]\n",
            '[tool.codecheck.network_modules]\n"src/a.py" = "  "\n',
        ),
    ],
)
def test_bad_config_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str], bad: str) -> None:
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"}, bad)
    assert cc.main(["--config", str(pp)]) == 2
    captured = capsys.readouterr()
    message = captured.err + captured.out
    assert any("а" <= ch <= "я" for ch in message.lower())  # a Russian message


# --- --exceptions lists every exception with its reason (FR-004) ---------------------


def test_exceptions_lists_inline_and_rule_level(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    config = BASE_CONFIG.replace(
        'ignore = [\n    "E501",\n]',
        'ignore = [\n    "E501",\n    "S101",  # assert only narrows types here\n]',
    ).replace(
        "[tool.codecheck.writer_modules]\n",
        '[tool.codecheck.writer_modules]\n"src/w.py" = "пишет отчёт в папку данных"\n',
    )
    pp = make_project(
        tmp_path,
        {"src/a.py": "x = q()  # noqa: S608 — константы кода\n", "src/w.py": "y = 1\n"},
        config,
    )
    code, lines = check(pp, "--exceptions")
    assert code == 0
    text = "\n".join(lines)
    assert "src/a.py:1" in text and "S608" in text and "константы кода" in text
    assert "S101" in text and "assert only narrows types here" in text
    assert "src/w.py" in text and "пишет отчёт в папку данных" in text


# --- DR201: duplicates (research R-3, data-model §4) --------------------------------------

DUP_CONFIG = BASE_CONFIG.replace("duplicate_tokens = 100", "duplicate_tokens = 30")

FRAGMENT = '''\
def total(items, rate):
    result = 0
    for item in items:
        if item.price > 10:
            result += item.price * rate
        else:
            result -= item.count
    return round(result, 2)
'''

RENAMED = '''\
def summa(rows, factor):
    acc = 0
    for row in rows:
        if row.cost > 99:
            acc += row.cost * factor
        else:
            acc -= row.qty
    return round(acc, 5)
'''

OTHER = '''\
def unrelated(a):
    return [a, a * 2]
'''


def test_copy_in_another_module_is_one_finding_naming_both_places(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(
        tmp_path, {"src/a.py": FRAGMENT, "src/b.py": OTHER + "\n\n" + FRAGMENT}, DUP_CONFIG
    )
    code, lines = check(pp)
    assert code == 1
    [line] = findings(lines, "DR201")
    assert "src/a.py:1-8" in line and "src/b.py:5-12" in line, line
    assert re.search(r"\d+ лексем", line), line


def test_copy_with_renamed_names_and_literals_is_found(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"scripts/a.py": FRAGMENT, "src/b.py": RENAMED}, DUP_CONFIG)
    _, lines = check(pp)
    assert len(findings(lines, "DR201")) == 1, lines


def test_two_copies_in_one_file_are_found(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": FRAGMENT + "\n\n" + RENAMED}, DUP_CONFIG)
    _, lines = check(pp)
    [line] = findings(lines, "DR201")
    assert "src/a.py:1-8" in line and "src/a.py:11-18" in line, line


def test_copy_shorter_than_threshold_is_not_found(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": OTHER, "src/b.py": OTHER}, DUP_CONFIG)
    code, lines = check(pp)
    assert code == 0, lines


def test_comments_docstrings_and_imports_do_not_count(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    shared = (
        '"""' + " ".join(f"word{i}" for i in range(60)) + '"""\n'
        + "".join(f"import mod{i}\nfrom pkg{i} import name{i}\n" for i in range(10))
        + "".join(f"# comment {i} with several more words in it\n" for i in range(10))
    )
    pp = make_project(
        tmp_path, {"src/a.py": shared + OTHER, "src/b.py": shared + "x = 1\n"}, DUP_CONFIG
    )
    code, lines = check(pp)
    assert code == 0, lines


def test_exception_with_reason_on_a_line_of_either_place(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    marked = FRAGMENT.replace(
        "    result = 0\n", "    result = 0  # noqa: DR201 — две разные формулы, совпадение формы\n"
    )
    for files in ({"src/a.py": marked, "src/b.py": FRAGMENT},
                  {"src/a.py": FRAGMENT, "src/b.py": marked}):
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        root.mkdir()
        code, lines = check(make_project(root, files, DUP_CONFIG))
        assert code == 0, lines


def test_exception_without_reason_is_dr301(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    marked = FRAGMENT.replace("    result = 0\n", "    result = 0  # noqa: DR201\n")
    pp = make_project(tmp_path, {"src/a.py": marked, "src/b.py": FRAGMENT}, DUP_CONFIG)
    code, lines = check(pp)
    assert code == 1
    assert findings(lines, "DR301") and not findings(lines, "DR201"), lines


def test_tests_are_not_searched_for_duplicates(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    files = {"tests/test_a.py": FRAGMENT, "tests/test_b.py": FRAGMENT, "src/c.py": FRAGMENT}
    pp = make_project(tmp_path, files, DUP_CONFIG)
    code, lines = check(pp)
    assert code == 0, lines


def test_duplicates_report(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    marked = RENAMED.replace("    acc = 0\n", "    acc = 0  # noqa: DR201 — разные данные\n")
    files = {"src/a.py": FRAGMENT, "src/b.py": FRAGMENT, "scripts/c.py": marked + OTHER}
    pp = make_project(tmp_path, files, DUP_CONFIG)
    code, lines = check(pp, "--duplicates")
    assert code == 0
    head = lines[0]
    assert head.startswith("порог 30 лексем; пар ")
    match = re.search(
        r"пар (\d+) \(из них с исключением (\d+)\); доля (\d+,\d)% лексем src\+scripts", head
    )
    assert match, head
    pairs, exempt, share = int(match[1]), int(match[2]), float(match[3].replace(",", "."))
    assert pairs >= 2 and exempt >= 1
    assert 0 < share <= 100
    assert any("src/a.py" in line and "src/b.py" in line for line in lines[1:]), lines


# --- review of T020: odd input does not pass silently (F3, F4, F8, F10) -------------------


def test_missing_path_argument_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"})
    assert cc.main(["--config", str(pp), str(tmp_path / "src" / "typo.py")]) == 2
    assert "typo.py" in capsys.readouterr().err


def test_unreadable_file_is_a_finding_not_a_crash(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"})
    (tmp_path / "src" / "b.py").write_bytes(b"x = '\xff\xfe'\n")
    code, lines = check(pp)
    assert code == 1
    assert any(line.startswith("src/b.py:") and ": DR000 " in line for line in lines), lines


def test_bom_file_is_read(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"})
    (tmp_path / "src" / "b.py").write_bytes("﻿y = 2\n".encode())
    code, lines = check(pp)
    assert code == 0, lines


def test_codes_alone_are_not_a_reason(tmp_path: Path, check) -> None:  # type: ignore[no-untyped-def]
    pp = make_project(tmp_path, {"src/a.py": "x = q()  # noqa: S608 S101\n"})
    code, lines = check(pp)
    assert code == 1
    assert findings(lines, "DR301"), lines


def test_listed_module_must_exist(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = BASE_CONFIG.replace(
        "[tool.codecheck.writer_modules]\n",
        '[tool.codecheck.writer_modules]\n"src/gone.py" = "пишет отчёт"\n',
    )
    pp = make_project(tmp_path, {"src/a.py": "x = 1\n"}, config)
    assert cc.main(["--config", str(pp)]) == 2
    assert "src/gone.py" in capsys.readouterr().err
