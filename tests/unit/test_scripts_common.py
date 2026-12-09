"""F-018, F-019 (feature 15, T062): `scripts/_common.py`, the helpers the scripts shared as copies.

- `read_env(path)`: KEY=VALUE lines of an env file — the rules of the `quickstart_*` copy
  (surrounding quotes removed, `export ` dropped, comments, blank lines and lines without `=`
  skipped); the `make_*_questions` scripts now read the file by the same rules;
- `read_questions(path, make)`: the `[[question]]` entries of a TOML file, each turned into a
  question by `make(number, entry)`, numbered from 1; `QuestionsFileError` with the same texts;
- `write_set(out, text, force=...)`: writes a file, refuses to overwrite without `force`
  (`OutputExists`), creates the folder;
- `run_survey(name, title, load, summarize, description=..., argv=...)`: the `main` of the
  `survey_*` scripts — settings, database, the report `reports/survey-<name>-<time>.txt` and
  the «Этот текст можно отправить агенту.» line; a settings or database problem → exit 1.

Written by the main session before the code (test-first): the implementer must not change it.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from docreader.errors import EnvironmentProblem

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "_common.py"
spec = importlib.util.spec_from_file_location("_common", SCRIPT)
assert spec is not None and spec.loader is not None
common = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = common
spec.loader.exec_module(common)


# --- read_env ---------------------------------------------------------------------------


def test_read_env_rules(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "\n".join(
            [
                "# a comment",
                "",
                "PLAIN=value",
                'export QUOTED="two words"',
                "SINGLE='x'",
                "  SPACED  =  5  ",
                "WITH_EQ=a=b",
                "no equals sign here",
                "#COMMENTED=1",
                "=no key",
            ]
        ),
        encoding="utf-8",
    )
    assert common.read_env(env) == {
        "PLAIN": "value",
        "QUOTED": "two words",
        "SINGLE": "x",
        "SPACED": "5",
        "WITH_EQ": "a=b",
    }


def test_read_env_empty_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    assert common.read_env(env) == {}


# --- read_questions ---------------------------------------------------------------------


def _make(number: int, entry: Any) -> tuple[int, str]:
    return number, entry["text"]


def test_read_questions_numbers_from_one(tmp_path: Path) -> None:
    path = tmp_path / "q.toml"
    path.write_text('[[question]]\ntext = "a"\n\n[[question]]\ntext = "b"\n', encoding="utf-8")
    assert common.read_questions(path, _make) == [(1, "a"), (2, "b")]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "нет файла с вопросами {path}"),
        ("not = = toml", "файл вопросов {path} — не TOML"),
        ("title = 'x'\n", "в файле нет ни одного вопроса"),
        ("question = []\n", "в файле нет ни одного вопроса"),
    ],
)
def test_read_questions_errors(tmp_path: Path, content: str | None, message: str) -> None:
    path = tmp_path / "q.toml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(common.QuestionsFileError) as caught:
        common.read_questions(path, _make)
    assert str(caught.value) == message.format(path=path)


# --- write_set --------------------------------------------------------------------------


def test_write_set_creates_folder_and_refuses_overwrite(tmp_path: Path) -> None:
    out = tmp_path / "questions" / "set.toml"
    common.write_set(out, "first", force=False)
    assert out.read_text(encoding="utf-8") == "first"
    with pytest.raises(common.OutputExists) as caught:
        common.write_set(out, "second", force=False)
    assert str(caught.value) == f"файл {out} уже есть — перезаписать: --force"
    assert out.read_text(encoding="utf-8") == "first"
    common.write_set(out, "second", force=True)
    assert out.read_text(encoding="utf-8") == "second"


# --- run_survey -------------------------------------------------------------------------


class _Conn:
    pass


def _patch_db(
    monkeypatch: pytest.MonkeyPatch, data_dir: Path, *, fail: Exception | None = None
) -> list[str]:
    from docreader import config, db

    calls: list[str] = []

    def load_settings() -> Any:
        if fail is not None:
            raise fail
        return SimpleNamespace(data_dir=data_dir)

    def connect(settings: Any) -> _Conn:
        calls.append("connect")
        return _Conn()

    def ensure_schema_current(conn: Any) -> None:
        calls.append("schema")

    monkeypatch.setattr(config, "load_settings", load_settings)
    monkeypatch.setattr(db, "connect", connect)
    monkeypatch.setattr(db, "ensure_schema_current", ensure_schema_current)
    return calls


def test_run_survey_writes_report_and_send_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _patch_db(monkeypatch, tmp_path)
    loaded: list[Any] = []

    def load(conn: Any) -> list[int]:
        loaded.append(conn)
        return [1, 2, 3]

    code = common.run_survey(
        "demo",
        "Обзор для теста — только цифры (версия 1)",
        load,
        lambda docs: [f"документов: {len(docs)}"],
        description="Обзор для теста.",
        argv=[],
    )
    assert code == 0
    assert calls == ["connect", "schema"]
    assert len(loaded) == 1 and isinstance(loaded[0], _Conn)
    (report,) = (tmp_path / "reports").iterdir()
    assert re.fullmatch(r"survey-demo-\d{8}-\d{6}\.txt", report.name)
    text = report.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "Обзор для теста — только цифры (версия 1)"
    assert re.fullmatch(r"Дата: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}", lines[1])
    assert lines[2] == ""
    assert lines[3] == "документов: 3"
    assert text.endswith("\n")
    out = capsys.readouterr().out
    assert out == "\n" + text + f"\nСохранено: {report}\nЭтот текст можно отправить агенту.\n"


def test_run_survey_stops_on_environment_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_db(monkeypatch, tmp_path, fail=EnvironmentProblem("нет базы"))
    code = common.run_survey(
        "demo", "t", lambda conn: [], lambda docs: [], description="d", argv=[]
    )
    assert code == 1
    assert capsys.readouterr().err == "\nОстановлено: нет базы\n"
    assert not (tmp_path / "reports").exists()


def test_run_survey_takes_no_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        common.run_survey(
            "demo", "t", lambda conn: [], lambda docs: [], description="d", argv=["--x"]
        )
    assert caught.value.code == 2
