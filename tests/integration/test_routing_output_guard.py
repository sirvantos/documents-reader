"""The output guard of `ask --auto` (feature 11, T014; FR-006, FR-007).

On real contracts the agent may get the route line, the note lines and the first line of
the route's answer, and stderr. None of them may hold the question text or a contract
value. Written by the main session; the implementer must not edit, weaken, skip or delete
these tests (CLAUDE.md «Model routing»).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest

from tests.eval_guard import assert_no_values
from tests.fakes.llm import ScriptedModel
from tests.fakes.reranker import TableReranker
from tests.integration.answer_fixtures import (
    QUOTE_PARTIES,
    QUOTE_PAYMENT,
    QUOTE_PENALTY,
    index_answer_contracts,
)
from tests.integration.table_fixtures import add_checked_contracts, reply
from tests.table_guard import table_secrets

SECRET = "Секрет-Вымысел-4417"  # noqa: S105 — not a password: marker text that must stay out of the output
SCORES = {"оплат": 9.0, "неустойк": 8.0, "гарант": 7.0}
TEXT_LINES = (QUOTE_PAYMENT, QUOTE_PENALTY, QUOTE_PARTIES)


def sendable(stdout: str) -> str:
    """The route line, the notes and the first line of the route's answer."""
    lines = stdout.splitlines()
    if "" not in lines:
        return "\n".join(lines[:1])
    cut = lines.index("")
    return "\n".join([*lines[:cut], *lines[cut + 1:cut + 2]])


def text_reply() -> str:
    claims = [{"text": "Оплата — в течение 30 дней.", "clause": "D-0001/2.2",
               "quote": QUOTE_PAYMENT}]
    return json.dumps({"kind": "answer", "claims": claims}, ensure_ascii=False)


@pytest.fixture
def checked(cli, use_model, tmp_path: Path) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return add_checked_contracts(cli, use_model, tmp_path / "in")


@pytest.fixture
def indexed(cli, tmp_path, use_embedder, use_reranker):  # type: ignore[no-untyped-def]
    ids, _ = index_answer_contracts(cli, tmp_path, use_embedder)
    use_reranker(TableReranker(SCORES))
    return ids


TABLE_CASES = [
    (f"Сколько договоров с ООО «Бета» и {SECRET}?", [], [reply(
        action="count", field="contractor_name_short", op="eq", value="ООО «Бета»")]),
    (f"Сколько договоров с ООО «Бета» и какой у них срок, {SECRET}?", ["--passages", "3"],
     [reply(action="list", field="contractor_name_short", op="eq", value="ООО «Бета»")]),
    (f"Сколько договоров подписал {SECRET}?", [], [reply(kind="refuse", reason=SECRET)]),
    (f"Сколько договоров {SECRET}?", ["--include-unreviewed"],
     [reply(action="list", field="amount_with_vat", op="ge", value="0")]),
    (f"Сколько договоров {SECRET}?", [], ["не JSON"] * 3),
    (f"Сколько договоров {SECRET}?", [],
     [reply(action="count", field=SECRET, op="gt", value="0")] * 2),
    (f"Сколько договоров {SECRET}?", [], [httpx2.Response(400, json={"error": SECRET})]),
]


@pytest.mark.parametrize("json_output", [False, True], ids=["text", "json"])
@pytest.mark.parametrize(("question", "extra", "answers"), TABLE_CASES)
def test_table_route_is_clean(cli, db, use_model, checked, question, extra, answers,  # type: ignore[no-untyped-def]
                              json_output) -> None:
    use_model(ScriptedModel(*answers))
    args = ["ask", "--auto", question, *extra] + (["--json"] if json_output else [])
    result = cli(*args)
    assert result.exit_code in (0, 1), result.stderr
    secrets = table_secrets(db, [question, SECRET])
    assert_no_values(result.stderr, secrets)
    if not json_output:
        assert_no_values(sendable(result.stdout), secrets)


TEXT_CASES = [
    (f"Какой срок оплаты, {SECRET}?", []),
    (f"Какой срок оплаты в договоре D-0001, {SECRET}?", []),
    (f"Какой срок оплаты, {SECRET}?", ["--document", "D-0001", "--include-unreviewed"]),
    (f"Сколько договоров, как D-0001, {SECRET}?", []),
    (f"Чем отличаются D-0001 и D-0002, {SECRET}?", []),
    (f"Расскажи про оплату {SECRET}", []),
    (f"Какой срок оплаты в D-0099, {SECRET}?", []),
]


@pytest.mark.parametrize("json_output", [False, True], ids=["text", "json"])
@pytest.mark.parametrize(("question", "extra"), TEXT_CASES)
def test_text_route_is_clean(cli, use_model, indexed, question, extra, json_output) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    args = ["ask", "--auto", question, *extra] + (["--json"] if json_output else [])
    result = cli(*args)
    assert result.exit_code in (0, 1), result.stderr
    checked_text = result.stderr + ("" if json_output else sendable(result.stdout))
    assert SECRET not in checked_text and question not in checked_text
    for line in TEXT_LINES:
        assert line not in checked_text


def test_conflicting_documents_error_is_clean(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", "--auto", f"Срок оплаты в D-0001, {SECRET}?", "--document", "D-0002")
    assert result.exit_code == 1 and SECRET not in result.stderr


def test_warning_without_auto_is_clean(cli, use_model, indexed) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(text_reply()))
    result = cli("ask", f"Сколько договоров со сроком оплаты {SECRET}?")
    assert result.stderr.startswith("Предупреждение: ")
    assert SECRET not in result.stderr and "сроком" not in result.stderr


def test_model_down_is_clean(cli, use_model, checked) -> None:  # type: ignore[no-untyped-def]
    use_model(ScriptedModel(models_error=httpx2.ConnectError(SECRET)))
    result = cli("ask", "--auto", f"Сколько договоров {SECRET}?")
    assert result.exit_code == 2 and SECRET not in result.stderr + result.stdout
