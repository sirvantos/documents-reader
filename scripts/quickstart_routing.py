"""Quickstart Б2 of feature 11 (question routing): the measurement (SC-001).

Run from the repository root on the Mac (no model, no database):

    uv run --env-file .env python scripts/quickstart_routing.py \
        --table FILE --text FILE [--questions FILE]

At least one file is needed. `--table` is the question file of the feature 10 measurement
(default route `table`), `--text` the one of feature 09 (default route `text`), `--questions`
an own file (default route `text`): TOML with `[[question]]` tables, each with `text` and an
optional `route = "table" | "text"` that overrides the default. The document named in a
question of the files is ignored: the route is chosen by the text alone.

Printed and saved (next to the first file given, which must lie in the data folder,
`routing-b2-summary-<date>-<time>.txt`):
numbers, file tags and question numbers only — never a question (principle I).
"""

# No `from __future__ import annotations`: the tests load this file without registering it in
# sys.modules at first, and `@dataclass` then cannot resolve string annotations.

import argparse
import sys
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import datetime
from pathlib import Path

from docreader.config import output_folder
from docreader.errors import EnvironmentProblem, UserError
from docreader.routing import ROUTING_VERSION, RouteDecision, choose_route

ROUTES = ("table", "text")
METHOD_WORDS = (("cues", "по признакам"), ("document", "по договору"),
                ("default", "по умолчанию"))


class QuestionsFileError(Exception):
    """The questions file cannot be used (exit 1); never holds a question text."""


@dataclass(frozen=True)
class RoutingQuestion:
    file_tag: str
    number: int
    text: str
    route: str


@dataclass
class Summary:
    questions: int
    table_right: int
    table_total: int
    text_right: int
    text_total: int
    errors: list[tuple[str, int]] = dataclass_field(default_factory=list)
    methods: dict[str, int] = dataclass_field(default_factory=dict)
    second_parts: int = 0


def read_questions(path: Path, file_tag: str, default_route: str) -> list[RoutingQuestion]:
    """The questions of the TOML file, numbered from 1; errors name the tag and number."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise QuestionsFileError(f"{file_tag}: нет файла с вопросами {path}") from exc
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise QuestionsFileError(f"{file_tag}: файл вопросов {path} — не TOML") from exc
    entries = data.get("question")
    if not isinstance(entries, list) or not entries:
        raise QuestionsFileError(f"{file_tag}: в файле нет ни одного вопроса")
    questions: list[RoutingQuestion] = []
    for number, entry in enumerate(entries, start=1):
        where = f"{file_tag}, вопрос {number}"
        text = entry.get("text") if isinstance(entry, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise QuestionsFileError(f"{where}: нет текста вопроса (`text`)")
        route = entry.get("route", default_route)
        if route not in ROUTES:
            raise QuestionsFileError(f"{where}: `route` — «table» или «text»")
        questions.append(RoutingQuestion(file_tag, number, text, route))
    return questions


def judge(question: RoutingQuestion) -> RouteDecision:
    """The route by the question text alone (the document of the file is not used)."""
    return choose_route(question.text)


def summarize(pairs: Sequence[tuple[RoutingQuestion, RouteDecision]]) -> Summary:
    summary = Summary(len(pairs), 0, 0, 0, 0)
    methods = Counter(decision.method for _, decision in pairs)
    for question, decision in pairs:
        right = decision.route == question.route
        if question.route == "table":
            summary.table_total += 1
            summary.table_right += right
        else:
            summary.text_total += 1
            summary.text_right += right
        if not right:
            summary.errors.append((question.file_tag, question.number))
        summary.second_parts += decision.second_part
    summary.methods = {m: methods[m] for m, _ in METHOD_WORDS if methods[m]}
    return summary


def _plural(n: int) -> str:
    if n % 100 in range(11, 15):
        return "вопросов"
    return {1: "вопрос", 2: "вопроса", 3: "вопроса", 4: "вопроса"}.get(n % 10, "вопросов")


def render(summary: Summary) -> list[str]:
    """Russian lines with numbers, tags and question numbers only."""
    tags: dict[str, list[int]] = {}
    for tag, number in summary.errors:
        tags.setdefault(tag, []).append(number)
    errors = "; ".join(f"{tag} {', '.join(map(str, nums))}" for tag, nums in tags.items())
    methods = ", ".join(
        f"{word} {summary.methods[m]}" for m, word in METHOD_WORDS if summary.methods.get(m))
    return [
        f"Б2. Замер выбора маршрута: {summary.questions} {_plural(summary.questions)} "
        f"(признаки {ROUTING_VERSION})",
        f"  верно: таблица {summary.table_right} из {summary.table_total}, "
        f"текст {summary.text_right} из {summary.text_total}",
        f"  ошибки: {errors or 'нет'}",
        f"  способ: {methods or 'нет'}",
        f"  вторая часть не выполнена: {summary.second_parts}",
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--table", help="questions of the feature 10 measurement (route table)")
    parser.add_argument("--text", help="questions of the feature 09 measurement (route text)")
    parser.add_argument("--questions", help="own questions file (route text unless `route`)")
    args = parser.parse_args(argv)
    files = [(tag, Path(value).expanduser(), default)
             for tag, value, default in (("table", args.table, "table"),
                                         ("text", args.text, "text"),
                                         ("questions", args.questions, "text"))
             if value]
    if not files:
        print("укажите хотя бы один файл: --table, --text или --questions", file=sys.stderr)
        return 1
    try:  # the summary goes next to the first file (F-002, feature 15)
        output_folder(files[0][1].parent)
    except UserError as exc:
        print(exc, file=sys.stderr)
        return 1
    except EnvironmentProblem as exc:
        print(exc, file=sys.stderr)
        return 2
    try:
        questions = [q for tag, path, default in files
                     for q in read_questions(path, tag, default)]
    except QuestionsFileError as exc:
        print(exc, file=sys.stderr)
        return 1
    summary = summarize([(q, judge(q)) for q in questions])
    now = datetime.now()
    summary_path = files[0][1].parent / f"routing-b2-summary-{now:%Y%m%d-%H%M}.txt"
    text = "\n".join([*render(summary), f"  дата: {now:%Y-%m-%d}"]) + "\n"
    summary_path.write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"\nСводка сохранена: {summary_path} (её можно прислать агенту)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
