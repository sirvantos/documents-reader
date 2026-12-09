"""Helpers the scripts shared as copies (feature 15, T062; F-018, F-019).

Scripts import it as `from _common import ...`: `uv run python scripts/x.py` puts `scripts/`
first on `sys.path`, and pytest has `pythonpath = ["scripts"]`.
"""

import argparse
import sys
import tomllib
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from docreader.errors import EnvironmentProblem, UserError

_Q = TypeVar("_Q")
_D = TypeVar("_D")


class QuestionsFileError(Exception):
    """The questions file cannot be used (exit 1); never holds a question text."""


class OutputExists(Exception):
    """The questions file exists and `--force` was not given."""


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of an env file (comments and blank lines skipped)."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        name = key.strip().removeprefix("export ").strip()
        if name:  # a line without a name is skipped (os.environ refuses an empty name)
            values[name] = value.strip().strip("'\"")
    return values


def read_questions(path: Path, make: Callable[[int, Any], _Q]) -> list[_Q]:
    """The `[[question]]` entries of the TOML file, each made by `make(number, entry)`, from 1."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise QuestionsFileError(f"нет файла с вопросами {path}") from exc
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise QuestionsFileError(f"файл вопросов {path} — не TOML") from exc
    entries = data.get("question")
    if not isinstance(entries, list) or not entries:
        raise QuestionsFileError("в файле нет ни одного вопроса")
    return [make(i, entry) for i, entry in enumerate(entries, start=1)]


def write_set(out: Path, text: str, *, force: bool) -> None:
    """Write a file; an existing one only with `force`. The folder is created."""
    if out.exists() and not force:
        raise OutputExists(f"файл {out} уже есть — перезаписать: --force")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")


def run_survey(
    name: str,
    title: str,
    load: Callable[[Any], _D],
    summarize: Callable[[_D], Sequence[str]],
    *,
    description: str,
    argv: Sequence[str] | None,
) -> int:
    """The `main` of a `survey_*` script: the report `reports/survey-<name>-<time>.txt`."""
    argparse.ArgumentParser(description=description).parse_args(argv)

    from docreader import db
    from docreader.config import load_settings

    try:
        settings = load_settings()
        conn = db.connect(settings)
        db.ensure_schema_current(conn)
        docs = load(conn)
    except (EnvironmentProblem, UserError) as exc:
        print(f"\nОстановлено: {exc}", file=sys.stderr)
        return 1
    lines = [
        title,
        f"Дата: {datetime.now().isoformat(timespec='minutes')}",
        "",
        *summarize(docs),
    ]
    text = "\n".join(lines) + "\n"
    reports = settings.data_dir / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    target = reports / f"survey-{name}-{datetime.now():%Y%m%d-%H%M%S}.txt"
    target.write_text(text, encoding="utf-8")
    print("\n" + text + f"\nСохранено: {target}\nЭтот текст можно отправить агенту.")
    return 0
