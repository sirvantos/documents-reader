"""Choosing the route of a question by cue words (feature 11, T002; research R-2–R-4, R-7).

Written by the main session: the implementer must not edit, weaken, skip or delete these
tests (CLAUDE.md «Model routing»).

Interface of `docreader.routing` (data-model.md):
- `ROUTING_VERSION == "11.1"`;
- `RouteDecision(route, method, group, document_id, document_source, second_part,
  counting_cue, several_documents, version)`; `to_json()` — every field; `label()` —
  the Russian name of `group` (None without a group);
- `choose_route(question, document=None) -> RouteDecision`; `UserError` when the question
  and `document` name different contracts;
- `counting_cue(question) -> str | None`;
- `GROUP_LABELS` — group code → Russian name.
"""

from __future__ import annotations

import ast
import re
import time
import tomllib
from pathlib import Path

import pytest

from docreader import routing
from docreader.errors import UserError

QUESTIONS = Path(__file__).resolve().parents[1] / "synthetic" / "routing_questions.toml"
CASES = tomllib.loads(QUESTIONS.read_text(encoding="utf-8"))["question"]
GROUPS = {"count_contracts", "list_contracts", "any_contracts", "contracts_filter",
          "existence", "content"}


def _id(case: dict) -> str:
    return case["text"][:40] + (f" [{case['document_param']}]" if "document_param" in case
                                else "")


def test_version_and_labels() -> None:
    assert routing.ROUTING_VERSION == "11.1"
    assert set(routing.GROUP_LABELS) == GROUPS
    assert routing.GROUP_LABELS["count_contracts"] == "подсчёт договоров"
    assert routing.GROUP_LABELS["content"] == "содержание условий"


def test_questions_file_is_well_formed() -> None:
    assert len(CASES) >= 40
    for case in CASES:
        if case.get("error"):
            continue
        assert case["route"] in {"table", "text"}, case
        assert case["method"] in {"cues", "document", "default"}, case
        assert ("group" in case) == (case["method"] != "default"), case
        assert case.get("group", "content") in GROUPS, case


@pytest.mark.parametrize("case", CASES, ids=_id)
def test_every_synthetic_question(case: dict) -> None:
    document = case.get("document_param")
    if case.get("error"):
        with pytest.raises(UserError) as info:
            routing.choose_route(case["text"], document)
        assert "D-0015" in str(info.value) and "D-0016" in str(info.value)
        return
    got = routing.choose_route(case["text"], document)
    assert (got.route, got.method, got.group) == (
        case["route"], case["method"], case.get("group")), got
    assert got.second_part is bool(case.get("second_part")), got
    assert got.counting_cue == case.get("counting_cue"), got
    assert got.document_id == case.get("document"), got
    assert got.several_documents is bool(case.get("several_documents")), got
    if got.method == "document":
        assert got.document_source == ("parameter" if document else "question")
    else:
        assert got.document_source is None
    assert got.version == "11.1"
    assert routing.counting_cue(case["text"]) == case.get("counting_cue")


def test_label() -> None:
    d = routing.choose_route("Сколько договоров?")
    assert d.label() == "подсчёт договоров"
    assert routing.choose_route("Погода завтра").label() is None


def test_same_question_same_decision() -> None:
    for case in CASES:
        if not case.get("error"):
            q, doc = case["text"], case.get("document_param")
            assert routing.choose_route(q, doc) == routing.choose_route(q, doc)


def test_json_holds_codes_and_ids_only() -> None:
    for case in CASES:
        if case.get("error"):
            continue
        data = routing.choose_route(case["text"], case.get("document_param")).to_json()
        assert set(data) == {"route", "method", "group", "document_id", "document_source",
                             "second_part", "counting_cue", "several_documents", "version"}
        text = " ".join(str(v) for v in data.values())
        words = {w for w in re.findall(r"[а-яё]{4,}", case["text"].lower())}
        assert not any(w in text.lower() for w in words), (case["text"], data)


def test_routing_is_fast() -> None:  # SC-004: well under a second for every question
    started = time.perf_counter()
    for case in CASES:
        if not case.get("error"):
            routing.choose_route(case["text"], case.get("document_param"))
    assert time.perf_counter() - started < 1.0


def test_module_imports_no_model_or_database_library() -> None:
    source = Path(routing.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {"openai", "instructor", "psycopg", "httpx2", "httpx"}
